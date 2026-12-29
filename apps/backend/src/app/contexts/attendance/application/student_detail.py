"""수강생 출결 상세 조회 (decisions T70, 계획 AT-14d, 화면 FA-4).

- 월: 수강생 연결 정보, 날마다 감시일 여부·HRD 출결·경고 결정 대기, 오늘까지의 요약.
- 하루: 기준 시각, HRD 입실·퇴실, ZEP 입실·수강 준비 완료, 휴식 합계(1일 제한은 HRD QR 입실 기준),
  하루 흐름 구간, 휴식 기록.
- 히스토리 목록은 기존 목록 API(`student_id`·날짜 필터)를 쓴다.
- 보는 사람이 할 수 있는 일(`can_check`)은 라우터가 채운다.
"""

import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Protocol

from app.contexts.attendance.application.live_status import NoClassReason, no_class_reason
from app.contexts.attendance.application.roster import RosterEntry, RosterStudent, build_entries
from app.contexts.attendance.application.settings_service import AttendanceCohort
from app.contexts.attendance.domain.day_note import DayNote
from app.contexts.attendance.domain.enums import HistoryType
from app.contexts.attendance.domain.hrd_sync import HrdDayValues
from app.contexts.attendance.domain.live_status import daily_break_limit
from app.contexts.attendance.domain.schedule import DaySchedule, at_minute
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.attendance.domain.state import IntervalRow
from app.contexts.attendance.domain.student_detail import (
    BreakStats,
    DayRecords,
    HistoryRef,
    HrdCount,
    MonthRecords,
    Segment,
    break_segments,
    break_stats,
    camera_segments,
    day_break_count,
    day_break_minutes,
    hrd_counts,
    overflow_started_at,
    warning_count,
    warning_sequence,
    zep_sessions,
)
from app.contexts.attendance.domain.vacation import ApprovedVacation, upcoming_vacation
from app.core.clock import Clock
from app.shared.errors import NotFoundError
from app.shared.time import business_date


class StudentDetailDirectory(Protocol):
    """`app.composition.attendance_cohorts`가 구현한다."""

    async def cohort(self, cohort_id: uuid.UUID) -> AttendanceCohort | None: ...

    async def roster(self, cohort_id: uuid.UUID) -> list[RosterStudent]: ...

    async def public_holiday_names(self, start: date, end: date) -> dict[date, str]: ...

    async def user_names(self, user_ids: set[uuid.UUID]) -> dict[uuid.UUID, str]: ...


class StudentVacations(Protocol):
    async def of_student(
        self, cohort_id: uuid.UUID, student_id: uuid.UUID
    ) -> list[ApprovedVacation]: ...


class StudentDetailSettings(Protocol):
    async def get_by_cohort(self, cohort_id: uuid.UUID) -> AttendanceSettings | None: ...


class StudentAttendanceStore(Protocol):
    async def month(
        self, cohort_id: uuid.UUID, student_id: uuid.UUID, first: date, end: date
    ) -> MonthRecords: ...

    async def warnings(
        self, cohort_id: uuid.UUID, student_id: uuid.UUID, first: date, end: date
    ) -> int: ...

    async def day(self, cohort_id: uuid.UUID, student_id: uuid.UUID, day: date) -> DayRecords: ...


def month_range(first: date) -> tuple[date, date]:
    first = first.replace(day=1)
    return first, date(first.year + first.month // 12, first.month % 12 + 1, 1)


@dataclass(frozen=True, slots=True)
class StudentHeader:
    entry: RosterEntry
    month_warnings: int  # 이번 달(오늘 기준) 휴식 경고 수
    upcoming_vacation: ApprovedVacation | None = None  # 오늘이 들었거나 남은 승인된 휴가 (V18)


@dataclass(frozen=True, slots=True)
class MonthDay:
    day: date
    no_class_reason: NoClassReason | None
    holiday_name: str | None
    hrd: HrdDayValues | None
    pending_warnings: int  # 경고 결정 대기 휴식 수
    note_count: int  # 메모 수 (T90 ⑥)
    vacation: bool = False  # 승인된 휴가 날 (V18)


@dataclass(frozen=True, slots=True)
class MonthSummary:
    class_days: int
    class_days_elapsed: int  # 오늘까지
    hrd: list[HrdCount]  # 오늘까지 HRD 출결 이름별 일수
    pending_total: int  # 경고 결정 대기 (날짜 무관)
    pending_today: int
    warnings: int  # 그달 휴식 경고
    breaks: BreakStats  # 입실 완료한 수업일의 하루 휴식
    break_limit_minutes: int  # 정상 입실 기준 하루 휴식 제한
    vacation_days: int = 0  # 그달 승인된 휴가 날 수 (V18)


@dataclass(frozen=True, slots=True)
class StudentMonthView:
    header: StudentHeader
    month: date  # 그달 1일
    today: date
    days: list[MonthDay]
    summary: MonthSummary


@dataclass(frozen=True, slots=True)
class BreakEntry:
    row: IntervalRow
    over_minutes: int  # 1회 제한을 넘은 분
    histories: list[HistoryRef]  # 이 구간을 근거로 한 히스토리
    decided_by_name: str | None  # 경고 결정한 사람 (자동 제재 없음이면 None)
    overflow_started_at: datetime | None = None  # 훈련 불참이 시작된 시각 (T93)
    monthly_warning_count: int | None = None  # 경고 처리면 결정 시점 그달 경고 수 (T93)
    dm_sent_at: datetime | None = None  # 1회 휴식 초과 DM을 보낸 시각 (T93)


@dataclass(frozen=True, slots=True)
class StudentDayView:
    day: date
    no_class_reason: NoClassReason | None
    holiday_name: str | None
    schedule: DaySchedule
    hrd: HrdDayValues | None
    hrd_fetched_at: datetime | None
    zep_entered_at: datetime | None
    ready_at: datetime | None
    break_minutes: int
    break_limit_minutes: int
    break_count: int
    segments: list[Segment]
    breaks: list[BreakEntry]
    notes: list[DayNote]  # 쓴 순서
    user_names: dict[uuid.UUID, str]  # 메모 작성자 이름
    vacation: ApprovedVacation | None = None  # 그날이 든 승인된 휴가 (V18)
    vacation_decided_by_name: str | None = None


class StudentAttendanceService:
    def __init__(
        self,
        *,
        directory: StudentDetailDirectory,
        settings: StudentDetailSettings,
        store: StudentAttendanceStore,
        vacations: StudentVacations,
        clock: Clock,
    ) -> None:
        self._vacations = vacations
        self._directory = directory
        self._settings = settings
        self._store = store
        self._clock = clock

    async def _settings_of(self, cohort_id: uuid.UUID) -> AttendanceSettings:
        if await self._directory.cohort(cohort_id) is None:
            raise NotFoundError("기수를 찾을 수 없습니다.", code="cohort_not_found")
        return await self._settings.get_by_cohort(cohort_id) or AttendanceSettings(
            cohort_id=cohort_id
        )

    async def _entry(self, cohort_id: uuid.UUID, student_id: uuid.UUID, today: date) -> RosterEntry:
        for entry in build_entries(await self._directory.roster(cohort_id), today):
            if entry.student.student_id == student_id:
                return entry
        raise NotFoundError("수강생을 찾을 수 없습니다.", code="student_not_found")

    async def month(
        self, cohort_id: uuid.UUID, student_id: uuid.UUID, month: date | None
    ) -> StudentMonthView:
        settings = await self._settings_of(cohort_id)
        today = business_date(self._clock.now())
        entry = await self._entry(cohort_id, student_id, today)
        first, end = month_range(month or today)
        records = await self._store.month(cohort_id, student_id, first, end)
        this_first, this_end = month_range(today)
        if this_first == first:
            this_month_warnings = warning_count(r for rows in records.breaks.values() for r in rows)
        else:
            this_month_warnings = await self._store.warnings(
                cohort_id, student_id, this_first, this_end
            )
        holidays = await self._directory.public_holiday_names(first, end - timedelta(days=1))
        vacations = await self._vacations.of_student(cohort_id, student_id)
        vacation_days = {d for v in vacations for d in v.days}

        days: list[MonthDay] = []
        day = first
        while day < end:
            days.append(
                MonthDay(
                    day=day,
                    no_class_reason=no_class_reason(settings, day, holidays),
                    holiday_name=holidays.get(day),
                    hrd=records.hrd.get(day),
                    pending_warnings=records.pending.get(day, 0),
                    note_count=records.note_counts.get(day, 0),
                    vacation=day in vacation_days,
                )
            )
            day += timedelta(days=1)

        elapsed = [d for d in days if d.day <= today]
        class_elapsed = [d for d in elapsed if d.no_class_reason is None]
        daily_breaks = [
            day_break_minutes(records.breaks.get(d.day, []))
            for d in class_elapsed
            if d.day in records.ready_at
        ]
        summary = MonthSummary(
            class_days=sum(d.no_class_reason is None for d in days),
            class_days_elapsed=len(class_elapsed),
            hrd=hrd_counts(d.hrd for d in elapsed if d.hrd is not None),
            pending_total=records.pending_total,
            pending_today=records.pending.get(today, 0),
            warnings=warning_count(r for rows in records.breaks.values() for r in rows),
            breaks=break_stats(daily_breaks),
            break_limit_minutes=daily_break_limit(DaySchedule.of(settings, first), None),
            vacation_days=sum(d.vacation for d in days),
        )
        return StudentMonthView(
            header=StudentHeader(
                entry=entry,
                month_warnings=this_month_warnings,
                upcoming_vacation=upcoming_vacation(vacations, today),
            ),
            month=first,
            today=today,
            days=days,
            summary=summary,
        )

    async def day(self, cohort_id: uuid.UUID, student_id: uuid.UUID, day: date) -> StudentDayView:
        settings = await self._settings_of(cohort_id)
        await self._entry(cohort_id, student_id, business_date(self._clock.now()))
        holidays = await self._directory.public_holiday_names(day, day)
        schedule = DaySchedule.of(settings, day)
        records = await self._store.day(cohort_id, student_id, day)
        first_entry = next(
            (h.occurred_at for h in records.histories if h.type is HistoryType.ZEP_ENTERED), None
        )
        entry_minute = records.hrd.entry_minute if records.hrd is not None else None
        qr_entry = at_minute(day, entry_minute) if entry_minute is not None else None
        ready_at = next(
            (h.occurred_at for h in records.histories if h.type is HistoryType.READY), None
        )
        vacation = next(
            (v for v in await self._vacations.of_student(cohort_id, student_id) if day in v.days),
            None,
        )
        people = {n.author_id for n in records.notes if n.author_id} | {
            r.decided_by_id for r in records.breaks if r.decided_by_id
        }
        if vacation is not None and vacation.decided_by is not None:
            people.add(vacation.decided_by)
        names = await self._directory.user_names(people) if people else {}
        # 정규 일정이 끝나기 전이면 접속이 이어지는 중이다
        sessions_end = schedule.end if self._clock.now() >= schedule.end else None
        sessions = zep_sessions(first_entry, records.breaks, sessions_end)
        limit = settings.break_limit_minutes
        by_break: dict[uuid.UUID, list[HistoryRef]] = {}
        for h in records.histories:
            if h.break_id is not None:
                by_break.setdefault(h.break_id, []).append(h)
        overflow_at = overflow_started_at(records.histories)
        sequence = warning_sequence(records.month_warned)
        return StudentDayView(
            day=day,
            no_class_reason=no_class_reason(settings, day, holidays),
            holiday_name=holidays.get(day),
            schedule=schedule,
            hrd=records.hrd,
            hrd_fetched_at=records.hrd_fetched_at,
            zep_entered_at=first_entry,
            ready_at=ready_at,
            break_minutes=day_break_minutes(records.breaks),
            break_limit_minutes=daily_break_limit(schedule, qr_entry),
            break_count=day_break_count(records.breaks),
            segments=[
                *sessions,
                *camera_segments(ready_at, records.breaks, sessions),
                *break_segments(records.breaks),
            ],
            breaks=[
                BreakEntry(
                    row=r,
                    over_minutes=max(0, r.minutes - limit),
                    histories=by_break.get(r.id, []),
                    decided_by_name=names.get(r.decided_by_id) if r.decided_by_id else None,
                    overflow_started_at=overflow_at.get(r.id) if r.overflow_minutes > 0 else None,
                    monthly_warning_count=sequence.get(r.id),
                    dm_sent_at=records.over_limit_dm_sent_at.get(r.id),
                )
                for r in records.breaks
            ],
            notes=records.notes,
            user_names=names,
            vacation=vacation,
            vacation_decided_by_name=(
                names.get(vacation.decided_by) if vacation and vacation.decided_by else None
            ),
        )
