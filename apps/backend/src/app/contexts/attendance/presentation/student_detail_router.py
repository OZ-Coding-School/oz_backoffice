"""수강생 출결 상세 API (decisions T70, 계획 AT-14d, 화면 FA-4).

GET /admin/cohorts/{cohort_id}/attendance/students/{student_id}?month=YYYY-MM
    수강생 연결 정보·그달 달력·요약·보는 사람이 할 수 있는 일 (monitor.read)
GET /admin/cohorts/{cohort_id}/attendance/students/{student_id}/days/{date}
    고른 날 기준 시각·HRD·ZEP·휴식 합계·하루 흐름 구간·휴식 기록·메모 (monitor.read)
POST   …/days/{date}/notes              메모 쓰기 (monitor.manage, T90 ⑤⑥)
PATCH  …/days/{date}/notes/{note_id}    메모 고치기 (작성자 본인)
DELETE …/days/{date}/notes/{note_id}    메모 지우기 (작성자 본인, 행 삭제)

히스토리·출결 정정은 기존 목록 API에 `student_id`·`from`·`to`를 넘겨 읽는다.
"""

import uuid
from datetime import date, datetime
from typing import Annotated, cast

from fastapi import APIRouter, Depends, Query, Request, status
from pydantic import BaseModel, Field

from app.contexts.access.application.permissions import PermissionTarget
from app.contexts.access.presentation.dependencies import PermissionCheckerDep, require_permission
from app.contexts.attendance.application.day_notes import DayNoteDirectory, DayNoteService
from app.contexts.attendance.application.live_status import NoClassReason
from app.contexts.attendance.application.student_detail import (
    BreakEntry,
    MonthDay,
    StudentAttendanceService,
    StudentDayView,
    StudentDetailDirectory,
    StudentMonthView,
)
from app.contexts.attendance.domain.day_note import NOTE_MAX_LENGTH, DayNote
from app.contexts.attendance.domain.enums import (
    BreakEndReason,
    BreakKind,
    BreakReturn,
    HistoryType,
    WarningDecision,
)
from app.contexts.attendance.domain.hrd_sync import HrdDayValues
from app.contexts.attendance.domain.student_detail import SegmentKind
from app.contexts.attendance.domain.vacation import ApprovedVacation
from app.contexts.attendance.infrastructure.day_notes import TortoiseDayNoteStore
from app.contexts.attendance.infrastructure.repositories import (
    TortoiseAttendanceSettingsRepository,
)
from app.contexts.attendance.infrastructure.student_detail import TortoiseStudentAttendanceStore
from app.contexts.attendance.infrastructure.vacations import TortoiseApprovedVacationDays
from app.contexts.attendance.presentation.live_router import LiveScheduleResponse
from app.contexts.attendance.presentation.roster_router import AttendanceRosterEntryResponse
from app.contexts.audit.application.recorder import AuditRecorder
from app.contexts.identity.domain.entities import User
from app.core.clock import Clock
from app.core.dependencies import get_clock
from app.core.uow import UnitOfWork
from app.shared.errors import BusinessRuleViolation

router = APIRouter(prefix="/admin", tags=["admin-attendance"])

MonitorReader = Annotated[
    User, Depends(require_permission("attendance.monitor.read", cohort_param="cohort_id"))
]

MonitorManager = Annotated[
    User, Depends(require_permission("attendance.monitor.manage", cohort_param="cohort_id"))
]


def get_student_attendance_service(
    request: Request, clock: Annotated[Clock, Depends(get_clock)]
) -> StudentAttendanceService:
    return StudentAttendanceService(
        directory=cast("StudentDetailDirectory", request.app.state.attendance_cohorts),
        settings=TortoiseAttendanceSettingsRepository(),
        store=TortoiseStudentAttendanceStore(),
        vacations=TortoiseApprovedVacationDays(),
        clock=clock,
    )


ServiceDep = Annotated[StudentAttendanceService, Depends(get_student_attendance_service)]


def get_day_note_service(
    request: Request, clock: Annotated[Clock, Depends(get_clock)]
) -> DayNoteService:
    return DayNoteService(
        directory=cast("DayNoteDirectory", request.app.state.attendance_cohorts),
        store=TortoiseDayNoteStore(),
        audit=cast("AuditRecorder", request.app.state.audit_recorder),
        clock=clock,
        uow=UnitOfWork(),
    )


NoteServiceDep = Annotated[DayNoteService, Depends(get_day_note_service)]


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


class VacationPeriodResponse(BaseModel):
    request_id: uuid.UUID
    start_date: date = Field(description="사용 중인 첫날")
    end_date: date = Field(description="사용 중인 마지막 날")
    days: int = Field(description="사용 중인 날 수")


class DayVacationResponse(VacationPeriodResponse):
    reason: str | None = Field(description="휴가 사유 (비우면 null)")
    decided_at: datetime | None = Field(description="승인한 시각")
    decided_by_name: str | None = Field(description="승인한 사람")


def _period(v: ApprovedVacation) -> VacationPeriodResponse:
    return VacationPeriodResponse(
        request_id=v.request_id, start_date=v.start, end_date=v.end, days=len(v.days)
    )


class StudentAttendanceHeaderResponse(AttendanceRosterEntryResponse):
    month_break_warnings: int = Field(description="이번 달(오늘 기준) 휴식 경고 수 (취소 제외)")
    upcoming_vacation: VacationPeriodResponse | None = Field(
        description="오늘이 들었거나 남은 날이 있는 가장 이른 승인된 휴가 (자동 감시 제외, V18)"
    )


class MonthDayResponse(BaseModel):
    date: date
    class_day: bool = Field(description="감시일(수업일)인지")
    no_class_reason: NoClassReason | None = Field(
        description="not_class_day 수업 요일 아님 · public_holiday 공휴일 · closed_day 휴강일"
    )
    holiday_name: str | None = Field(description="법정공휴일 이름")
    hrd: StudentHrdValuesResponse | None
    pending_warnings: int = Field(description="경고 결정 대기 휴식 수 (1회 휴식 초과)")
    note_count: int = Field(description="그날 메모 수")
    vacation: bool = Field(description="승인된 휴가 날 (자동 감시 제외, V18)")

    @classmethod
    def of(cls, d: MonthDay) -> "MonthDayResponse":
        return cls(
            date=d.day,
            class_day=d.no_class_reason is None,
            no_class_reason=d.no_class_reason,
            holiday_name=d.holiday_name,
            hrd=StudentHrdValuesResponse.of(d.hrd),
            pending_warnings=d.pending_warnings,
            note_count=d.note_count,
            vacation=d.vacation,
        )


class HrdCountResponse(BaseModel):
    code: str | None
    name: str
    count: int


class MonthSummaryResponse(BaseModel):
    class_days: int = Field(description="그달 수업일")
    class_days_elapsed: int = Field(description="오늘까지 수업일")
    hrd: list[HrdCountResponse] = Field(description="오늘까지 HRD 출결 이름별 일수")
    pending_total: int = Field(description="경고 결정 대기 (날짜 무관)")
    pending_today: int = Field(description="경고 결정 대기 (오늘)")
    break_warnings: int = Field(description="그달 휴식 경고 (경고 처리한 1회 초과)")
    break_average_minutes: int | None = Field(description="입실 완료한 수업일 하루 휴식 평균")
    break_max_minutes: int | None = Field(description="입실 완료한 수업일 하루 휴식 최대")
    break_limit_minutes: int = Field(description="1일 휴식 제한 (정상 입실 기준)")
    vacation_days: int = Field(description="그달 승인된 휴가 날 수 (휴가 사용)")


class StudentAttendanceViewerResponse(BaseModel):
    can_check: bool = Field(description="출결 감시 관리 권한이 있음")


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
                **entry.model_dump(),
                month_break_warnings=view.header.month_warnings,
                upcoming_vacation=(
                    _period(view.header.upcoming_vacation)
                    if view.header.upcoming_vacation
                    else None
                ),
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
                vacation_days=s.vacation_days,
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
    kind: BreakKind = Field(description="시작 원인 (카메라 OFF·ZEP 퇴장)")
    started_at: datetime
    ended_at: datetime | None = Field(description="진행 중이면 null")
    minutes: int = Field(description="수업 시간 안(점심 제외) 분, 올림")
    end_reason: BreakEndReason | None = Field(description="끝난 이유 (진행 중이면 null)")
    returned_by: BreakReturn | None = Field(
        description="복귀 근거: CAMERA_ON 카메라 ON · ZEP_REENTRY ZEP 재입실 (복귀가 아니면 null)"
    )
    overflow_minutes: int = Field(description="1일 휴식 제한을 넘어 훈련 불참으로 보는 분")
    over_minutes: int = Field(description="1회 제한을 넘은 분")
    warning_decision: WarningDecision | None = Field(
        description="1회 휴식 초과 경고 결정 (대기·제재 없음·경고 처리, 넘지 않았으면 null)"
    )
    warning_reason: str | None = Field(description="경고 결정 사유 (결정 전이면 null)")
    decided_by_name: str | None = Field(
        description="경고 결정한 사람 (자정 자동 제재 없음·결정 전이면 null)"
    )
    decided_at: datetime | None = Field(description="경고 결정 시각")
    overflow_started_at: datetime | None = Field(
        description="1일 휴식 제한을 넘어 훈련 불참이 시작된 시각 (불참이 없으면 null)"
    )
    monthly_warning_count: int | None = Field(
        description="경고 처리면 결정 시점 기준 그달 몇 번째 경고인지 (아니면 null)"
    )
    dm_sent_at: datetime | None = Field(
        description="1회 휴식 초과 DM을 보낸 시각 (보내지 않았거나 실패하면 null)"
    )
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
            end_reason=r.end_reason,
            returned_by=r.returned_by,
            overflow_minutes=r.overflow_minutes,
            over_minutes=b.over_minutes,
            warning_decision=r.warning_decision,
            warning_reason=r.warning_reason,
            decided_by_name=b.decided_by_name,
            decided_at=r.decided_at,
            overflow_started_at=b.overflow_started_at,
            monthly_warning_count=b.monthly_warning_count,
            dm_sent_at=b.dm_sent_at,
            histories=[
                BreakHistoryRefResponse(id=h.id, type=h.type, occurred_at=h.occurred_at)
                for h in b.histories
            ],
        )


class DayNoteResponse(BaseModel):
    id: uuid.UUID
    body: str
    author_id: uuid.UUID | None = Field(description="작성자 (계정이 지워지면 null)")
    author_name: str | None
    created_at: datetime
    updated_at: datetime
    mine: bool = Field(description="보는 사람이 쓴 메모 (고치기·지우기 가능)")

    @classmethod
    def of(
        cls, note: DayNote, *, viewer_id: uuid.UUID, names: dict[uuid.UUID, str]
    ) -> "DayNoteResponse":
        return cls(
            id=note.id,
            body=note.body,
            author_id=note.author_id,
            author_name=names.get(note.author_id) if note.author_id else None,
            created_at=note.created_at,
            updated_at=note.updated_at,
            mine=note.author_id == viewer_id,
        )


class DayNoteRequest(BaseModel):
    body: str = Field(
        max_length=NOTE_MAX_LENGTH * 2,
        description=f"메모 (앞뒤 공백을 빼고 1~{NOTE_MAX_LENGTH:,}자)",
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
    break_limit_minutes: int = Field(description="1일 휴식 제한 (HRD QR 입실 기준)")
    break_count: int = Field(description="휴식 횟수")
    segments: list[DaySegmentResponse] = Field(description="하루 흐름 막대 구간")
    breaks: list[DayBreakResponse] = Field(description="휴식 기록 (카메라 OFF·ZEP 퇴실 구간)")
    notes: list[DayNoteResponse] = Field(description="그날 메모 (쓴 순서)")
    vacation: DayVacationResponse | None = Field(
        description="그날이 든 승인된 휴가 (그날은 감시 제외라 ZEP 기록이 없다, V18)"
    )

    @classmethod
    def of(cls, v: StudentDayView, viewer_id: uuid.UUID) -> "StudentAttendanceDayResponse":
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
            notes=[DayNoteResponse.of(n, viewer_id=viewer_id, names=v.user_names) for n in v.notes],
            vacation=(
                DayVacationResponse(
                    **_period(v.vacation).model_dump(),
                    reason=v.vacation.reason,
                    decided_at=v.vacation.decided_at,
                    decided_by_name=v.vacation_decided_by_name,
                )
                if v.vacation
                else None
            ),
        )


@router.get(
    "/cohorts/{cohort_id}/attendance/students/{student_id}",
    response_model=StudentAttendanceMonthResponse,
    summary="수강생 출결 상세 (월)",
    description="수강생 연결 정보, 그달 달력(감시일·HRD 출결·확인 필요), 오늘까지 요약, "
    "보는 사람이 할 수 있는 일. `month`가 없으면 이번 달.",
)
async def get_student_month(
    cohort_id: uuid.UUID,
    student_id: uuid.UUID,
    user: MonitorReader,
    service: ServiceDep,
    checker: PermissionCheckerDep,
    month: Annotated[str | None, Query(description="YYYY-MM")] = None,
) -> StudentAttendanceMonthResponse:
    view = await service.month(cohort_id, student_id, _parse_month(month))
    viewer = StudentAttendanceViewerResponse(
        can_check=await checker.has(
            user.id, "attendance.monitor.manage", PermissionTarget.cohort(cohort_id)
        ),
    )
    return StudentAttendanceMonthResponse.of(view, viewer)


@router.get(
    "/cohorts/{cohort_id}/attendance/students/{student_id}/days/{day}",
    response_model=StudentAttendanceDayResponse,
    summary="수강생 출결 상세 (하루)",
    description="고른 날의 기준 시각, HRD-Net 입실·퇴실, ZEP 입실·수강 준비 완료, 휴식 합계, "
    "하루 흐름 구간, 휴식 기록과 메모.",
)
async def get_student_day(
    cohort_id: uuid.UUID,
    student_id: uuid.UUID,
    day: date,
    user: MonitorReader,
    service: ServiceDep,
) -> StudentAttendanceDayResponse:
    return StudentAttendanceDayResponse.of(await service.day(cohort_id, student_id, day), user.id)


async def _note_response(request: Request, note: DayNote, viewer_id: uuid.UUID) -> DayNoteResponse:
    directory = cast("StudentDetailDirectory", request.app.state.attendance_cohorts)
    names = await directory.user_names({note.author_id}) if note.author_id else {}
    return DayNoteResponse.of(note, viewer_id=viewer_id, names=names)


@router.post(
    "/cohorts/{cohort_id}/attendance/students/{student_id}/days/{day}/notes",
    response_model=DayNoteResponse,
    status_code=status.HTTP_201_CREATED,
    summary="출결 메모 쓰기",
    description="수강생의 그날 메모를 남긴다. 한 날짜에 여러 개, 1~1,000자.",
)
async def create_day_note(
    cohort_id: uuid.UUID,
    student_id: uuid.UUID,
    day: date,
    body: DayNoteRequest,
    user: MonitorManager,
    notes: NoteServiceDep,
    request: Request,
) -> DayNoteResponse:
    note = await notes.create(cohort_id, student_id, day, body.body, actor_id=user.id)
    return await _note_response(request, note, user.id)


@router.patch(
    "/cohorts/{cohort_id}/attendance/students/{student_id}/days/{day}/notes/{note_id}",
    response_model=DayNoteResponse,
    summary="출결 메모 고치기",
    description="작성자 본인만 고친다 (최고 관리자도 본인 것만).",
)
async def update_day_note(
    cohort_id: uuid.UUID,
    student_id: uuid.UUID,
    day: date,
    note_id: uuid.UUID,
    body: DayNoteRequest,
    user: MonitorManager,
    notes: NoteServiceDep,
    request: Request,
) -> DayNoteResponse:
    note = await notes.update(cohort_id, student_id, day, note_id, body.body, actor_id=user.id)
    return await _note_response(request, note, user.id)


@router.delete(
    "/cohorts/{cohort_id}/attendance/students/{student_id}/days/{day}/notes/{note_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="출결 메모 지우기",
    description="작성자 본인만 지운다. 행을 지우고 감사 로그에 남긴다.",
)
async def delete_day_note(
    cohort_id: uuid.UUID,
    student_id: uuid.UUID,
    day: date,
    note_id: uuid.UUID,
    user: MonitorManager,
    notes: NoteServiceDep,
) -> None:
    await notes.delete(cohort_id, student_id, day, note_id, actor_id=user.id)
