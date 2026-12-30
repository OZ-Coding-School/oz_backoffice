"""수강생 내 출결현황 (decisions V23, 화면 FV-1b). 그 기수를 수강 중인 수강생 본인만.

- 단위기간: 달력·날마다 HRD 출결과 휴가 표시, 이번 단위기간 | 전체 출결 요약, 휴가 현황.
- 하루: HRD 입실·퇴실·출결, 그날 쉰 시간, 수강생에게 보여 줄 출결 히스토리, 그날 휴가 신청.
  히스토리의 '1회 휴식 초과'는 운영진이 경고로 처리했을 때만 보여 준다(결정 대기·제재 없음은 숨김).
"""

import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Protocol

from app.contexts.attendance.application.live_status import NoClassReason, no_class_reason
from app.contexts.attendance.application.vacation_types import VacationCohort, VacationStudent
from app.contexts.attendance.domain.enums import (
    BreakEndReason,
    BreakKind,
    BreakReturn,
    HistoryType,
    WarningDecision,
)
from app.contexts.attendance.domain.hrd_sync import HrdDayValues
from app.contexts.attendance.domain.live_status import daily_break_limit
from app.contexts.attendance.domain.my_attendance import (
    AttendanceStats,
    current_period,
    period_stats,
    total_stats,
)
from app.contexts.attendance.domain.schedule import DaySchedule, at_minute
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.attendance.domain.student_detail import (
    DayRecords,
    day_break_minutes,
    warning_sequence,
)
from app.contexts.attendance.domain.vacation import (
    UnitPeriod,
    VacationRequest,
    VacationStatus,
    VacationWindow,
    training_days,
    unit_periods,
    vacation_balance,
)
from app.core.clock import Clock
from app.shared.errors import NotFoundError, PermissionDeniedError
from app.shared.time import business_date


class MyAttendanceDirectory(Protocol):
    """`app.composition.attendance_cohorts`가 구현한다."""

    async def vacation_student(
        self, user_id: uuid.UUID, cohort_id: uuid.UUID
    ) -> VacationStudent | None: ...

    async def vacation_cohort(self, cohort_id: uuid.UUID) -> VacationCohort | None: ...

    async def public_holiday_names(self, start: date, end: date) -> dict[date, str]: ...


class MyAttendanceSettings(Protocol):
    async def get_by_cohort(self, cohort_id: uuid.UUID) -> AttendanceSettings | None: ...


class MyAttendanceStore(Protocol):
    async def hrd_days(
        self, cohort_id: uuid.UUID, student_id: uuid.UUID, first: date, end: date
    ) -> dict[date, HrdDayValues]: ...

    async def day(self, cohort_id: uuid.UUID, student_id: uuid.UUID, day: date) -> DayRecords: ...


class MyVacationRequests(Protocol):
    async def of_student(self, student_id: uuid.UUID) -> list[VacationRequest]: ...


@dataclass(frozen=True, slots=True)
class PeriodDay:
    day: date
    no_class_reason: NoClassReason | None
    holiday_name: str | None
    hrd: HrdDayValues | None
    vacation: bool  # 사용 중인 휴가 날 (승인 대기·승인)
    has_request: bool  # 그날이 든 휴가 신청이 있다 (상태 무관)


@dataclass(frozen=True, slots=True)
class PeriodVacation:
    pending_count: int  # 승인 대기 (사용 중인 날)
    period_used_count: int  # 이 단위기간에 사용 = 승인된 사용 중인 날 + 반납 대기
    remaining_count: int  # 남은 휴가
    next_earn_date: date | None


@dataclass(frozen=True, slots=True)
class MyPeriodView:
    cohort_id: uuid.UUID
    today: date
    period: UnitPeriod
    periods: list[UnitPeriod]
    days: list[PeriodDay]
    period_stats: AttendanceStats
    total_stats: AttendanceStats
    vacation: PeriodVacation


@dataclass(frozen=True, slots=True)
class MyHistory:
    id: uuid.UUID
    type: HistoryType
    occurred_at: datetime
    break_kind: BreakKind | None = None  # 휴식 시작·종료: 휴식 원인
    returned_by: BreakReturn | None = None  # 휴식 종료: 복귀 근거
    end_reason: BreakEndReason | None = None  # 휴식 종료: 끝난 이유
    break_minutes: int | None = None  # 휴식 종료·1회 초과: 그 휴식의 분
    over_minutes: int | None = None  # 1회 초과: 제한을 넘은 분
    monthly_warning_count: int | None = None  # 1회 초과(경고): 결정 시점 그달 경고 수


@dataclass(frozen=True, slots=True)
class MyDayView:
    day: date
    no_class_reason: NoClassReason | None
    holiday_name: str | None
    entry_deadline: datetime  # 정상 입실 마감 (지각 기준)
    hrd: HrdDayValues | None
    break_minutes: int
    break_limit_minutes: int  # 1회 휴식 제한
    daily_break_limit_minutes: int  # 1일 휴식 제한 (HRD QR 입실 기준)
    approved_vacation: bool  # 승인된 휴가 날 (출결 감시 제외)
    histories: list[MyHistory]
    requests: list[VacationRequest]  # 그날이 든 휴가 신청 (상태 무관, 시작일 순)


def _visible(records: DayRecords) -> list[MyHistory]:
    rows = {r.id: r for r in records.breaks}
    sequence = warning_sequence(records.month_warned)
    out: list[MyHistory] = []
    for h in records.histories:
        row = rows.get(h.break_id) if h.break_id else None
        if h.type is HistoryType.BREAK_OVER_LIMIT:
            # 운영진이 경고로 처리했을 때만 (V23)
            if row is None or row.warning_decision is not WarningDecision.WARNED:
                continue
            out.append(
                MyHistory(
                    id=h.id,
                    type=h.type,
                    occurred_at=h.occurred_at,
                    break_kind=row.kind,
                    break_minutes=row.minutes,
                    monthly_warning_count=sequence.get(row.id),
                )
            )
            continue
        if row is not None and h.type in (HistoryType.BREAK_START, HistoryType.BREAK_END):
            ended = h.type is HistoryType.BREAK_END
            out.append(
                MyHistory(
                    id=h.id,
                    type=h.type,
                    occurred_at=h.occurred_at,
                    break_kind=row.kind,
                    returned_by=row.returned_by if ended else None,
                    end_reason=row.end_reason if ended else None,
                    break_minutes=row.minutes if ended else None,
                )
            )
            continue
        out.append(MyHistory(id=h.id, type=h.type, occurred_at=h.occurred_at))
    return out


class MyAttendanceService:
    def __init__(
        self,
        *,
        directory: MyAttendanceDirectory,
        settings: MyAttendanceSettings,
        store: MyAttendanceStore,
        requests: MyVacationRequests,
        clock: Clock,
    ) -> None:
        self._directory = directory
        self._settings = settings
        self._store = store
        self._requests = requests
        self._clock = clock

    async def _enrolled(
        self, user_id: uuid.UUID, cohort_id: uuid.UUID
    ) -> tuple[VacationStudent, VacationCohort]:
        cohort = await self._directory.vacation_cohort(cohort_id)
        if cohort is None:
            raise NotFoundError("기수를 찾을 수 없습니다.", code="cohort_not_found")
        student = await self._directory.vacation_student(user_id, cohort_id)
        if student is None or not student.enrolled:
            raise PermissionDeniedError(
                "그 기수를 수강 중인 수강생만 출결현황을 볼 수 있습니다.",
                code="attendance_not_enrolled",
            )
        return student, cohort

    async def _settings_of(self, cohort_id: uuid.UUID) -> AttendanceSettings:
        return await self._settings.get_by_cohort(cohort_id) or AttendanceSettings(
            cohort_id=cohort_id
        )

    async def period(
        self, user_id: uuid.UUID, cohort_id: uuid.UUID, number: int | None
    ) -> MyPeriodView:
        student, cohort = await self._enrolled(user_id, cohort_id)
        settings = await self._settings_of(cohort_id)
        today = business_date(self._clock.now())
        periods = unit_periods(cohort.opening, cohort.closing)
        if number is None:
            period = current_period(periods, today)
        else:
            period = next((p for p in periods if p.number == number), None)
        if period is None:
            raise NotFoundError("단위기간을 찾을 수 없습니다.", code="unit_period_not_found")

        names = await self._directory.public_holiday_names(cohort.opening, cohort.closing)
        holidays = set(names)
        hrd = await self._store.hrd_days(
            cohort_id, student.student_id, cohort.opening, cohort.closing + timedelta(days=1)
        )
        all_stats = {
            p.number: period_stats(
                p,
                hrd,
                today=today,
                training_days=len(training_days(p.start, p.end, settings, holidays)),
            )
            for p in periods
        }
        selected = all_stats[period.number]
        total = total_stats(
            all_stats.values(), training_days=sum(s.training_days for s in all_stats.values())
        )

        requests = [
            r
            for r in await self._requests.of_student(student.student_id)
            if r.cohort_id == cohort_id
        ]
        active = {d for r in requests for d in r.active_days}
        requested = {d.day for r in requests for d in r.days}
        days: list[PeriodDay] = []
        day = period.start
        while day <= period.end:
            values = hrd.get(day)
            has_hrd = values is not None and (
                values.status_code is not None or values.status_name is not None
            )
            days.append(
                PeriodDay(
                    day=day,
                    no_class_reason=no_class_reason(settings, day, holidays),
                    holiday_name=names.get(day),
                    hrd=values if has_hrd else None,
                    vacation=day in active,
                    has_request=day in requested,
                )
            )
            day += timedelta(days=1)

        balance = vacation_balance(
            window=VacationWindow(opening=cohort.opening, closing=cohort.closing, today=today),
            settings=settings,
            public_holidays=holidays,
            existing=requests,
        )
        used = [
            d
            for r in requests
            for d in [
                *(r.active_days if r.status is VacationStatus.APPROVED else []),
                *r.refund_pending_days(),
            ]
            if period.start <= d <= period.end
        ]
        return MyPeriodView(
            cohort_id=cohort_id,
            today=today,
            period=period,
            periods=periods,
            days=days,
            period_stats=selected,
            total_stats=total,
            vacation=PeriodVacation(
                pending_count=balance.pending_count,
                period_used_count=len(used),
                remaining_count=balance.remaining_count,
                next_earn_date=balance.next_earn_date,
            ),
        )

    async def day(self, user_id: uuid.UUID, cohort_id: uuid.UUID, day: date) -> MyDayView:
        student, _ = await self._enrolled(user_id, cohort_id)
        settings = await self._settings_of(cohort_id)
        names = await self._directory.public_holiday_names(day, day)
        schedule = DaySchedule.of(settings, day)
        records = await self._store.day(cohort_id, student.student_id, day)
        hrd = records.hrd
        has_hrd = hrd is not None and (hrd.status_code is not None or hrd.status_name is not None)
        entry_minute = hrd.entry_minute if hrd is not None else None
        qr_entry = at_minute(day, entry_minute) if entry_minute is not None else None
        requests = [
            r
            for r in await self._requests.of_student(student.student_id)
            if r.cohort_id == cohort_id and any(d.day == day for d in r.days)
        ]
        return MyDayView(
            day=day,
            no_class_reason=no_class_reason(settings, day, set(names)),
            holiday_name=names.get(day),
            entry_deadline=schedule.entry_deadline,
            hrd=hrd if has_hrd or entry_minute is not None else None,
            break_minutes=day_break_minutes(records.breaks),
            break_limit_minutes=settings.break_limit_minutes,
            daily_break_limit_minutes=daily_break_limit(schedule, qr_entry),
            approved_vacation=any(
                r.status is VacationStatus.APPROVED and day in r.active_days for r in requests
            ),
            histories=_visible(records),
            requests=requests,
        )
