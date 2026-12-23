"""HRD 출결 동기화 (decisions T38·T49·T53, 계획 AT-8b·AT-10c).

- 5분 조회(`poll`): 진행 중 기수 전부의 감시일을 감시 시작 ~ 다음 날 0시 10분 동안 받는다.
- 다음 날 재조회(`recheck_daily`, 매일 06:00): 전날이 감시일이면 다시 받아 덮어쓴다.
- 날짜별 다시 동기화(`resync`): 운영진 버튼. 그날을 재조회와 같이 처리한다.
- 출결 정정 반영 비교는 출결 재설계에서 없앴다(T82 ①, R-1).
- 하루 마감(AT-11, T55): 받은 날이 이미 지난 날이면(0시 ~ 0시 10분의 전날 조회, 06:00 재조회,
  지난 날 다시 동기화) 받은 뒤 이어서 그날 감시 대상 수강생의 미퇴실 히스토리를 만든다.
  이미 있는 것은 그대로 두고 새로 생긴 것만 더한다.
- 미퇴실 공유·DM(R-4, T89 ③⑥): 0시 ~ 0시 10분 전날 조회(5분 조회)의 하루 마감 뒤에만 그날
  미퇴실을 발송 큐에 넣는다. 보낼 때는 다음 감시일 09:00, 30분 안에만. 06:00 재조회·다시
  동기화로 생긴 미퇴실은 넣지 않는다.
- 휴식 계산(T84 ②): 오늘 HRD 입실 QR이 새로 오거나 바뀐 수강생은 다음 확인 시각을 지금으로
  당겨 1분 작업이 휴식 계산을 다시 하게 한다.

월별 출결 한 번에 기수 한 달치가 온다. 수강생과 연결되지 않은 HRD 행은 저장하지 않고 건수만
돌려준다. 일자 행은 HRD 값이 처음 올 때 만들고, HRD 칸은 바뀐 것만 고친다.
"""

import dataclasses
import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Protocol

from app.contexts.attendance.application.roster import RosterStudent, build_entries
from app.contexts.attendance.domain.delivery import SEND_WINDOW
from app.contexts.attendance.domain.hrd_sync import HrdDayValues, poll_dates
from app.contexts.attendance.domain.judgement import DayFacts, closing_histories
from app.contexts.attendance.domain.repositories import (
    AttendanceRecordStore,
    AttendanceSettingsRepository,
    DayHistoryStore,
    SummaryQueue,
)
from app.contexts.attendance.domain.schedule import (
    DaySchedule,
    is_monitoring_day,
    next_monitoring_day,
)
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.attendance.domain.state import HistoryDraft
from app.contexts.attendance.domain.summaries import no_checkout_send_at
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


class HrdWake(Protocol):
    """수강생의 다음 확인 시각을 정한다 (Redis, `ZepCoordinator`와 같음)."""

    async def set_due(
        self, cohort_id: uuid.UUID, student_id: uuid.UUID, due: datetime | None
    ) -> None: ...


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
    closed: int = 0  # 하루 마감으로 새로 만든 히스토리 (지난 날만)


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
        histories: DayHistoryStore,
        source: HrdAttendanceSource | None,
        audit: AuditRecorder,
        clock: Clock,
        uow: UnitOfWork,
        wake: HrdWake | None = None,
        summaries: SummaryQueue | None = None,
    ) -> None:
        """`summaries`가 있으면 5분 조회의 하루 마감 뒤 미퇴실 공유·DM을 큐에 넣는다."""
        self._wake = wake
        self._summaries = summaries
        self._directory = directory
        self._settings = settings
        self._store = store
        self._histories = histories
        self._source = source
        self._audit = audit
        self._clock = clock
        self._uow = uow

    @property
    def configured(self) -> bool:
        return self._source is not None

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
        plan: dict[uuid.UUID, set[date]] = defaultdict(set)
        for cohort_id in await self._directory.ongoing_cohort_ids():
            if is_monitoring_day(await self._cohort_settings(cohort_id), yesterday, holidays):
                plan[cohort_id].add(yesterday)
        return await self._run({c: sorted(d) for c, d in plan.items()}, recheck=True)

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

    async def sync_today(self, cohort_id: uuid.UUID) -> HrdSyncResult:
        """오늘을 바로 받는다 (QR 점검 직전, T81 ①). 실패는 그대로 던진다."""
        (result,) = await self._sync(cohort_id, [business_date(self._clock.now())], recheck=False)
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
        students = await self._directory.roster(cohort_id)
        linked = {s.hrd_trainee_id: s.student_id for s in students if s.hrd_trainee_id}
        today = business_date(self._clock.now())
        results = []
        for day in dates:
            result = await self._apply(
                cohort_id,
                day,
                by_day.get(day, []),
                linked,
                recheck=recheck,
            )
            if day < today:
                closed = await self._close_day(cohort_id, day, students)
                result = dataclasses.replace(result, closed=closed)
                if not recheck:
                    await self._enqueue_no_checkout(cohort_id, day)
            results.append(result)
        return results

    async def _close_day(
        self, cohort_id: uuid.UUID, day: date, students: list[RosterStudent]
    ) -> int:
        """하루 마감 히스토리 (그날 감시 대상 수강생만, T55)."""
        schedule = DaySchedule.of(await self._cohort_settings(cohort_id), day)
        drafts: dict[uuid.UUID, list[HistoryDraft]] = {}
        async with self._uow:
            hrd = await self._store.hrd_values(cohort_id, day)
            types = await self._histories.history_types(cohort_id, day)
            for entry in build_entries(students, day):
                if not entry.monitored:
                    continue
                student = entry.student
                recorded = types.get(student.student_id, set())
                facts = DayFacts(
                    linked=bool(student.hrd_trainee_id), hrd=hrd.get(student.student_id)
                )
                found = closing_histories(facts, schedule, recorded)
                if found:
                    drafts[student.student_id] = found
            if not drafts:
                return 0
            return await self._histories.add_histories(cohort_id, day, drafts)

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
        if self._wake is not None and day == business_date(now):
            for sid, v in {**created, **changed}.items():
                before = existing.get(sid)
                if v.entry_minute is not None and (
                    before is None or before.entry_minute != v.entry_minute
                ):
                    await self._wake.set_due(cohort_id, sid, now)
        return HrdSyncResult(
            day=day,
            hrd_rows=len(records),
            created=len(created),
            updated=len(changed),
            unlinked=unlinked,
        )

    async def _enqueue_no_checkout(self, cohort_id: uuid.UUID, day: date) -> None:
        """그날 미퇴실을 다음 감시일 09:00 미퇴실 공유·DM으로 넣는다 (T89 ③⑥)."""
        if self._summaries is None:
            return
        settings = await self._cohort_settings(cohort_id)
        holidays = await self._directory.public_holidays(
            day + timedelta(days=1), day + timedelta(days=31)
        )
        send_day = next_monitoring_day(settings, day, holidays)
        if send_day is None:
            return
        due_at = no_checkout_send_at(send_day)
        async with self._uow:
            await self._summaries.enqueue_no_checkout(
                cohort_id,
                day,
                due_at=due_at,
                until=due_at + SEND_WINDOW,
                now=self._clock.now(),
            )

    async def _cohort_settings(self, cohort_id: uuid.UUID) -> AttendanceSettings:
        """감시 설정이 아직 없는 기수는 기본 일정(T45)으로 본다."""
        return await self._settings.get_by_cohort(cohort_id) or AttendanceSettings(
            cohort_id=cohort_id
        )
