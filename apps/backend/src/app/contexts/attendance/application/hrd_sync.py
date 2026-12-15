"""HRD 출결 동기화 (decisions T38·T40·T49, 계획 AT-8b).

- 5분 조회(`poll`): 진행 중 기수 전부의 감시일을 감시 시작 ~ 다음 날 0시 10분 동안 받는다.
- 다음 날 재조회(`recheck_daily`, 매일 06:00): 전날(감시일이면)과, 어제까지 'HRD 반영'을 체크하고
  아직 재조회하지 않은 확인 항목의 날짜를 다시 받아 덮어쓰고 일치·불일치를 매긴다.
- 날짜별 다시 동기화(`resync`): 운영진 버튼. 그날을 재조회와 같이 처리한다.

월별 출결 한 번에 기수 한 달치가 온다. 수강생과 연결되지 않은 HRD 행은 저장하지 않고 건수만
돌려준다. 일자 행은 HRD 값이 처음 올 때 만들고, HRD 칸은 바뀐 것만 고친다.
"""

import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Protocol

from app.contexts.attendance.application.roster import RosterStudent
from app.contexts.attendance.domain.enums import HrdRecheckResult
from app.contexts.attendance.domain.hrd_sync import HrdDayValues, poll_dates, recheck_result
from app.contexts.attendance.domain.repositories import (
    AttendanceRecordStore,
    AttendanceSettingsRepository,
)
from app.contexts.attendance.domain.schedule import at_minute, is_monitoring_day
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.audit.application.recorder import AuditRecorder
from app.core.clock import Clock
from app.core.uow import UnitOfWork
from app.integrations.hrd.client import HrdAttendance
from app.shared.errors import (
    BusinessRuleViolation,
    ConflictError,
    NotFoundError,
    ServiceUnavailableError,
)
from app.shared.time import business_date


class HrdAttendanceSource(Protocol):
    async def monthly_attendance(
        self, course_id: str, degree: int, year: int, month: int
    ) -> list[HrdAttendance]: ...


class HrdSyncDirectory(Protocol):
    """`app.composition.attendance_cohorts`가 구현한다."""

    async def hrd_course(self, cohort_id: uuid.UUID) -> tuple[str, int] | None: ...

    async def roster(self, cohort_id: uuid.UUID) -> list[RosterStudent]: ...

    async def ongoing_cohort_ids(self) -> list[uuid.UUID]: ...

    async def public_holidays(self, start: date, end: date) -> set[date]: ...


@dataclass(frozen=True, slots=True)
class HrdSyncResult:
    day: date
    hrd_rows: int  # 그날 HRD 행
    created: int  # 새로 만든 일자 행
    updated: int  # HRD 칸이 바뀐 일자 행
    unlinked: int  # 수강생과 연결되지 않아 저장하지 않은 HRD 행
    recheck_match: int = 0  # 'HRD 반영' 확인 항목 중 일치
    recheck_mismatch: int = 0  # 불일치


def _not_configured() -> ServiceUnavailableError:
    return ServiceUnavailableError("HRD-Net 연동이 설정되지 않았습니다.", code="hrd_not_configured")


def _values(record: HrdAttendance) -> HrdDayValues:
    return HrdDayValues(
        entry_minute=record.entry_minute,
        exit_minute=record.exit_minute,
        status_code=record.code,
        status_name=record.status_name or None,
    )


class HrdAttendanceSyncService:
    def __init__(
        self,
        *,
        directory: HrdSyncDirectory,
        settings: AttendanceSettingsRepository,
        store: AttendanceRecordStore,
        source: HrdAttendanceSource | None,
        audit: AuditRecorder,
        clock: Clock,
        uow: UnitOfWork,
    ) -> None:
        self._directory = directory
        self._settings = settings
        self._store = store
        self._source = source
        self._audit = audit
        self._clock = clock
        self._uow = uow

    async def poll(self) -> dict[uuid.UUID, list[HrdSyncResult] | str]:
        """5분 조회. 조회할 날이 없는 기수는 결과에 넣지 않는다."""
        now = self._clock.now()
        today = business_date(now)
        holidays = await self._directory.public_holidays(today - timedelta(days=1), today)
        plan: dict[uuid.UUID, list[date]] = {}
        for cohort_id in await self._directory.ongoing_cohort_ids():
            dates = poll_dates(await self._cohort_settings(cohort_id), now, holidays)
            if dates:
                plan[cohort_id] = dates
        return await self._run(plan, recheck=False)

    async def recheck_daily(self) -> dict[uuid.UUID, list[HrdSyncResult] | str]:
        """다음 날 재조회 (매일 06:00)."""
        now = self._clock.now()
        today = business_date(now)
        yesterday = today - timedelta(days=1)
        holidays = await self._directory.public_holidays(yesterday, yesterday)
        plan: dict[uuid.UUID, list[date]] = {}
        for cohort_id in await self._directory.ongoing_cohort_ids():
            dates = await self._store.awaiting_recheck_dates(
                cohort_id, reflected_before=at_minute(today, 0)
            )
            if is_monitoring_day(await self._cohort_settings(cohort_id), yesterday, holidays):
                dates.add(yesterday)
            if dates:
                plan[cohort_id] = sorted(dates)
        return await self._run(plan, recheck=True)

    async def resync(
        self, cohort_id: uuid.UUID, day: date, *, actor_id: uuid.UUID
    ) -> HrdSyncResult:
        """날짜별 다시 동기화 (운영진 버튼, `attendance.monitor.manage`)."""
        if day > business_date(self._clock.now()):
            raise BusinessRuleViolation(
                "오늘 이후 날짜는 동기화할 수 없습니다.", code="attendance_hrd_sync_future"
            )
        (result,) = await self._sync(cohort_id, [day], recheck=True)
        async with self._uow:
            await self._audit.record(
                actor_user_id=actor_id,
                action="attendance.hrd.resync",
                target_type="cohort",
                target_id=cohort_id,
                after={
                    "date": day.isoformat(),
                    "hrd_rows": result.hrd_rows,
                    "created": result.created,
                    "updated": result.updated,
                    "unlinked": result.unlinked,
                },
            )
        return result

    async def _run(
        self, plan: dict[uuid.UUID, list[date]], *, recheck: bool
    ) -> dict[uuid.UUID, list[HrdSyncResult] | str]:
        """기수마다 따로 처리하고, 실패한 기수는 오류 코드만 남기고 계속한다."""
        if self._source is None:
            return {}
        results: dict[uuid.UUID, list[HrdSyncResult] | str] = {}
        for cohort_id, dates in plan.items():
            try:
                results[cohort_id] = await self._sync(cohort_id, dates, recheck=recheck)
            except (ServiceUnavailableError, NotFoundError, ConflictError) as e:
                results[cohort_id] = e.code
        return results

    async def _sync(
        self, cohort_id: uuid.UUID, dates: Sequence[date], *, recheck: bool
    ) -> list[HrdSyncResult]:
        if self._source is None:
            raise _not_configured()
        course = await self._directory.hrd_course(cohort_id)
        if course is None:
            raise NotFoundError("기수에 HRD 과정 ID·회차가 없습니다.", code="hrd_course_missing")
        by_day: dict[date, list[HrdAttendance]] = defaultdict(list)
        for year, month in sorted({(d.year, d.month) for d in dates}):
            for record in await self._source.monthly_attendance(*course, year, month):
                by_day[record.day].append(record)
        linked = {
            s.link.hrd_trainee_id: s.student_id
            for s in await self._directory.roster(cohort_id)
            if s.link.hrd_trainee_id
        }
        return [
            await self._apply(cohort_id, day, by_day.get(day, []), linked, recheck=recheck)
            for day in dates
        ]

    async def _apply(
        self,
        cohort_id: uuid.UUID,
        day: date,
        records: list[HrdAttendance],
        linked: dict[str, uuid.UUID],
        *,
        recheck: bool,
    ) -> HrdSyncResult:
        values: dict[uuid.UUID, HrdDayValues] = {}
        unlinked = 0
        for record in records:
            student_id = linked.get(record.trainee_id)
            if student_id is None:
                unlinked += 1
            else:
                values[student_id] = _values(record)
        now = self._clock.now()
        async with self._uow:
            existing = await self._store.hrd_values(cohort_id, day)
            created = {sid: v for sid, v in values.items() if sid not in existing}
            changed = {
                sid: v for sid, v in values.items() if sid in existing and existing[sid] != v
            }
            await self._store.save_hrd(
                cohort_id,
                day,
                created=created,
                changed=changed,
                seen=[sid for sid in values if sid not in created],
                now=now,
                recheck=recheck,
            )
            checks: list[tuple[uuid.UUID, HrdRecheckResult]] = []
            if recheck:
                for issue in await self._store.reflected_issues(cohort_id, day):
                    current = values.get(issue.student_id)
                    code = current.status_code if current else None
                    checks.append((issue.issue_id, recheck_result(issue.result, code)))
                await self._store.set_recheck(checks, now)
        return HrdSyncResult(
            day=day,
            hrd_rows=len(records),
            created=len(created),
            updated=len(changed),
            unlinked=unlinked,
            recheck_match=sum(r == HrdRecheckResult.MATCH for _, r in checks),
            recheck_mismatch=sum(r == HrdRecheckResult.MISMATCH for _, r in checks),
        )

    async def _cohort_settings(self, cohort_id: uuid.UUID) -> AttendanceSettings:
        """감시 설정이 아직 없는 기수는 기본 일정(T45)으로 본다."""
        return await self._settings.get_by_cohort(cohort_id) or AttendanceSettings(
            cohort_id=cohort_id
        )
