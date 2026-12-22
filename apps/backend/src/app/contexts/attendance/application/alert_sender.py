"""출결 Slack 운영진 즉시 알림 발송 (decisions T21·T58, 계획 AT-13a).

매분 작업과 ZEP 로그 수신 직후에 돈다. 여러 곳에서 함께 돌아도 한 건은 한 곳만 잡는다.
1. lease가 지난 보내는 중 행 → UNCERTAIN (전달 여부 모름, 자동으로 다시 보내지 않음)
2. 오늘 수업 중 확인 필요 히스토리를 큐에 넣기 (Slack 운영진 알림을 켠 기수만)
3. 보낼 때가 된 알림을 한 건씩 잡아 보낸다. 그사이 알림을 껐으면 취소, 날이 지났으면 취소,
   과정 알림 채널이 없으면 실패. 메시지는 지금 히스토리 상태로 만든다 (T58 ⑫).
4. 고치기 예약이 있는 보낸 메시지를 한 건씩 잡아 지금 상태로 다시 그린다 (T58 ④).

08:00 아침 요약은 출결 재설계에서 없앴다(T81 ⑧, R-1).
"""

import logging
import uuid
from dataclasses import dataclass, field
from typing import Protocol

from app.contexts.attendance.application.roster import RosterStudent
from app.contexts.attendance.application.settings_service import (
    AlertStaff,
    AlertStaffMember,
    AttendanceCohort,
)
from app.contexts.attendance.domain.alerts import (
    AlertContext,
    DayFacts,
    SlackMessage,
    day_facts,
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
from app.contexts.attendance.domain.enums import DeliveryStatus
from app.contexts.attendance.domain.history_check import HistoryRecord
from app.contexts.attendance.domain.messaging import MessagingError, SlackPoster
from app.contexts.attendance.domain.repositories import (
    AttendanceSettingsRepository,
    DeliveryStore,
    HistoryStore,
)
from app.contexts.attendance.domain.schedule import DaySchedule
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

    async def user_names(self, user_ids: set[uuid.UUID]) -> dict[uuid.UUID, str]: ...

    async def staff_member(self, user_id: uuid.UUID) -> AlertStaffMember | None:
        """처리자 직원 정보 (Slack 멤버 ID 태그용). 직원이 아니면 None."""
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

    async def _message(self, history: HistoryRecord, info: _CohortInfo) -> SlackMessage:
        checker = checker_slack = None
        if history.checked_by is not None:
            member = await self._directory.staff_member(history.checked_by)
            checker_slack = member.slack_member_id if member else None
            checker = (await self._directory.user_names({history.checked_by})).get(
                history.checked_by
            )
        cohort = info.cohort
        label = cohort_label(cohort)
        settings = info.settings
        facts: DayFacts | None = None
        if settings is not None:
            day = history.attend_date
            facts = day_facts(
                DaySchedule.of(settings, day),
                await self._histories.ready_at(history.student_id, day),
                await self._histories.day_intervals(history.student_id, day),
                history.occurred_at,
                self._clock.now(),
            )
        return render(
            AlertContext(
                history=history,
                student_name=info.names.get(history.student_id, "(이름 없음)"),
                cohort_label=label,
                break_limit_minutes=settings.break_limit_minutes if settings else 0,
                assistant_slack_ids=info.assistant_slack_ids,
                detail_url=history_url(self._frontend, history),
                checked_by_name=checker,
                checked_by_slack_id=checker_slack,
                facts=facts,
            )
        )

    async def _target(
        self, job: AlertJob, info: _CohortInfo
    ) -> tuple[HistoryRecord, str] | SendOutcome:
        """보낼 히스토리와 채널, 보내지 않으면 그 결과."""
        history = await self._histories.get_history(job.cohort_id, job.history_id)
        if history is None:
            return SendOutcome(DeliveryStatus.CANCELLED, "history_missing")
        if info.settings is None or not info.settings.slack_alerts_enabled:
            return SendOutcome(DeliveryStatus.CANCELLED, "alerts_off")
        if history.attend_date < business_date(self._clock.now()):
            return SendOutcome(DeliveryStatus.CANCELLED, "day_passed")
        channel_id = info.cohort.slack_channel_id if info.cohort else None
        if not channel_id:
            return SendOutcome(DeliveryStatus.FAILED, "no_channel")
        return history, channel_id

    async def _send(self, job: AlertJob, cache: dict[uuid.UUID, _CohortInfo]) -> DeliveryStatus:
        info = await self._info(job.cohort_id, cache)
        target = await self._target(job, info)
        if isinstance(target, SendOutcome):
            await self._deliveries.finish_alert(
                job, target, channel_id=None, ts=None, now=self._clock.now()
            )
            return target.status
        history, channel_id = target
        return await self._post(job, channel_id, await self._message(history, info))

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
        if history is None:
            await self._deliveries.finish_update(job, error="history_missing", retry_at=None)
            return False
        message = await self._message(history, await self._info(job.cohort_id, cache))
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
