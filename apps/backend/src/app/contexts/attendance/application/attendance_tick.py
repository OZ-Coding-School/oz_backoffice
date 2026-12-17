"""출결 1분 작업 (계획 AT-11, decisions T51·T53 ⑥·T55).

매분 한 번만(Redis 잠금) 실행한다. 못 잡으면 그 회차는 건너뛴다.

1. **감시 제외 정리**: 현재 상태 행이 있는 수강생 중 감시 조건(진행 중 기수, 수강 중이고 일시 감시
   제외가 아님)에 맞지 않는 수강생은 진행 중 구간을 지금 닫고 현재 상태 행과 다음 확인 시각을
   지운다(T53 ⑥). 앞선 날의 확인 시각이 남아 있으면 그날을 먼저 마저 처리한다.
2. **다음 확인 시각 처리**: Redis `due`가 지난 수강생마다 그 확인 시각의 날 일정으로 지금까지의
   시간 기준 처리(1회 제한·하루 총량 도달, 진행 중 구간 행, 수업 종료, 밤을 넘긴 준비)를 하고
   다음 확인 시각을 다시 쓴다. 감시일이 아닌 날은 처리하지 않고, 카메라를 켠 채면 다음 날 0시로
   미룬다. 수강생 DM을 켠 기수면 새 히스토리의 DM을 발송 큐에 넣는다(T62).

수강생마다 ZEP 수신과 같은 수강생 잠금 안에서 처리한다. 한 수강생이 실패해도 나머지는 계속한다.
"""

import logging
import uuid
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Protocol

from app.contexts.attendance.application.roster import RosterStudent, build_entries
from app.contexts.attendance.application.zep_ingest import ZepCoordinator
from app.contexts.attendance.domain.enums import BreakKind
from app.contexts.attendance.domain.repositories import DmQueue, ZepRecordStore
from app.contexts.attendance.domain.schedule import DaySchedule, at_minute, is_monitoring_day
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.attendance.domain.state import (
    DayRecord,
    Outcome,
    Presence,
    advance,
    close_now,
    open_since,
)
from app.contexts.attendance.domain.student_dm import history_triggers
from app.core.clock import Clock
from app.core.uow import UnitOfWork
from app.shared.errors import AppError
from app.shared.time import business_date

logger = logging.getLogger(__name__)

Step = Callable[[Presence, DayRecord, datetime, DaySchedule], Outcome]


class TickCoordinator(ZepCoordinator, Protocol):
    async def due_until(self, now: datetime) -> list[tuple[uuid.UUID, uuid.UUID, datetime]]: ...

    async def due_of(self, cohort_id: uuid.UUID, student_id: uuid.UUID) -> datetime | None: ...

    def tick(self) -> AbstractAsyncContextManager[bool]: ...


class TickSettings(Protocol):
    async def get_by_cohort(self, cohort_id: uuid.UUID) -> AttendanceSettings | None: ...


class TickDirectory(Protocol):
    """`app.composition.attendance_cohorts`가 구현한다."""

    async def roster(self, cohort_id: uuid.UUID) -> list[RosterStudent]: ...

    async def ongoing_cohort_ids(self) -> list[uuid.UUID]: ...

    async def public_holidays(self, start: date, end: date) -> set[date]: ...


@dataclass(slots=True)
class TickResult:
    skipped: bool = False  # 다른 실행이 잠금을 잡고 있음
    advanced: int = 0  # 시간 기준 처리한 수강생
    deferred: int = 0  # 감시일이 아니라 미룬 수강생
    left: int = 0  # 감시 제외로 정리한 수강생
    failed: int = 0
    needs_check: list[str] = field(default_factory=list)  # 새 확인 필요 히스토리 유형


@dataclass(frozen=True, slots=True)
class _Watch:
    settings: AttendanceSettings
    monitored: frozenset[uuid.UUID]


class AttendanceTickService:
    def __init__(
        self,
        *,
        settings: TickSettings,
        directory: TickDirectory,
        records: ZepRecordStore,
        dms: DmQueue,
        coordinator: TickCoordinator,
        clock: Clock,
        uow: UnitOfWork,
    ) -> None:
        self._settings = settings
        self._directory = directory
        self._records = records
        self._dms = dms
        self._coordinator = coordinator
        self._clock = clock
        self._uow = uow

    async def run(self) -> TickResult:
        async with self._coordinator.tick() as acquired:
            if not acquired:
                return TickResult(skipped=True)
            return await self._run(self._clock.now())

    async def _run(self, now: datetime) -> TickResult:
        result = TickResult()
        owners = await self._records.presence_owners()
        dues = await self._coordinator.due_until(now)
        cohorts = {c for c, _ in owners} | {c for c, _, _ in dues}
        watched = await self._watched(cohorts, business_date(now))
        settings_of = {c: w.settings for c, w in watched.items()}
        for cohort_id, student_id in owners:
            if _is_watched(watched, cohort_id, student_id):
                continue
            settings = settings_of.get(cohort_id) or await self._settings.get_by_cohort(cohort_id)
            if await self._guard(result, self._leave(cohort_id, student_id, settings, now)):
                result.left += 1
        monitoring: dict[tuple[uuid.UUID, date], bool] = {}
        for cohort_id, student_id, _ in dues:
            watch = watched.get(cohort_id)
            if watch is None or student_id not in watch.monitored:
                # 현재 상태 행이 없거나 위에서 정리함: 확인 시각만 지운다
                await self._coordinator.set_due(cohort_id, student_id, None)
                continue
            await self._guard(
                result, self._advance(result, watch.settings, student_id, now, monitoring)
            )
        return result

    @staticmethod
    async def _guard(result: TickResult, work: Awaitable[None]) -> bool:
        """수강생 하나의 실패(잠금 대기 초과 등)는 남기고 계속한다."""
        try:
            await work
        except AppError as e:
            result.failed += 1
            logger.warning("attendance tick failed: %s", e.code)
            return False
        return True

    async def _watched(self, cohort_ids: set[uuid.UUID], today: date) -> dict[uuid.UUID, _Watch]:
        """감시 조건에 맞는 기수(진행 중·설정 있음)와 그 감시 대상 수강생."""
        if not cohort_ids:
            return {}
        ongoing = set(await self._directory.ongoing_cohort_ids())
        found: dict[uuid.UUID, _Watch] = {}
        for cohort_id in cohort_ids & ongoing:
            settings = await self._settings.get_by_cohort(cohort_id)
            if settings is None:
                continue
            entries = build_entries(await self._directory.roster(cohort_id), today)
            monitored = frozenset(e.student.student_id for e in entries if e.monitored)
            found[cohort_id] = _Watch(settings, monitored)
        return found

    async def _is_monitoring_day(self, settings: AttendanceSettings, day: date) -> bool:
        holidays = await self._directory.public_holidays(day, day)
        return is_monitoring_day(settings, day, holidays)

    async def _advance(
        self,
        result: TickResult,
        settings: AttendanceSettings,
        student_id: uuid.UUID,
        now: datetime,
        monitoring: dict[tuple[uuid.UUID, date], bool],
    ) -> None:
        cohort_id = settings.cohort_id
        async with self._coordinator.lock(cohort_id, student_id):
            due = await self._coordinator.due_of(cohort_id, student_id)
            if due is None or due > now:
                return  # 그사이 ZEP 수신이 처리했다
            day = business_date(due)
            key = (cohort_id, day)
            if key not in monitoring:
                monitoring[key] = await self._is_monitoring_day(settings, day)
            async with self._uow:
                presence = await self._records.presence(student_id)
                if presence is None:
                    next_due = None
                elif not monitoring[key]:
                    next_due = _next_midnight(presence, day)
                    result.deferred += 1
                else:
                    schedule = DaySchedule.of(settings, day)
                    out = await self._step(cohort_id, student_id, presence, now, schedule, advance)
                    inserted = await self._save(
                        cohort_id, student_id, schedule.day, out, out.presence
                    )
                    if settings.student_dm_enabled:
                        await self._dms.enqueue_dms(
                            cohort_id,
                            student_id,
                            history_triggers(out.histories, inserted, out.returned, now),
                            revision=settings.delivery_revision,
                            now=now,
                        )
                    next_due = out.due
                    result.advanced += 1
                    result.needs_check += [h.type.value for h in out.histories if h.needs_check]
            await self._coordinator.set_due(cohort_id, student_id, next_due)

    async def _leave(
        self,
        cohort_id: uuid.UUID,
        student_id: uuid.UUID,
        settings: AttendanceSettings | None,
        now: datetime,
    ) -> None:
        """감시 제외: 진행 중 구간을 지금 닫고 현재 상태 행·확인 시각을 지운다 (T53 ⑥)."""
        today = business_date(now)
        async with self._coordinator.lock(cohort_id, student_id):
            async with self._uow:
                presence = await self._records.presence(student_id)
                if presence is not None and settings is not None:
                    due = await self._coordinator.due_of(cohort_id, student_id)
                    if due is not None and business_date(due) < today:
                        schedule = DaySchedule.of(settings, business_date(due))
                        out = await self._step(
                            cohort_id, student_id, presence, now, schedule, advance
                        )
                        await self._save(cohort_id, student_id, schedule.day, out, out.presence)
                        presence = out.presence
                    schedule = DaySchedule.of(settings, today)
                    out = await self._step(
                        cohort_id, student_id, presence, now, schedule, close_now
                    )
                    await self._save(cohort_id, student_id, today, out, None)
                elif presence is not None:
                    await self._save(cohort_id, student_id, today, Outcome(presence), None)
            await self._coordinator.set_due(cohort_id, student_id, None)

    async def _step(
        self,
        cohort_id: uuid.UUID,
        student_id: uuid.UUID,
        presence: Presence,
        now: datetime,
        schedule: DaySchedule,
        step: Step,
    ) -> Outcome:
        record = await self._records.day_record(
            student_id,
            schedule.day,
            break_since=open_since(presence, BreakKind.CAMERA_OFF, schedule),
            exit_since=open_since(presence, BreakKind.ZEP_EXIT, schedule),
        )
        return step(presence, record, now, schedule)

    async def _save(
        self,
        cohort_id: uuid.UUID,
        student_id: uuid.UUID,
        day: date,
        out: Outcome,
        presence: Presence | None,
    ) -> set[uuid.UUID]:
        return await self._records.save_zep(
            cohort_id,
            student_id,
            day,
            presence=presence,
            breaks=out.breaks,
            histories=out.histories,
            followed_exit=out.followed_exit,
        )


def _is_watched(
    watched: dict[uuid.UUID, _Watch], cohort_id: uuid.UUID, student_id: uuid.UUID
) -> bool:
    watch = watched.get(cohort_id)
    return watch is not None and student_id in watch.monitored


def _next_midnight(presence: Presence, day: date) -> datetime | None:
    """감시일이 아닌 날: 카메라를 켠 채면 다음 날 0시에 다시 본다."""
    if presence.online and presence.camera_on:
        return at_minute(day + timedelta(days=1), 0)
    return None
