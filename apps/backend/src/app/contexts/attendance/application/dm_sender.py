"""수강생 Discord DM 발송 (재설계 문서 7·8·15~18번, decisions T58·T86·T87, 계획 R-3a).

매분 발송 작업과 ZEP 로그 수신 직후에 돈다. 여러 곳에서 함께 돌아도 한 건은 한 곳만 잡는다.
1. 오늘 히스토리 중 DM 종류가 있는 것을 큐에 넣기 (수강생 DM과 그 종류를 켠 기수만)
   1회 초과를 [경고 처리]한 휴식은 '경고 부여 확정' DM이 하나 더 들어가고(R-3b, T88), 그 경고가
   그달 2번째 이상이면 '외출 처리 예정' DM도 들어간다(T94 ④).
   입실 점검 DM은 입실 점검이 히스토리 없이 수강생·날짜로 바로 넣는다(T94 ③).
   미퇴실 DM은 HRD 5분 조회의 하루 마감이 다음 감시일 09:00으로 넣는다(R-4, T89).
2. 보낼 때가 된 DM을 한 건씩 잡아 그날 기록으로 고정 문구의 값을 채워 보낸다.
   보내지 않는 경우: DM(그 종류)을 껐음·날이 지남·근거 히스토리가 없음 → 취소
   (미퇴실 DM은 날 대신 마지막 시각(09:00 + 30분)이 지났으면 취소),
   수강생 Discord ID가 없음 → 실패(기록만, T58 ⑩).
3. Discord가 console이면 보내지 않고 로그만 남기고 보낸 것으로 기록한다. 보낸 DM은 문구를 남긴다.

lease가 지난 보내는 중 행은 `AlertSender`가 UNCERTAIN으로 바꾼다(같은 큐).
"""

import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

from app.contexts.attendance.application.notice_loader import load_day_values, load_values
from app.contexts.attendance.application.roster import RosterStudent
from app.contexts.attendance.domain.delivery import (
    BATCH_SIZE,
    VACATION_DAY,
    DmJob,
    SendOutcome,
    failure_outcome,
)
from app.contexts.attendance.domain.enums import (
    DeliveryStatus,
    DmKind,
    HistoryType,
    WarningDecision,
)
from app.contexts.attendance.domain.history_record import HistoryRecord
from app.contexts.attendance.domain.messaging import DiscordDirectory, MessagingError
from app.contexts.attendance.domain.notices import (
    ENTRY_CHECK_DMS,
    WARNING_COUNTED_DMS,
    WARNING_DMS,
    dm_kind,
    render_dm,
)
from app.contexts.attendance.domain.repositories import (
    ApprovedVacationDays,
    AttendanceSettingsRepository,
    DeliveryStore,
    HistoryStore,
)
from app.core.clock import Clock
from app.shared.time import business_date

logger = logging.getLogger(__name__)

CONSOLE_MESSAGE_ID = "console"


class DmDirectory(Protocol):
    """`app.composition.attendance_cohorts`가 구현한다."""

    async def roster(self, cohort_id: uuid.UUID) -> list[RosterStudent]: ...


@dataclass
class DmSendSummary:
    enqueued: int = 0
    results: dict[str, int] = field(default_factory=dict)  # 상태별 결과

    def count(self, status: DeliveryStatus) -> None:
        self.results[status.value] = self.results.get(status.value, 0) + 1


class StudentDmSender:
    def __init__(
        self,
        *,
        deliveries: DeliveryStore,
        histories: HistoryStore,
        settings: AttendanceSettingsRepository,
        directory: DmDirectory,
        discord: DiscordDirectory | None,
        clock: Clock,
        vacations: ApprovedVacationDays | None = None,
    ) -> None:
        """`discord`가 None이면 console(보내지 않고 로그만).

        `vacations`가 있으면 보내기 직전에 승인된 휴가 날인지 다시 본다 (VA-3c-1, V17)."""
        self._vacations = vacations
        self._deliveries = deliveries
        self._histories = histories
        self._settings = settings
        self._directory = directory
        self._discord = discord
        self._clock = clock

    async def run(self) -> DmSendSummary:
        summary = DmSendSummary()
        now = self._clock.now()
        summary.enqueued = await self._deliveries.enqueue_dms(business_date(now), now)
        rosters: dict[uuid.UUID, dict[uuid.UUID, RosterStudent]] = {}
        for _ in range(BATCH_SIZE):
            job = await self._deliveries.claim_dm(self._clock.now())
            if job is None:
                break
            summary.count(await self._send(job, rosters))
        return summary

    async def _send(
        self, job: DmJob, rosters: dict[uuid.UUID, dict[uuid.UUID, RosterStudent]]
    ) -> DeliveryStatus:
        if job.cohort_id not in rosters:
            students = await self._directory.roster(job.cohort_id)
            rosters[job.cohort_id] = {s.student_id: s for s in students}
        target = await self._target(job, rosters[job.cohort_id])
        if isinstance(target, SendOutcome):
            return await self._finish(job, target)
        user_id, content = target
        if self._discord is None:
            logger.info("출결 수강생 DM (console, 발송 %s)", job.id)
            await self._deliveries.record_dm(job, content)
            return await self._finish(
                job, SendOutcome(DeliveryStatus.SENT), message_id=CONSOLE_MESSAGE_ID
            )
        try:
            await self._discord.send_direct_message(user_id, content)
        except MessagingError as e:
            outcome = failure_outcome(e.reason, attempts=job.attempts, now=self._clock.now())
            logger.warning(
                "출결 수강생 DM 실패 (발송 %s, 이유 %s → %s)", job.id, e.reason, outcome.status
            )
            return await self._finish(job, outcome)
        await self._deliveries.record_dm(job, content)
        return await self._finish(job, SendOutcome(DeliveryStatus.SENT))

    async def _finish(
        self, job: DmJob, outcome: SendOutcome, *, message_id: str | None = None
    ) -> DeliveryStatus:
        await self._deliveries.finish_alert(
            job, outcome, channel_id=None, ts=message_id, now=self._clock.now()
        )
        return outcome.status

    async def _target(
        self, job: DmJob, students: dict[uuid.UUID, RosterStudent]
    ) -> tuple[str, str] | SendOutcome:
        """보낼 (Discord ID, 문구), 보내지 않으면 그 결과."""
        history: HistoryRecord | None = None
        entry_at: datetime | None = None
        if job.history_id is None:  # 입실 점검 DM (T94 ③)
            kind = _entry_kind(job)
            if kind is None or job.day is None or job.at is None:
                return _cancel("not_dm")
            day, entry_at = job.day, job.at
        else:
            history = await self._histories.get_history(job.cohort_id, job.history_id)
            if history is None:
                return _cancel("history_missing")
            kind = _kind(job, history)
            if kind is None:
                return _cancel("not_dm")
            day = history.attend_date
        settings = await self._settings.get_by_cohort(job.cohort_id)
        if settings is None or not settings.dm_on(kind):
            return _cancel("dm_off")
        if job.manual:
            pass  # 운영진 [다시 보내기]는 날·마지막 시각이 지나도 보낸다 (T97 ④)
        elif kind is DmKind.NO_CHECKOUT:
            if job.until is None or self._clock.now() > job.until:
                return _cancel("too_late")
        elif day < business_date(self._clock.now()):
            return _cancel("day_passed")
        if self._vacations is not None and job.student_id in await self._vacations.on_vacation(
            [job.student_id], day
        ):
            return _cancel(VACATION_DAY)
        student = students.get(job.student_id)
        if student is None:
            return _cancel("student_missing")
        user_id = student.link.discord_user_id
        if not user_id:
            return SendOutcome(DeliveryStatus.FAILED, "no_discord_id")
        if history is not None:
            values = await load_values(
                self._histories, history, settings, with_warnings=kind in WARNING_COUNTED_DMS
            )
        elif entry_at is not None:
            values = await load_day_values(self._histories, job.student_id, day, entry_at, settings)
        else:
            return _cancel("not_dm")
        return user_id, render_dm(kind, student.name, values)


def _entry_kind(job: DmJob) -> DmKind | None:
    if job.notice in ENTRY_CHECK_DMS:
        return DmKind(job.notice)
    return None


def _kind(job: DmJob, history: HistoryRecord) -> DmKind | None:
    """큐에 넣을 때 정한 종류."""
    if job.notice == DmKind.NO_CHECKOUT:
        return DmKind.NO_CHECKOUT if history.type is HistoryType.NO_CHECKOUT else None
    if job.notice in WARNING_DMS:
        # 경고 부여 확정·외출 처리 예정은 그 휴식이 경고 처리일 때만 (T88·T94 ④)
        interval = history.interval
        warned = interval is not None and interval.warning_decision is WarningDecision.WARNED
        return DmKind(job.notice) if warned else None
    return dm_kind(history)


def _cancel(reason: str) -> SendOutcome:
    return SendOutcome(DeliveryStatus.CANCELLED, reason)
