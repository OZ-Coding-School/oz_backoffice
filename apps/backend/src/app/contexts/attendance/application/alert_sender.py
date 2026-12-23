"""출결 Slack 운영진 즉시 알림 발송 (decisions T21·T58·T86·T87, 계획 AT-13a·R-3a).

매분 작업과 ZEP 로그 수신 직후에 돈다. 여러 곳에서 함께 돌아도 한 건은 한 곳만 잡는다.
1. lease가 지난 보내는 중 행 → UNCERTAIN (전달 여부 모름, 자동으로 다시 보내지 않음)
2. 오늘 히스토리 중 알림 종류가 있는 것을 큐에 넣기 (Slack 운영진 알림과 그 종류를 켠 기수만)
3. 보낼 때가 된 알림을 한 건씩 잡아 보낸다. 그사이 알림(그 종류)을 껐으면 취소, 날이 지났으면
   취소, 과정 알림 채널이 없으면 실패.
4. 고치기 예약이 있는 보낸 메시지를 한 건씩 잡아 지금 상태로 다시 그린다 (T58 ④, R-3b 버튼).

08:00 아침 요약은 없앴다(T81 ⑧, R-1). 수강생 DM은 `dm_sender.StudentDmSender`.
"""

import logging
import uuid
from dataclasses import dataclass, field
from typing import Protocol

from app.contexts.attendance.application.notice_loader import load_values
from app.contexts.attendance.application.roster import RosterStudent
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
    AlertJob,
    SendOutcome,
    UpdateJob,
    failure_outcome,
    update_retry,
)
from app.contexts.attendance.domain.enums import DeliveryStatus, SlackAlertKind
from app.contexts.attendance.domain.history_record import HistoryRecord
from app.contexts.attendance.domain.messaging import MessagingError, SlackPoster
from app.contexts.attendance.domain.notices import slack_alert_kind
from app.contexts.attendance.domain.repositories import (
    AttendanceSettingsRepository,
    DeliveryStore,
    HistoryStore,
)
from app.contexts.attendance.domain.settings import AttendanceSettings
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
    ) -> None:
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
        return summary

    async def _info(self, cohort_id: uuid.UUID, cache: dict[uuid.UUID, _CohortInfo]) -> _CohortInfo:
        if cohort_id not in cache:
            staff = await self._directory.alert_staff(cohort_id)
            cache[cohort_id] = _CohortInfo(
                settings=await self._settings.get_by_cohort(cohort_id),
                cohort=await self._directory.cohort(cohort_id),
                assistant_slack_ids=tuple(
                    m.slack_member_id for m in staff.assistants if m.slack_member_id
                ),
                manager_slack_ids=tuple(
                    m.slack_member_id for m in staff.managers if m.slack_member_id
                ),
                names={s.student_id: s.name for s in await self._directory.roster(cohort_id)},
            )
        return cache[cohort_id]

    async def _message(
        self, history: HistoryRecord, kind: SlackAlertKind, info: _CohortInfo
    ) -> SlackMessage:
        settings = info.settings or AttendanceSettings(cohort_id=history.cohort_id)
        values = await load_values(
            self._histories,
            history,
            settings,
            with_warnings=kind is SlackAlertKind.BREAK_OVER_LIMIT,
        )
        name = info.names.get(history.student_id, "(이름 없음)")
        decided_by = None
        if history.interval is not None and history.interval.decided_by_id is not None:
            member = await self._directory.staff_member(history.interval.decided_by_id)
            if member is not None:
                decided_by = (
                    f"<@{member.slack_member_id}>" if member.slack_member_id else member.name
                )
        return render(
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
        if history.attend_date < business_date(self._clock.now()):
            return SendOutcome(DeliveryStatus.CANCELLED, "day_passed")
        channel_id = info.cohort.slack_channel_id if info.cohort else None
        if not channel_id:
            return SendOutcome(DeliveryStatus.FAILED, "no_channel")
        return history, kind, channel_id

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

    async def _post(self, job: AlertJob, channel_id: str, message: SlackMessage) -> DeliveryStatus:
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
            await self._deliveries.finish_alert(job, outcome, channel_id=None, ts=None, now=now)
            return outcome.status
        await self._deliveries.finish_alert(
            job,
            SendOutcome(DeliveryStatus.SENT),
            channel_id=posted.channel_id,
            ts=posted.ts,
            now=self._clock.now(),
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
        await self._deliveries.finish_update(job, error=None, retry_at=None)
        return True
