"""수강생 Discord DM 발송 (decisions T58 ⑦⑧⑩·T62, 계획 AT-13c-2a).

`StudentDmSender`는 매분 발송 작업과 ZEP 수신·1분 작업 직후에 돈다. 여러 곳에서 함께 돌아도
한 건은 한 곳만 잡는다.
1. lease가 지난 보내는 중 행 → UNCERTAIN (전달 여부 모름, 자동으로 다시 보내지 않음)
2. 보낼 때가 된 DM을 한 건씩 잡아, 그날 기록으로 고정 문구의 값을 채워 보낸다.
   보내지 않는 경우: DM을 껐음·날이 지남·미입실 DM이 경계 분에서 5분 넘게 늦음·근거 히스토리를
   운영진이 이미 처리함(T62 ⑤)·미입실인데 그사이 준비함·경고가 취소됨 → 취소.
   운영진 처리 결과 DM(T63)은 처리한 그날 안에 보내고, 그사이 다시 골랐으면 취소한다.
   출결 정정 DM(T63)도 처리한 그날 안에 보내고, 그사이 정정이 취소됐으면 만들 때·수정 DM은 취소한다.
   수강생 Discord ID가 없음 → 실패(기록만, T58 ⑩).
3. Discord가 console이면 보내지 않고 로그만 남기고 보낸 것으로 기록한다.
   보낸 DM은 문구와 알린 예정 출결을 남긴다(정정 불필요 DM 대상, T63).

`NoEntryPlanner`는 1분 작업 뒤에 돌며, 수강생 DM을 켠 진행 중 기수의 감시일에 지각 경계 분부터
5분 안이면 그날 '수강 준비 완료'가 없는 감시 대상 수강생의 미입실 DM을 큐에 넣는다(T62 ④).
"""

import logging
import uuid
from dataclasses import dataclass, field
from datetime import date
from typing import Protocol

from app.contexts.attendance.application.roster import RosterStudent, build_entries
from app.contexts.attendance.domain.correction import Correction
from app.contexts.attendance.domain.delivery import (
    BATCH_SIZE,
    DmJob,
    SendOutcome,
    failure_outcome,
)
from app.contexts.attendance.domain.enums import (
    CHECK_DM_KINDS,
    CORRECTION_DM_KINDS,
    BreakKind,
    CheckStatus,
    DeliveryStatus,
    DmKind,
    HistoryType,
)
from app.contexts.attendance.domain.history_check import HistoryRecord
from app.contexts.attendance.domain.messaging import DiscordDirectory, MessagingError
from app.contexts.attendance.domain.repositories import (
    AttendanceSettingsRepository,
    CorrectionStore,
    DayHistoryStore,
    DeliveryStore,
    DmQueue,
    HistoryStore,
)
from app.contexts.attendance.domain.schedule import DaySchedule, is_monitoring_day
from app.contexts.attendance.domain.student_dm import (
    BuiltDm,
    DmContext,
    build,
    no_entry_trigger,
    render,
)
from app.core.clock import Clock
from app.shared.time import business_date

logger = logging.getLogger(__name__)

CONSOLE_MESSAGE_ID = "console"


class DmDirectory(Protocol):
    """`app.composition.attendance_cohorts`가 구현한다."""

    async def roster(self, cohort_id: uuid.UUID) -> list[RosterStudent]: ...

    async def ongoing_cohort_ids(self) -> list[uuid.UUID]: ...

    async def public_holidays(self, start: date, end: date) -> set[date]: ...


@dataclass
class DmSendSummary:
    expired: int = 0
    results: dict[str, int] = field(default_factory=dict)  # 상태별 결과

    def count(self, status: DeliveryStatus) -> None:
        self.results[status.value] = self.results.get(status.value, 0) + 1


class StudentDmSender:
    def __init__(
        self,
        *,
        deliveries: DeliveryStore,
        histories: HistoryStore,
        day_histories: DayHistoryStore,
        corrections: CorrectionStore,
        settings: AttendanceSettingsRepository,
        directory: DmDirectory,
        discord: DiscordDirectory | None,
        clock: Clock,
    ) -> None:
        """`discord`가 None이면 console(보내지 않고 로그만)."""
        self._deliveries = deliveries
        self._corrections = corrections
        self._histories = histories
        self._day_histories = day_histories
        self._settings = settings
        self._directory = directory
        self._discord = discord
        self._clock = clock

    async def run(self) -> DmSendSummary:
        summary = DmSendSummary()
        summary.expired = await self._deliveries.expire_leases(self._clock.now())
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
        user_id, built, name = target
        content = _content(built, name)
        if self._discord is None:
            logger.info("출결 수강생 DM (console, 발송 %s, 종류 %s)", job.id, job.kind)
            await self._deliveries.record_dm(job.id, built.template.value, built.predicted)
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
        await self._deliveries.record_dm(job.id, built.template.value, built.predicted)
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
    ) -> tuple[str, BuiltDm, str] | SendOutcome:
        """보낼 (Discord ID, 문구, 수강생 이름), 보내지 않으면 그 결과."""
        now = self._clock.now()
        day = business_date(job.at)  # 일이 생긴(처리한) 날: 이날이 지나면 보내지 않는다
        settings = await self._settings.get_by_cohort(job.cohort_id)
        if settings is None or not settings.student_dm_enabled:
            return _cancel("dm_off")
        if business_date(now) > day:
            return _cancel("day_passed")
        if job.expires_at is not None and now >= job.expires_at:
            return _cancel("too_late")
        history = None
        if job.history_id is not None:
            history = await self._histories.get_history(job.cohort_id, job.history_id)
            if history is None:
                return _cancel("history_missing")
            pending = history.check_status is CheckStatus.PENDING
            if job.kind not in CHECK_DM_KINDS and history.needs_check and not pending:
                return _cancel("already_checked")
            day = history.attend_date  # 값은 사유 발생일 기록으로
        correction = None
        if job.kind in CORRECTION_DM_KINDS:
            if job.correction_id is not None:
                correction = await self._corrections.get_correction(
                    job.cohort_id, job.correction_id
                )
            if correction is None:
                return _cancel("correction_missing")
            day = correction.attend_date
        types = (await self._day_histories.history_types(job.cohort_id, day)).get(
            job.student_id, set()
        )
        if job.kind is DmKind.NO_ENTRY and HistoryType.READY in types:
            return _cancel("ready")
        student = students.get(job.student_id)
        if student is None:
            return _cancel("student_missing")
        user_id = student.link.discord_user_id
        if not user_id:
            return SendOutcome(DeliveryStatus.FAILED, "no_discord_id")
        schedule = DaySchedule.of(settings, day)
        built = build(await self._context(job, schedule, history, types, correction))
        if isinstance(built, str):
            return _cancel(built)
        return user_id, built, student.name

    async def _context(
        self,
        job: DmJob,
        schedule: DaySchedule,
        history: HistoryRecord | None,
        types: set[HistoryType],
        correction: Correction | None,
    ) -> DmContext:
        day = schedule.day
        ready_at = await self._histories.ready_at(job.student_id, day)
        intervals = await self._histories.day_intervals(job.student_id, day)
        checks: dict[uuid.UUID, HistoryRecord] = {}
        if job.kind is DmKind.LOW_PARTICIPATION:
            for row in intervals:
                if row.kind is not BreakKind.ZEP_EXIT:
                    continue
                check = await self._histories.history_by_break(row.id, HistoryType.EXIT_OVER_LIMIT)
                if check is not None:
                    checks[row.id] = check
        evidence: list[HistoryRecord] = []
        if job.kind is DmKind.CORRECTION_CREATED and correction is not None:
            for history_id in correction.history_ids:
                found = await self._histories.get_history(job.cohort_id, history_id)
                if found is not None:
                    evidence.append(found)
        month_warnings = 0
        if job.kind is DmKind.WARNING_CANCELED or any(
            h.type is HistoryType.BREAK_OVER_LIMIT for h in evidence
        ):
            month_warnings = len(await self._histories.month_warnings(job.student_id, day))
        return DmContext(
            kind=job.kind,
            at=job.at,
            schedule=schedule,
            ready_at=ready_at,
            intervals=intervals,
            history=history,
            break_id=job.break_id,
            exit_checks=checks,
            low_participation_sent=HistoryType.LOW_PARTICIPATION in types,
            month_warnings=month_warnings,
            preset=dict(job.values),
            correction=correction,
            evidence=evidence,
        )


def _cancel(reason: str) -> SendOutcome:
    return SendOutcome(DeliveryStatus.CANCELLED, reason)


def _content(built: BuiltDm, name: str) -> str:
    return render(built.template, {**built.values, "이름": name})


class NoEntryPlanner:
    """1분 작업 뒤: 미입실 DM을 큐에 넣는다 (T60 ①·T62 ④)."""

    def __init__(
        self,
        *,
        dms: DmQueue,
        day_histories: DayHistoryStore,
        settings: AttendanceSettingsRepository,
        directory: DmDirectory,
        clock: Clock,
    ) -> None:
        self._dms = dms
        self._day_histories = day_histories
        self._settings = settings
        self._directory = directory
        self._clock = clock

    async def enqueue(self) -> int:
        """새로 넣은 수."""
        now = self._clock.now()
        today = business_date(now)
        added = 0
        holidays: set[date] | None = None
        for cohort_id in await self._directory.ongoing_cohort_ids():
            settings = await self._settings.get_by_cohort(cohort_id)
            if settings is None or not settings.student_dm_enabled:
                continue
            schedule = DaySchedule.of(settings, today)
            if no_entry_trigger(cohort_id, schedule, now) is None:
                continue
            if holidays is None:
                holidays = await self._directory.public_holidays(today, today)
            if not is_monitoring_day(settings, today, holidays):
                continue
            types = await self._day_histories.history_types(cohort_id, today)
            entries = build_entries(await self._directory.roster(cohort_id), today)
            for entry in entries:
                student_id = entry.student.student_id
                if not entry.monitored or HistoryType.READY in types.get(student_id, set()):
                    continue
                trigger = no_entry_trigger(student_id, schedule, now)
                if trigger is None:
                    continue
                added += await self._dms.enqueue_dms(
                    cohort_id,
                    student_id,
                    [trigger],
                    revision=settings.delivery_revision,
                    now=now,
                )
        return added
