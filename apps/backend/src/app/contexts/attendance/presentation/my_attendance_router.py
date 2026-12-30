"""수강생 내 출결현황 API (decisions V23, 화면 FV-1b). 그 기수를 수강 중인 수강생 본인만.

GET /me/attendance?cohort_id=&period=      단위기간 달력·출결 요약(이번 | 전체)·휴가 현황
GET /me/attendance/days/{date}?cohort_id=  고른 날 HRD 출결·쉰 시간·출결 히스토리·그날 휴가 신청
"""

import uuid
from datetime import date, datetime
from typing import Annotated, cast

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field

from app.contexts.access.presentation.dependencies import ApprovedUser
from app.contexts.attendance.application.live_status import NoClassReason
from app.contexts.attendance.application.my_attendance import (
    MyAttendanceDirectory,
    MyAttendanceService,
    MyHistory,
)
from app.contexts.attendance.domain.enums import (
    BreakEndReason,
    BreakKind,
    BreakReturn,
    HistoryType,
)
from app.contexts.attendance.domain.my_attendance import AttendanceStats
from app.contexts.attendance.infrastructure.repositories import (
    TortoiseAttendanceSettingsRepository,
)
from app.contexts.attendance.infrastructure.student_detail import TortoiseStudentAttendanceStore
from app.contexts.attendance.infrastructure.vacations import TortoiseVacationRequestRepository
from app.contexts.attendance.presentation.student_detail_router import StudentHrdValuesResponse
from app.contexts.attendance.presentation.vacation_router import (
    UnitPeriodResponse,
    VacationRequestResponse,
    vacation_response,
)
from app.core.clock import Clock
from app.core.dependencies import get_clock

router = APIRouter(prefix="/me/attendance", tags=["my-attendance"])


def get_my_attendance_service(
    request: Request, clock: Annotated[Clock, Depends(get_clock)]
) -> MyAttendanceService:
    return MyAttendanceService(
        directory=cast("MyAttendanceDirectory", request.app.state.attendance_cohorts),
        settings=TortoiseAttendanceSettingsRepository(),
        store=TortoiseStudentAttendanceStore(),
        requests=TortoiseVacationRequestRepository(),
        clock=clock,
    )


ServiceDep = Annotated[MyAttendanceService, Depends(get_my_attendance_service)]


class AttendanceStatsResponse(BaseModel):
    training_days: int = Field(description="수업일수 (기간의 훈련일)")
    attended_days: int = Field(
        description="출석일수: 오늘 전까지 HRD가 출석으로 인정한 날 (출석·지각·외출·조퇴·휴가)"
    )
    late: int
    early_leave: int
    outing: int
    absent: int = Field(description="결석 = HRD 결석 + 지각·조퇴·외출 3회마다 1회 (단위기간별)")
    accumulated_absent: int = Field(description="결석 가운데 지각·조퇴·외출 누적으로 생긴 결석")
    attendance_rate_permille: int | None = Field(
        description="출석률 ‰ = (출석일수 − 누적 결석) ÷ 수업일수, 버림 (수업일이 없으면 null)"
    )

    @classmethod
    def of(cls, s: AttendanceStats) -> "AttendanceStatsResponse":
        return cls(
            training_days=s.training_days,
            attended_days=s.recognized_days,
            late=s.late,
            early_leave=s.early_leave,
            outing=s.outing,
            absent=s.absent,
            accumulated_absent=s.accumulated_absent,
            attendance_rate_permille=s.rate_permille,
        )


class MyPeriodDayResponse(BaseModel):
    date: date
    no_class_reason: NoClassReason | None = Field(description="수업이 없는 날이면 이유")
    holiday_name: str | None = Field(description="공휴일 이름")
    hrd: StudentHrdValuesResponse | None
    vacation: bool = Field(description="사용 중인 휴가 날 (승인 대기·승인) — 달력 '휴가' 배지")
    has_request: bool = Field(description="그날이 든 휴가 신청이 있다 (반려·취소 포함)")


class MyVacationStatusResponse(BaseModel):
    pending_count: int = Field(description="승인 대기")
    period_used_count: int = Field(description="이 단위기간에 사용 (승인 + 반납 대기)")
    remaining_count: int = Field(description="남은 휴가")
    next_earn_date: date | None = Field(description="다음 휴가가 생기는 날")


class MyAttendancePeriodResponse(BaseModel):
    cohort_id: uuid.UUID
    today: date
    period: UnitPeriodResponse
    periods: list[UnitPeriodResponse] = Field(description="기수의 모든 단위기간")
    days: list[MyPeriodDayResponse] = Field(description="단위기간 시작일 ~ 종료일")
    period_stats: AttendanceStatsResponse = Field(description="이번 단위기간")
    total_stats: AttendanceStatsResponse = Field(description="과정 전체")
    vacation: MyVacationStatusResponse


class MyHistoryResponse(BaseModel):
    id: uuid.UUID
    type: HistoryType
    occurred_at: datetime
    break_kind: BreakKind | None = Field(description="휴식 시작·종료·1회 초과: 휴식 원인")
    returned_by: BreakReturn | None = Field(description="휴식 종료: 복귀 근거")
    end_reason: BreakEndReason | None = Field(description="휴식 종료: 끝난 이유")
    break_minutes: int | None = Field(description="휴식 종료·1회 초과: 그 휴식의 분")
    monthly_warning_count: int | None = Field(
        description="1회 휴식 초과(경고 처리된 것만 보임): 그달 몇 번째 경고"
    )

    @classmethod
    def of(cls, h: MyHistory) -> "MyHistoryResponse":
        return cls(
            id=h.id,
            type=h.type,
            occurred_at=h.occurred_at,
            break_kind=h.break_kind,
            returned_by=h.returned_by,
            end_reason=h.end_reason,
            break_minutes=h.break_minutes,
            monthly_warning_count=h.monthly_warning_count,
        )


class MyAttendanceDayResponse(BaseModel):
    date: date
    no_class_reason: NoClassReason | None
    holiday_name: str | None
    entry_deadline: datetime = Field(description="정상 입실 마감")
    hrd: StudentHrdValuesResponse | None
    break_minutes: int = Field(description="그날 쉰 시간 (분)")
    break_limit_minutes: int = Field(description="1회 휴식 제한")
    daily_break_limit_minutes: int = Field(description="1일 휴식 제한 (HRD QR 입실 기준)")
    approved_vacation: bool = Field(description="승인된 휴가 날")
    histories: list[MyHistoryResponse] = Field(description="출결 히스토리 (시각순)")
    vacation_requests: list[VacationRequestResponse] = Field(
        description="그날이 든 휴가 신청 (상태 무관)"
    )


@router.get("", response_model=MyAttendancePeriodResponse)
async def my_attendance(
    user: ApprovedUser,
    service: ServiceDep,
    cohort_id: Annotated[uuid.UUID, Query()],
    period: Annotated[int | None, Query(ge=1, description="단위기간 번호 (없으면 오늘)")] = None,
) -> MyAttendancePeriodResponse:
    v = await service.period(user.id, cohort_id, period)
    return MyAttendancePeriodResponse(
        cohort_id=v.cohort_id,
        today=v.today,
        period=UnitPeriodResponse(number=v.period.number, start=v.period.start, end=v.period.end),
        periods=[UnitPeriodResponse(number=p.number, start=p.start, end=p.end) for p in v.periods],
        days=[
            MyPeriodDayResponse(
                date=d.day,
                no_class_reason=d.no_class_reason,
                holiday_name=d.holiday_name,
                hrd=StudentHrdValuesResponse.of(d.hrd),
                vacation=d.vacation,
                has_request=d.has_request,
            )
            for d in v.days
        ],
        period_stats=AttendanceStatsResponse.of(v.period_stats),
        total_stats=AttendanceStatsResponse.of(v.total_stats),
        vacation=MyVacationStatusResponse(
            pending_count=v.vacation.pending_count,
            period_used_count=v.vacation.period_used_count,
            remaining_count=v.vacation.remaining_count,
            next_earn_date=v.vacation.next_earn_date,
        ),
    )


@router.get("/days/{day}", response_model=MyAttendanceDayResponse)
async def my_attendance_day(
    user: ApprovedUser,
    service: ServiceDep,
    day: date,
    cohort_id: Annotated[uuid.UUID, Query()],
) -> MyAttendanceDayResponse:
    v = await service.day(user.id, cohort_id, day)
    return MyAttendanceDayResponse(
        date=v.day,
        no_class_reason=v.no_class_reason,
        holiday_name=v.holiday_name,
        entry_deadline=v.entry_deadline,
        hrd=StudentHrdValuesResponse.of(v.hrd),
        break_minutes=v.break_minutes,
        break_limit_minutes=v.break_limit_minutes,
        daily_break_limit_minutes=v.daily_break_limit_minutes,
        approved_vacation=v.approved_vacation,
        histories=[MyHistoryResponse.of(h) for h in v.histories],
        vacation_requests=[vacation_response(r) for r in v.requests],
    )
