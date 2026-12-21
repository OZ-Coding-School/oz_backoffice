"""수강생 출결 상세 API (decisions T70, 계획 AT-14d, 화면 FA-4).

GET /admin/cohorts/{cohort_id}/attendance/students/{student_id}?month=YYYY-MM
    수강생 연결 정보·그달 달력·요약·보는 사람이 할 수 있는 일 (monitor.read)
GET /admin/cohorts/{cohort_id}/attendance/students/{student_id}/days/{date}
    고른 날 기준 시각·HRD·ZEP·휴식 합계·하루 흐름 구간·휴식 기록 (monitor.read)

히스토리·출결 정정은 기존 목록 API에 `student_id`·`from`·`to`를 넘겨 읽는다.
"""

import uuid
from datetime import date, datetime
from typing import Annotated, cast

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field

from app.contexts.access.application.permissions import PermissionTarget
from app.contexts.access.presentation.dependencies import PermissionCheckerDep, require_permission
from app.contexts.attendance.application.correction import CorrectionService, Corrector
from app.contexts.attendance.application.live_status import NoClassReason
from app.contexts.attendance.application.student_detail import (
    BreakEntry,
    MonthDay,
    StudentAttendanceService,
    StudentDayView,
    StudentDetailDirectory,
    StudentMonthView,
)
from app.contexts.attendance.domain.correction import CorrectionStatus
from app.contexts.attendance.domain.enums import BreakKind, HistoryType
from app.contexts.attendance.domain.hrd_sync import HrdDayValues
from app.contexts.attendance.domain.student_detail import SegmentKind
from app.contexts.attendance.infrastructure.repositories import (
    TortoiseAttendanceSettingsRepository,
)
from app.contexts.attendance.infrastructure.student_detail import TortoiseStudentAttendanceStore
from app.contexts.attendance.presentation.correction_router import get_correction_service
from app.contexts.attendance.presentation.live_router import LiveScheduleResponse
from app.contexts.attendance.presentation.roster_router import AttendanceRosterEntryResponse
from app.contexts.identity.domain.entities import User
from app.core.clock import Clock
from app.core.dependencies import get_clock
from app.shared.errors import BusinessRuleViolation

router = APIRouter(prefix="/admin", tags=["admin-attendance"])

MonitorReader = Annotated[
    User, Depends(require_permission("attendance.monitor.read", cohort_param="cohort_id"))
]


def get_student_attendance_service(
    request: Request, clock: Annotated[Clock, Depends(get_clock)]
) -> StudentAttendanceService:
    return StudentAttendanceService(
        directory=cast("StudentDetailDirectory", request.app.state.attendance_cohorts),
        settings=TortoiseAttendanceSettingsRepository(),
        store=TortoiseStudentAttendanceStore(),
        clock=clock,
    )


ServiceDep = Annotated[StudentAttendanceService, Depends(get_student_attendance_service)]
CorrectionDep = Annotated[CorrectionService, Depends(get_correction_service)]


def _minute(minute: int | None) -> str | None:
    return None if minute is None else f"{minute // 60:02d}:{minute % 60:02d}"


def _parse_month(value: str | None) -> date | None:
    if value is None:
        return None
    try:
        return datetime.strptime(value, "%Y-%m").date()
    except ValueError as exc:
        raise BusinessRuleViolation(
            "월은 YYYY-MM 형식입니다.", code="invalid_attendance_month"
        ) from exc


class StudentHrdValuesResponse(BaseModel):
    status_code: str | None = Field(description="HRD 출결 코드 (휴가 등은 null)")
    status_name: str | None = Field(description="HRD 출결 이름 (출석·지각·외출·조퇴·결석…)")
    entry_time: str | None = Field(description="HRD-Net 입실 HH:MM")
    exit_time: str | None = Field(description="HRD-Net 퇴실 HH:MM")

    @classmethod
    def of(cls, v: HrdDayValues | None) -> "StudentHrdValuesResponse | None":
        if v is None:
            return None
        return cls(
            status_code=v.status_code,
            status_name=v.status_name,
            entry_time=_minute(v.entry_minute),
            exit_time=_minute(v.exit_minute),
        )


class StudentAttendanceHeaderResponse(AttendanceRosterEntryResponse):
    month_break_warnings: int = Field(description="이번 달(오늘 기준) 휴식 경고 수 (취소 제외)")


class MonthDayResponse(BaseModel):
    date: date
    class_day: bool = Field(description="감시일(수업일)인지")
    no_class_reason: NoClassReason | None = Field(
        description="not_class_day 수업 요일 아님 · public_holiday 공휴일 · closed_day 휴강일"
    )
    holiday_name: str | None = Field(description="법정공휴일 이름")
    hrd: StudentHrdValuesResponse | None
    pending_checks: int = Field(description="확인 필요 히스토리 수")
    correction: CorrectionStatus | None = Field(
        description="출결 정정 표시: PENDING 반영 대기 · REFLECTED 반영됨 · NOT_REFLECTED 미반영"
    )

    @classmethod
    def of(cls, d: MonthDay) -> "MonthDayResponse":
        return cls(
            date=d.day,
            class_day=d.no_class_reason is None,
            no_class_reason=d.no_class_reason,
            holiday_name=d.holiday_name,
            hrd=StudentHrdValuesResponse.of(d.hrd),
            pending_checks=d.pending_checks,
            correction=d.correction,
        )


class HrdCountResponse(BaseModel):
    code: str | None
    name: str
    count: int


class MonthSummaryResponse(BaseModel):
    class_days: int = Field(description="그달 수업일")
    class_days_elapsed: int = Field(description="오늘까지 수업일")
    hrd: list[HrdCountResponse] = Field(description="오늘까지 HRD 출결 이름별 일수")
    pending_total: int = Field(description="확인 필요 (날짜 무관)")
    pending_today: int = Field(description="확인 필요 (오늘)")
    break_warnings: int = Field(description="그달 휴식 경고 (취소 제외)")
    break_average_minutes: int | None = Field(description="입실 완료한 수업일 하루 휴식 평균")
    break_max_minutes: int | None = Field(description="입실 완료한 수업일 하루 휴식 최대")
    break_limit_minutes: int = Field(description="하루 휴식 제한 (정상 입실 기준)")
    corrections_pending: int = Field(description="그달 출결 정정 반영 대기")
    corrections_reflected: int = Field(description="그달 출결 정정 반영됨")


class StudentAttendanceViewerResponse(BaseModel):
    can_check: bool = Field(description="조치 없음·휴식으로 처리·경고 취소를 할 수 있음")
    can_correct: bool = Field(
        description="출결 정정 완료·정정 기록 만들기·고치기를 할 수 있음 (과정 운영매니저)"
    )


class StudentAttendanceMonthResponse(BaseModel):
    student: StudentAttendanceHeaderResponse
    month: str = Field(description="YYYY-MM")
    today: date
    days: list[MonthDayResponse] = Field(description="그달 1일부터 말일까지")
    summary: MonthSummaryResponse
    viewer: StudentAttendanceViewerResponse

    @classmethod
    def of(
        cls, view: StudentMonthView, viewer: StudentAttendanceViewerResponse
    ) -> "StudentAttendanceMonthResponse":
        s = view.summary
        entry = AttendanceRosterEntryResponse.of(view.header.entry)
        return cls(
            student=StudentAttendanceHeaderResponse(
                **entry.model_dump(), month_break_warnings=view.header.month_warnings
            ),
            month=view.month.strftime("%Y-%m"),
            today=view.today,
            days=[MonthDayResponse.of(d) for d in view.days],
            summary=MonthSummaryResponse(
                class_days=s.class_days,
                class_days_elapsed=s.class_days_elapsed,
                hrd=[HrdCountResponse(code=c.code, name=c.name, count=c.count) for c in s.hrd],
                pending_total=s.pending_total,
                pending_today=s.pending_today,
                break_warnings=s.warnings,
                break_average_minutes=s.breaks.average,
                break_max_minutes=s.breaks.maximum,
                break_limit_minutes=s.break_limit_minutes,
                corrections_pending=s.corrections_pending,
                corrections_reflected=s.corrections_reflected,
            ),
            viewer=viewer,
        )


class DaySegmentResponse(BaseModel):
    kind: SegmentKind = Field(
        description="ZEP_ONLINE ZEP 접속 · CAMERA_ON 카메라 ON · CAMERA_OFF 휴식(카메라 OFF) · "
        "ZEP_EXIT 수업 중 ZEP 퇴실"
    )
    start: datetime
    end: datetime | None = Field(description="모르면 null (진행 중·기록 없음)")


class BreakHistoryRefResponse(BaseModel):
    id: uuid.UUID
    type: HistoryType
    occurred_at: datetime


class DayBreakResponse(BaseModel):
    id: uuid.UUID
    kind: BreakKind
    started_at: datetime
    ended_at: datetime | None = Field(description="진행 중이면 null")
    minutes: int = Field(description="수업 시간 안(점심 제외) 분, 올림")
    counted: bool = Field(description="하루 휴식에 넣음 (카메라 OFF·휴식으로 본 ZEP 퇴실)")
    over_minutes: int = Field(description="1회 제한을 넘은 분")
    warning_seq: int | None = Field(description="그달 경고 순번")
    warning_canceled: bool
    histories: list[BreakHistoryRefResponse] = Field(description="이 구간을 근거로 한 히스토리")

    @classmethod
    def of(cls, b: BreakEntry) -> "DayBreakResponse":
        r = b.row
        return cls(
            id=r.id,
            kind=r.kind,
            started_at=r.started_at,
            ended_at=r.ended_at,
            minutes=r.minutes,
            counted=b.counted,
            over_minutes=b.over_minutes,
            warning_seq=r.over_limit_seq,
            warning_canceled=r.warning_canceled,
            histories=[
                BreakHistoryRefResponse(id=h.id, type=h.type, occurred_at=h.occurred_at)
                for h in b.histories
            ],
        )


class StudentAttendanceDayResponse(BaseModel):
    date: date
    class_day: bool
    no_class_reason: NoClassReason | None
    holiday_name: str | None
    schedule: LiveScheduleResponse
    hrd: StudentHrdValuesResponse | None
    hrd_fetched_at: datetime | None = Field(description="그날 HRD-Net 마지막 조회")
    zep_entered_at: datetime | None = Field(description="최초 입실 (ZEP)")
    ready_at: datetime | None = Field(description="수강 준비 완료 (ZEP 입실 + 카메라 ON 처음)")
    break_minutes: int = Field(description="하루 휴식 분")
    break_limit_minutes: int = Field(description="하루 휴식 제한 (입실 완료 시각 기준)")
    break_count: int = Field(description="휴식 횟수")
    segments: list[DaySegmentResponse] = Field(description="하루 흐름 막대 구간")
    breaks: list[DayBreakResponse] = Field(description="휴식 기록 (카메라 OFF·ZEP 퇴실 구간)")

    @classmethod
    def of(cls, v: StudentDayView) -> "StudentAttendanceDayResponse":
        return cls(
            date=v.day,
            class_day=v.no_class_reason is None,
            no_class_reason=v.no_class_reason,
            holiday_name=v.holiday_name,
            schedule=LiveScheduleResponse.of(v.schedule),
            hrd=StudentHrdValuesResponse.of(v.hrd),
            hrd_fetched_at=v.hrd_fetched_at,
            zep_entered_at=v.zep_entered_at,
            ready_at=v.ready_at,
            break_minutes=v.break_minutes,
            break_limit_minutes=v.break_limit_minutes,
            break_count=v.break_count,
            segments=[
                DaySegmentResponse(kind=s.kind, start=s.start, end=s.end) for s in v.segments
            ],
            breaks=[DayBreakResponse.of(b) for b in v.breaks],
        )


@router.get(
    "/cohorts/{cohort_id}/attendance/students/{student_id}",
    response_model=StudentAttendanceMonthResponse,
    summary="수강생 출결 상세 (월)",
    description="수강생 연결 정보, 그달 달력(감시일·HRD 출결·확인 필요·정정 표시), 오늘까지 요약, "
    "보는 사람이 할 수 있는 일. `month`가 없으면 이번 달.",
)
async def get_student_month(
    cohort_id: uuid.UUID,
    student_id: uuid.UUID,
    user: MonitorReader,
    service: ServiceDep,
    corrections: CorrectionDep,
    checker: PermissionCheckerDep,
    month: Annotated[str | None, Query(description="YYYY-MM")] = None,
) -> StudentAttendanceMonthResponse:
    view = await service.month(cohort_id, student_id, _parse_month(month))
    viewer = StudentAttendanceViewerResponse(
        can_check=await checker.has(
            user.id, "attendance.monitor.manage", PermissionTarget.cohort(cohort_id)
        ),
        can_correct=await corrections.can_correct(
            cohort_id, Corrector(user_id=user.id, is_super_admin=user.is_super_admin)
        ),
    )
    return StudentAttendanceMonthResponse.of(view, viewer)


@router.get(
    "/cohorts/{cohort_id}/attendance/students/{student_id}/days/{day}",
    response_model=StudentAttendanceDayResponse,
    summary="수강생 출결 상세 (하루)",
    description="고른 날의 기준 시각, HRD-Net 입실·퇴실, ZEP 입실·수강 준비 완료, 휴식 합계, "
    "하루 흐름 구간과 휴식 기록.",
)
async def get_student_day(
    cohort_id: uuid.UUID, student_id: uuid.UUID, day: date, _: MonitorReader, service: ServiceDep
) -> StudentAttendanceDayResponse:
    return StudentAttendanceDayResponse.of(await service.day(cohort_id, student_id, day))
