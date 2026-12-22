"""출결 1분 작업 (계획 AT-11, decisions T51·T53 ⑥·T55·T84).

매분 한 번만(Redis 잠금) 실행한다. 못 잡으면 그 회차는 건너뛴다.

1. **감시 제외 정리**: 현재 상태 행이 있는 수강생 중 감시 조건(진행 중 기수, 수강 중이고 일시 감시
   제외가 아님)에 맞지 않는 수강생은 진행 중 휴식을 지금 닫고 현재 상태 행과 다음 확인 시각을
   지운다(T53 ⑥). 앞선 날의 확인 시각이 남아 있으면 그날을 먼저 마저 처리한다.
2. **휴식 계산 시작**(T80 ④·T84 ②): 감시일에 정상 입실 마감 ~ 종료 사이 처음 도는 회차에 그
   기수의 감시 대상 수강생 모두의 다음 확인 시각을 지금으로 당긴다. ZEP에 한 번도 들어오지 않은
   수강생도 휴식(계산 시작부터)을 센다. HRD 입실 QR이 늦게 오면 HRD 조회가 깨운다.
3. **다음 확인 시각 처리**: Redis `due`가 지난 수강생마다 그 확인 시각의 날 일정으로 지금까지의
   시간 기준 처리(휴식 행·1회·1일 제한·결석 처리 대상, 수업 종료, 밤을 넘긴 준비)를 하고
   다음 확인 시각을 다시 쓴다. 감시일이 아닌 날은 휴식을 계산하지 않는다.

수강생마다 ZEP 수신과 같은 수강생 잠금 안에서 처리한다. 한 수강생이 실패해도 나머지는 계속한다.
"""

import logging
import uuid
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import date, datetime
from typing import Protocol

from app.contexts.attendance.application.roster import RosterStudent, build_entries
from app.contexts.attendance.application.zep_ingest import ZepCoordinator
from app.contexts.attendance.domain.repositories import ZepRecordStore
from app.contexts.attendance.domain.schedule import DaySchedule, is_monitoring_day
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.attendance.domain.state import (
    DayRecord,
    Outcome,
    Presence,
    advance,
    close_now,
)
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

    async def start_day(self, cohort_id: uuid.UUID, day: date) -> bool: ...

    async def clear_day(self, cohort_id: uuid.UUID, day: date) -> None: ...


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
    seeded: int = 0  # 휴식 계산을 시작한 기수
    left: int = 0  # 감시 제외로 정리한 수강생
    failed: int = 0


@dataclass(frozen=True, slots=True)
class _Watch:
    settings: AttendanceSettings
    monitored: frozenset[uuid.UUID]
    linked: frozenset[uuid.UUID]  # HRD 훈련생 ID가 있는 수강생


class AttendanceTickService:
    def __init__(
        self,
        *,
        settings: TickSettings,
        directory: TickDirectory,
        records: ZepRecordStore,
        coordinator: TickCoordinator,
        clock: Clock,
        uow: UnitOfWork,
    ) -> None:
        self._settings = settings
        self._directory = directory
        self._records = records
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
        early = await self._coordinator.due_until(now)
        cohorts = (
            {c for c, _ in owners}
            | {c for c, _, _ in early}
            | set(await self._directory.ongoing_cohort_ids())
        )
        watched = await self._watched(cohorts, business_date(now))
        settings_of = {c: w.settings for c, w in watched.items()}
        for cohort_id, student_id in owners:
            if _is_watched(watched, cohort_id, student_id):
                continue
            settings = settings_of.get(cohort_id) or await self._settings.get_by_cohort(cohort_id)
            linked = cohort_id in watched and student_id in watched[cohort_id].linked
            work = self._leave(cohort_id, student_id, settings, now, linked=linked)
            if await self._guard(result, work):
                result.left += 1
        monitoring: dict[tuple[uuid.UUID, date], bool] = {}
        for watching in watched.values():
            if await self._start_day(watching, now, monitoring):
                result.seeded += 1
        for cohort_id, student_id, _ in await self._coordinator.due_until(now):
            watch = watched.get(cohort_id)
            if watch is None or student_id not in watch.monitored:
                # 감시 대상이 아니거나 위에서 정리함: 확인 시각만 지운다
                await self._coordinator.set_due(cohort_id, student_id, None)
                continue
            await self._guard(result, self._advance(result, watch, student_id, now, monitoring))
        return result

    async def _start_day(
        self, watch: _Watch, now: datetime, monitoring: dict[tuple[uuid.UUID, date], bool]
    ) -> bool:
        """정상 입실 마감 ~ 종료 사이 처음이면 감시 대상 모두의 확인 시각을 지금으로."""
        settings = watch.settings
        today = business_date(now)
        schedule = DaySchedule.of(settings, today)
        if not schedule.entry_deadline <= now < schedule.end:
            return False
        if not await self._monitoring(settings, today, monitoring):
            return False
        if not await self._coordinator.start_day(settings.cohort_id, today):
            return False
        try:
            for student_id in watch.monitored:
                due = await self._coordinator.due_of(settings.cohort_id, student_id)
                if due is None or due > now:
                    await self._coordinator.set_due(settings.cohort_id, student_id, now)
        except Exception:
            await self._coordinator.clear_day(settings.cohort_id, today)
            raise
        return True

    async def _monitoring(
        self,
        settings: AttendanceSettings,
        day: date,
        cache: dict[tuple[uuid.UUID, date], bool],
    ) -> bool:
        key = (settings.cohort_id, day)
        if key not in cache:
            holidays = await self._directory.public_holidays(day, day)
            cache[key] = is_monitoring_day(settings, day, holidays)
        return cache[key]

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
            linked = frozenset(e.student.student_id for e in entries if e.student.hrd_trainee_id)
            found[cohort_id] = _Watch(settings, monitored, linked)
        return found

    async def _advance(
        self,
        result: TickResult,
        watch: _Watch,
        student_id: uuid.UUID,
        now: datetime,
        monitoring: dict[tuple[uuid.UUID, date], bool],
    ) -> None:
        settings = watch.settings
        cohort_id = settings.cohort_id
        async with self._coordinator.lock(cohort_id, student_id):
            due = await self._coordinator.due_of(cohort_id, student_id)
            if due is None or due > now:
                return  # 그사이 ZEP 수신이 처리했다
            schedule = DaySchedule.of(settings, business_date(due))
            watching = await self._monitoring(settings, schedule.day, monitoring)
            async with self._uow:
                before = await self._records.presence(student_id)
                out = await self._step(
                    student_id,
                    before or Presence(),
                    now,
                    schedule,
                    advance,
                    linked=student_id in watch.linked,
                    monitoring=watching,
                )
                # 한 번도 들어오지 않은 수강생은 현재 상태 행을 만들지 않는다
                keep = before is not None or out.presence != Presence()
                await self._save(
                    cohort_id, student_id, schedule.day, out, out.presence if keep else None
                )
                result.advanced += 1
            await self._coordinator.set_due(cohort_id, student_id, out.due)

    async def _leave(
        self,
        cohort_id: uuid.UUID,
        student_id: uuid.UUID,
        settings: AttendanceSettings | None,
        now: datetime,
        *,
        linked: bool,
    ) -> None:
        """감시 제외: 진행 중 휴식을 지금 닫고 현재 상태 행·확인 시각을 지운다 (T53 ⑥)."""
        today = business_date(now)
        async with self._coordinator.lock(cohort_id, student_id):
            async with self._uow:
                presence = await self._records.presence(student_id)
                if presence is not None and settings is not None:
                    cache: dict[tuple[uuid.UUID, date], bool] = {}
                    due = await self._coordinator.due_of(cohort_id, student_id)
                    if due is not None and business_date(due) < today:
                        schedule = DaySchedule.of(settings, business_date(due))
                        watching = await self._monitoring(settings, schedule.day, cache)
                        out = await self._step(
                            student_id,
                            presence,
                            now,
                            schedule,
                            advance,
                            linked=linked,
                            monitoring=watching,
                        )
                        await self._save(cohort_id, student_id, schedule.day, out, out.presence)
                        presence = out.presence
                    schedule = DaySchedule.of(settings, today)
                    watching = await self._monitoring(settings, today, cache)
                    out = await self._step(
                        student_id,
                        presence,
                        now,
                        schedule,
                        close_now,
                        linked=linked,
                        monitoring=watching,
                    )
                    await self._save(cohort_id, student_id, today, out, None)
                elif presence is not None:
                    await self._save(cohort_id, student_id, today, Outcome(presence), None)
            await self._coordinator.set_due(cohort_id, student_id, None)

    async def _step(
        self,
        student_id: uuid.UUID,
        presence: Presence,
        now: datetime,
        schedule: DaySchedule,
        step: Step,
        *,
        linked: bool,
        monitoring: bool,
    ) -> Outcome:
        record = await self._records.day_record(
            student_id, schedule, linked=linked, monitoring=monitoring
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
            totals=out.totals,
        )


def _is_watched(
    watched: dict[uuid.UUID, _Watch], cohort_id: uuid.UUID, student_id: uuid.UUID
) -> bool:
    watch = watched.get(cohort_id)
    return watch is not None and student_id in watch.monitored
