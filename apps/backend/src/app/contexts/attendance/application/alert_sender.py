"""출결 Slack 운영진 즉시 알림 발송 (decisions T21·T58·T86·T87, 계획 AT-13a·R-3a).

매분 작업과 ZEP 로그 수신 직후에 돈다. 여러 곳에서 함께 돌아도 한 건은 한 곳만 잡는다.
1. lease가 지난 보내는 중 행 → UNCERTAIN (전달 여부 모름, 자동으로 다시 보내지 않음)
2. 오늘 히스토리 중 알림 종류가 있는 것을 큐에 넣기 (Slack 운영진 알림과 그 종류를 켠 기수만)
3. 보낼 때가 된 알림을 한 건씩 잡아 보낸다. 그사이 알림(그 종류)을 껐으면 취소, 날이 지났으면
   취소, 과정 알림 채널이 없으면 실패.
4. 고치기 예약이 있는 보낸 메시지를 한 건씩 잡아 지금 상태로 다시 그린다 (T58 ④, R-3b 버튼).
5. 기수 × 날짜 요약(종료 요약·미퇴실 공유, R-4)을 한 건씩 잡아 그 시점 값으로 보낸다. 그 종류를
   껐으면 취소, 마지막 시각(보낼 시각 + 30분)이 지났으면 취소, 대상이 없어진 미퇴실 공유는 취소.
   보낸 요약은 고치지 않는다(T89 ④).
운영진이 [다시 보내기]한 건(`manual`)은 날·마지막 시각이 지나도 보낸다(T97 ④).
스위치·채널 규칙은 같다.

08:00 아침 요약은 없앴다(T81 ⑧, R-1). 수강생 DM은 `dm_sender.StudentDmSender`.
"""

import logging
import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import date
from typing import Protocol

from app.contexts.attendance.application.notice_loader import load_values
from app.contexts.attendance.application.roster import RosterStudent, build_entries
from app.contexts.attendance.application.settings_service import (
    AlertStaff,
    AlertStaffMember,
    AttendanceCohort,
)
from app.contexts.attendance.domain.alerts import (
    AlertContext,
    SlackMessage,
    alert_tags,
    history_url,
    render,
)
from app.contexts.attendance.domain.delivery import (
    BATCH_SIZE,
    VACATION_DAY,
    AlertJob,
    SendJob,
    SendOutcome,
    SummaryJob,
    UpdateJob,
    failure_outcome,
    update_retry,
)
from app.contexts.attendance.domain.enums import DeliveryStatus, SlackAlertKind
from app.contexts.attendance.domain.history_record import HistoryRecord, SlackContent
from app.contexts.attendance.domain.messaging import MessagingError, SlackPoster
from app.contexts.attendance.domain.notices import slack_alert_kind
from app.contexts.attendance.domain.repositories import (
    ApprovedVacationDays,
    AttendanceSettingsRepository,
    DeliveryStore,
    HistoryStore,
    SummaryQueue,
    SummaryStore,
)
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.attendance.domain.summaries import (
    SUMMARY_KINDS,
    EndSummaryData,
    SummaryStudent,
    render_end_summary,
    render_no_checkout_share,
    student_day_url,
    summary_name,
)
from app.core.clock import Clock
from app.shared.time import business_date

logger = logging.getLogger(__name__)


class AlertKicker(Protocol):
    """발송 작업을 바로 깨운다 (`app.workers.tasks.attendance.TaskiqAlertKicker`)."""

    async def kick(self) -> None: ...


class AlertDirectory(Protocol):
    """`app.composition.attendance_cohorts`가 구현한다."""

    async def cohort(self, cohort_id: uuid.UUID) -> AttendanceCohort | None: ...

    async def alert_staff(self, cohort_id: uuid.UUID) -> AlertStaff: ...

    async def roster(self, cohort_id: uuid.UUID) -> list[RosterStudent]: ...

    async def staff_member(self, user_id: uuid.UUID) -> AlertStaffMember | None:
        """경고 결정을 처리한 운영진 (처리 줄의 처리자)."""
        ...


def cohort_label(cohort: AttendanceCohort | None) -> str:
    """알림의 기수 표시: 과정 이름 + 기수 (예: 'AI 헬스케어 7기', T74). 이름이 없으면 과정 코드."""
    if cohort is None:
        return ""
    return f"{cohort.bootcamp_name or cohort.bootcamp_code} {cohort.cohort_number}기"


@dataclass
class SendSummary:
    enqueued: int = 0
    expired: int = 0
    results: dict[str, int] = field(default_factory=dict)  # 상태별 발송 결과
    updated: int = 0
    update_failed: int = 0

    def count(self, status: DeliveryStatus) -> None:
        self.results[status.value] = self.results.get(status.value, 0) + 1


@dataclass(frozen=True, slots=True)
class _CohortInfo:
    settings: AttendanceSettings | None
    cohort: AttendanceCohort | None
    assistant_slack_ids: tuple[str, ...]
    manager_slack_ids: tuple[str, ...]
    names: dict[uuid.UUID, str]
    labels: dict[uuid.UUID, str]  # 요약에 쓰는 이름 (동명이인 구분자 포함)
    mention_names: dict[str, str]  # 알림 담당 Slack 멤버 ID → 이름 (보낸 메시지와 함께 저장, T96)


class AlertSender:
    def __init__(
        self,
        *,
        deliveries: DeliveryStore,
        histories: HistoryStore,
        settings: AttendanceSettingsRepository,
        directory: AlertDirectory,
        poster: SlackPoster,
        clock: Clock,
        frontend_base_url: str,
        summary_queue: SummaryQueue | None = None,
        summary_store: SummaryStore | None = None,
        vacations: ApprovedVacationDays | None = None,
    ) -> None:
        """`summary_queue`·`summary_store`가 있으면 기수 × 날짜 요약도 보낸다 (R-4).

        `vacations`가 있으면 보내기 직전에 승인된 휴가 날인지 다시 본다 (VA-3c-1, V17)."""
        self._vacations = vacations
        self._summary_queue = summary_queue
        self._summary_store = summary_store
        self._deliveries = deliveries
        self._histories = histories
        self._settings = settings
        self._directory = directory
        self._poster = poster
        self._clock = clock
        self._frontend = frontend_base_url.rstrip("/")

    async def run(self) -> SendSummary:
        summary = SendSummary()
        now = self._clock.now()
        summary.expired = await self._deliveries.expire_leases(now)
        summary.enqueued = await self._deliveries.enqueue_alerts(business_date(now), now)
        cache: dict[uuid.UUID, _CohortInfo] = {}
        for _ in range(BATCH_SIZE):
            job = await self._deliveries.claim_alert(self._clock.now())
            if job is None:
                break
            summary.count(await self._send(job, cache))
        for _ in range(BATCH_SIZE):
            update = await self._deliveries.claim_update(self._clock.now())
            if update is None:
                break
            if await self._update(update, cache):
                summary.updated += 1
            else:
                summary.update_failed += 1
        if self._summary_queue is not None and self._summary_store is not None:
            for _ in range(BATCH_SIZE):
                summary_job = await self._summary_queue.claim_summary(self._clock.now())
                if summary_job is None:
                    break
                summary.count(await self._send_summary(summary_job, self._summary_store, cache))
        return summary

    async def _info(self, cohort_id: uuid.UUID, cache: dict[uuid.UUID, _CohortInfo]) -> _CohortInfo:
        if cohort_id not in cache:
            staff = await self._directory.alert_staff(cohort_id)
            roster = await self._directory.roster(cohort_id)
            entries = build_entries(roster, business_date(self._clock.now()))
            cache[cohort_id] = _CohortInfo(
                settings=await self._settings.get_by_cohort(cohort_id),
                cohort=await self._directory.cohort(cohort_id),
                assistant_slack_ids=tuple(
                    m.slack_member_id for m in staff.assistants if m.slack_member_id
                ),
                manager_slack_ids=tuple(
                    m.slack_member_id for m in staff.managers if m.slack_member_id
                ),
                mention_names={
                    m.slack_member_id: m.name
                    for m in (*staff.assistants, *staff.managers)
                    if m.slack_member_id
                },
                names={s.student_id: s.name for s in roster},
                labels={
                    e.student.student_id: summary_name(
                        e.student.name, e.duplicate_name, e.student.link.zep_nickname
                    )
                    for e in entries
                },
            )
        return cache[cohort_id]

    async def _message(
        self, history: HistoryRecord, kind: SlackAlertKind, info: _CohortInfo
    ) -> SlackContent:
        settings = info.settings or AttendanceSettings(cohort_id=history.cohort_id)
        values = await load_values(
            self._histories,
            history,
            settings,
            with_warnings=kind is SlackAlertKind.BREAK_OVER_LIMIT,
        )
        name = info.names.get(history.student_id, "(이름 없음)")
        decided_by = None
        mentions = dict(info.mention_names)
        if history.interval is not None and history.interval.decided_by_id is not None:
            member = await self._directory.staff_member(history.interval.decided_by_id)
            if member is not None:
                decided_by = (
                    f"<@{member.slack_member_id}>" if member.slack_member_id else member.name
                )
                if member.slack_member_id:
                    mentions[member.slack_member_id] = member.name
        message = render(
            AlertContext(
                kind=kind,
                history=history,
                values=values,
                target=f"{cohort_label(info.cohort)} {name}".strip(),
                tags=alert_tags(kind, info.assistant_slack_ids, info.manager_slack_ids),
                detail_url=history_url(self._frontend, history),
                decided_by=decided_by,
            )
        )
        return _content(message, mentions)

    async def _target(
        self, job: AlertJob, info: _CohortInfo
    ) -> tuple[HistoryRecord, SlackAlertKind, str] | SendOutcome:
        """보낼 히스토리·종류·채널, 보내지 않으면 그 결과."""
        history = await self._histories.get_history(job.cohort_id, job.history_id)
        if history is None:
            return SendOutcome(DeliveryStatus.CANCELLED, "history_missing")
        kind = slack_alert_kind(history)
        if kind is None:
            return SendOutcome(DeliveryStatus.CANCELLED, "not_alert")
        if info.settings is None or not info.settings.slack_alert_on(kind):
            return SendOutcome(DeliveryStatus.CANCELLED, "alerts_off")
        if not job.manual and history.attend_date < business_date(self._clock.now()):
            return SendOutcome(DeliveryStatus.CANCELLED, "day_passed")
        if await self._on_vacation([history.student_id], history.attend_date):
            return SendOutcome(DeliveryStatus.CANCELLED, VACATION_DAY)
        channel_id = info.cohort.slack_channel_id if info.cohort else None
        if not channel_id:
            return SendOutcome(DeliveryStatus.FAILED, "no_channel")
        return history, kind, channel_id

    async def _on_vacation(self, student_ids: Iterable[uuid.UUID], day: date) -> set[uuid.UUID]:
        """그날 승인된 휴가인 수강생 (휴가 확인이 없으면 없음)."""
        ids = set(student_ids)
        if self._vacations is None or not ids:
            return set()
        return await self._vacations.on_vacation(ids, day)

    async def _send(self, job: AlertJob, cache: dict[uuid.UUID, _CohortInfo]) -> DeliveryStatus:
        info = await self._info(job.cohort_id, cache)
        target = await self._target(job, info)
        if isinstance(target, SendOutcome):
            await self._deliveries.finish_alert(
                job, target, channel_id=None, ts=None, now=self._clock.now()
            )
            return target.status
        history, kind, channel_id = target
        return await self._post(job, channel_id, await self._message(history, kind, info))

    async def _send_summary(
        self, job: SummaryJob, store: SummaryStore, cache: dict[uuid.UUID, _CohortInfo]
    ) -> DeliveryStatus:
        info = await self._info(job.cohort_id, cache)
        target = await self._summary_message(job, store, info)
        if isinstance(target, SendOutcome):
            await self._deliveries.finish_alert(
                job, target, channel_id=None, ts=None, now=self._clock.now()
            )
            return target.status
        channel_id, message, student_ids = target
        return await self._post(
            job, channel_id, _content(message, info.mention_names), student_ids=student_ids
        )

    async def _summary_message(
        self, job: SummaryJob, store: SummaryStore, info: _CohortInfo
    ) -> tuple[str, SlackMessage, list[uuid.UUID]] | SendOutcome:
        """보낼 (채널, 메시지, 요약에 든 수강생), 보내지 않으면 그 결과."""
        kind = SlackAlertKind(job.notice) if job.notice in SlackAlertKind else None
        if kind is None or kind not in SUMMARY_KINDS:
            return SendOutcome(DeliveryStatus.CANCELLED, "not_alert")
        if info.settings is None or not info.settings.slack_alert_on(kind):
            return SendOutcome(DeliveryStatus.CANCELLED, "alerts_off")
        now = self._clock.now()
        if not job.manual and now > job.until:
            return SendOutcome(DeliveryStatus.CANCELLED, "too_late")
        channel_id = info.cohort.slack_channel_id if info.cohort else None
        if not channel_id:
            return SendOutcome(DeliveryStatus.FAILED, "no_channel")
        tags = tuple(dict.fromkeys([*info.assistant_slack_ids, *info.manager_slack_ids]))
        label = cohort_label(info.cohort)

        def student(student_id: uuid.UUID) -> SummaryStudent:
            name = info.labels.get(student_id) or info.names.get(student_id, "(이름 없음)")
            url = student_day_url(self._frontend, job.cohort_id, student_id, job.day)
            return SummaryStudent(name=name, url=url)

        if kind is SlackAlertKind.END_SUMMARY:
            data = await store.end_summary(job.cohort_id, job.day)
            data = await self._without_vacations(data, job.day)
            ids = (
                {r.student_id for r in data.outing}
                | {r.student_id for r in data.absence}
                | {r.student_id for r in data.pending}
            )
            message = render_end_summary(
                cohort=label,
                day=job.day,
                data=data,
                students={sid: student(sid) for sid in ids},
                tags=tags,
            )
            return channel_id, message, sorted(ids)
        student_ids = await store.history_students(job.cohort_id, job.history_ids)
        away = await self._on_vacation(student_ids, job.day)
        student_ids = [sid for sid in student_ids if sid not in away]
        if not student_ids:
            return SendOutcome(DeliveryStatus.CANCELLED, "no_targets")
        students = sorted((student(sid) for sid in student_ids), key=lambda s: s.name)
        message = render_no_checkout_share(
            cohort=label, today=business_date(now), students=students, tags=tags
        )
        return channel_id, message, sorted(student_ids)

    async def _without_vacations(self, data: EndSummaryData, day: date) -> EndSummaryData:
        """종료 요약에서 승인된 휴가 날의 수강생을 뺀다 (V17)."""
        ids = (
            {r.student_id for r in data.outing}
            | {r.student_id for r in data.absence}
            | {r.student_id for r in data.pending}
        )
        away = await self._on_vacation(ids, day)
        if not away:
            return data
        return replace(
            data,
            outing=tuple(r for r in data.outing if r.student_id not in away),
            absence=tuple(r for r in data.absence if r.student_id not in away),
            pending=tuple(r for r in data.pending if r.student_id not in away),
        )

    async def _post(
        self,
        job: SendJob,
        channel_id: str,
        message: SlackContent,
        *,
        student_ids: list[uuid.UUID] | None = None,
    ) -> DeliveryStatus:
        """`student_ids`는 요약에 든 수강생 (발송 이력의 해당 인원·검색, T97)."""
        try:
            posted = await self._poster.post(
                channel_id, message.text, message.blocks, message.color
            )
        except MessagingError as e:
            now = self._clock.now()
            outcome = failure_outcome(e.reason, attempts=job.attempts, now=now)
            logger.warning(
                "출결 Slack 발송 실패 (발송 %s, 이유 %s → %s)", job.id, e.reason, outcome.status
            )
            await self._deliveries.finish_alert(
                job,
                outcome,
                channel_id=None,
                ts=None,
                now=now,
                content=message,
                student_ids=student_ids,
            )
            return outcome.status
        await self._deliveries.finish_alert(
            job,
            SendOutcome(DeliveryStatus.SENT),
            channel_id=posted.channel_id,
            ts=posted.ts,
            now=self._clock.now(),
            content=message,
            student_ids=student_ids,
        )
        return DeliveryStatus.SENT

    async def _update(self, job: UpdateJob, cache: dict[uuid.UUID, _CohortInfo]) -> bool:
        history = await self._histories.get_history(job.cohort_id, job.history_id)
        kind = slack_alert_kind(history) if history is not None else None
        if history is None or kind is None:
            await self._deliveries.finish_update(job, error="history_missing", retry_at=None)
            return False
        message = await self._message(history, kind, await self._info(job.cohort_id, cache))
        try:
            await self._poster.update(
                job.channel_id, job.ts, message.text, message.blocks, message.color
            )
        except MessagingError as e:
            retry_at = update_retry(attempts=job.attempts, now=self._clock.now())
            logger.warning("출결 Slack 알림 고치기 실패 (발송 %s, 이유 %s)", job.id, e.reason)
            await self._deliveries.finish_update(job, error=e.reason, retry_at=retry_at)
            return False
        await self._deliveries.finish_update(job, error=None, retry_at=None, content=message)
        return True


def _content(message: SlackMessage, mentions: dict[str, str]) -> SlackContent:
    """보낼 Slack 메시지 + 태그 이름 (발송 행에 그대로 저장, T96)."""
    return SlackContent(
        text=message.text,
        blocks=message.blocks,
        color=message.color,
        mention_names=mentions,
    )
