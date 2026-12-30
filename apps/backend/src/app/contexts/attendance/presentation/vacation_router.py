"""수강생 휴가 신청 API (decisions V2~V8·V13, 계획 VA-2). 승인된 회원 본인만.

GET  /me/vacations/summary?cohort_id=        내 휴가 현황 (그 기수 수강 중일 때)
GET  /me/vacations/form?cohort_id=           휴가신청서 미리보기 값 (V20)
POST /me/vacations/check                     기간 미리 확인 (저장 없음, V20)
GET  /me/vacations?cohort_id=&cursor=&limit= 내 신청 목록 (최신순, 커서)
POST /me/vacations                           신청 (multipart: 기간·사유·서명 PNG 500KB, 201)
GET  /me/vacations/{request_id}              신청 단건
POST /me/vacations/{request_id}/cancel       날짜를 골라 취소 (같이 고른 날이 취소 묶음 하나)
POST /me/vacations/{request_id}/pdf-link     휴가신청서 PDF 내려받기 링크 (presigned GET 10분)
"""

import uuid
from datetime import date, datetime
from typing import Annotated, cast

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile, status
from pydantic import BaseModel, Field

from app.contexts.access.presentation.dependencies import ApprovedUser
from app.contexts.attendance.application.alert_sender import AlertKicker
from app.contexts.attendance.application.vacation_notices import (
    VacationNoticeDirectory,
    VacationNotifier,
)
from app.contexts.attendance.application.vacations import (
    SIGNATURE_MAX_BYTES,
    StudentVacationService,
    VacationDirectory,
)
from app.contexts.attendance.domain.vacation import (
    SelectableState,
    VacationBalance,
    VacationDayStatus,
    VacationRequest,
    VacationStatus,
)
from app.contexts.attendance.infrastructure.repositories import (
    TortoiseAttendanceSettingsRepository,
)
from app.contexts.attendance.infrastructure.vacation_notices import TortoiseVacationNoticeStore
from app.contexts.attendance.infrastructure.vacations import TortoiseVacationRequestRepository
from app.core.clock import Clock
from app.core.config import Settings
from app.core.dependencies import get_app_settings, get_clock, get_file_storage
from app.core.uow import UnitOfWork
from app.integrations.pdf.vacation_form import is_png, render_vacation_form
from app.integrations.s3 import S3Storage
from app.shared.errors import BusinessRuleViolation

router = APIRouter(prefix="/me/vacations", tags=["my-vacations"])


def get_vacation_notifier(
    request: Request, settings: Annotated[Settings, Depends(get_app_settings)]
) -> VacationNotifier:
    """휴가 알림을 출결 발송 큐에 넣는다 (VA-3b, V15)."""
    return VacationNotifier(
        directory=cast("VacationNoticeDirectory", request.app.state.attendance_cohorts),
        requests=TortoiseVacationRequestRepository(),
        store=TortoiseVacationNoticeStore(),
        settings=TortoiseAttendanceSettingsRepository(),
        frontend_base_url=settings.frontend_base_url,
    )


def get_alert_kicker(request: Request) -> AlertKicker | None:
    return cast("AlertKicker | None", getattr(request.app.state, "attendance_alerts", None))


def get_vacation_service(
    request: Request,
    clock: Annotated[Clock, Depends(get_clock)],
    storage: Annotated[S3Storage, Depends(get_file_storage)],
    notifier: Annotated[VacationNotifier, Depends(get_vacation_notifier)],
    kicker: Annotated[AlertKicker | None, Depends(get_alert_kicker)],
) -> StudentVacationService:
    return StudentVacationService(
        notifier=notifier,
        kicker=kicker,
        directory=cast("VacationDirectory", request.app.state.attendance_cohorts),
        requests=TortoiseVacationRequestRepository(),
        settings=TortoiseAttendanceSettingsRepository(),
        files=storage,
        render_pdf=render_vacation_form,
        check_signature=is_png,
        clock=clock,
        uow=UnitOfWork(),
    )


ServiceDep = Annotated[StudentVacationService, Depends(get_vacation_service)]


class UnitPeriodResponse(BaseModel):
    number: int = Field(description="단위기간 번호 (1부터)")
    start: date
    end: date


class SelectableDayResponse(BaseModel):
    date: date
    state: SelectableState = Field(
        description="AVAILABLE 신청 가능 · OCCUPIED 이미 휴가가 있음 · NOT_EARNED 휴가가 모자람"
    )


class VacationSummaryResponse(BaseModel):
    cohort_id: uuid.UUID
    periods: list[UnitPeriodResponse] = Field(description="단위기간 (V5)")
    total_count: int = Field(description="과정 전체에서 쓸 수 있는 휴가 수")
    earned_count: int = Field(description="오늘까지 생긴 휴가 수")
    used_count: int = Field(description="사용 중 (승인 대기·승인)")
    pending_count: int = Field(description="사용 중 가운데 승인 대기")
    refund_pending_count: int = Field(
        description="반납 대기: HRD에 반영된 휴가를 취소해 운영진 HRD 처리 완료를 기다리는 날"
    )
    remaining_count: int = Field(description="남은 휴가 = total − used − refund_pending")
    selectable_days: list[SelectableDayResponse] = Field(
        description="어제 ~ 기수 종료일의 훈련일과 하루만 신청할 때의 상태 (훈련일이 아니면 없음)"
    )
    approved_count: int = Field(description="사용 = 승인된 사용 중인 날 + 반납 대기 (V20)")
    unused_count: int = Field(
        description="미사용 = 오늘까지 생긴 휴가 − 사용 중 − 반납 대기, 0 아래는 0 (V20)"
    )
    next_earn_date: date | None = Field(
        description="다음에 휴가가 생기는 날 (오늘이 속한 단위기간이 끝난 다음 날, 없으면 null)"
    )


def _summary(cohort_id: uuid.UUID, balance: VacationBalance) -> VacationSummaryResponse:
    return VacationSummaryResponse(
        cohort_id=cohort_id,
        periods=[
            UnitPeriodResponse(number=p.number, start=p.start, end=p.end) for p in balance.periods
        ],
        total_count=balance.total_count,
        earned_count=balance.earned_count,
        used_count=balance.used_count,
        pending_count=balance.pending_count,
        refund_pending_count=balance.refund_pending_count,
        remaining_count=balance.remaining_count,
        selectable_days=[
            SelectableDayResponse(date=s.day, state=s.state) for s in balance.selectable_days
        ],
        approved_count=balance.approved_count,
        unused_count=balance.unused_count,
        next_earn_date=balance.next_earn_date,
    )


class VacationFormResponse(BaseModel):
    name: str
    birth_date: date | None
    course_name: str = Field(description="훈련과정: HRD 과정 이름, 없으면 과정 이름")
    cohort_number: int = Field(description="차수: HRD 회차, 없으면 기수 ('N 차수')")
    written_on: date = Field(description="작성일 (오늘)")
    default_reason: str = Field(description="사유를 비우면 들어가는 문구")


class VacationCheckRequest(BaseModel):
    cohort_id: uuid.UUID
    start_date: date
    end_date: date


class VacationCheckResponse(BaseModel):
    days: list[date] = Field(description="휴가로 쓰는 훈련일 (차감 예정)")
    day_count: int


class VacationDayResponse(BaseModel):
    date: date
    status: VacationDayStatus = Field(description="ACTIVE 사용 중 · CANCELED 취소 · REJECTED 반려")
    cancellation_id: uuid.UUID | None


class VacationCancellationResponse(BaseModel):
    id: uuid.UUID
    canceled_at: datetime
    dates: list[date]
    requires_hrd: bool = Field(description="HRD에 반영된 날을 취소함 (운영진 HRD 처리 필요)")
    hrd_processed_at: datetime | None
    refund_pending: bool = Field(
        description="반납 대기 (HRD 처리 완료 전에는 휴가 수가 돌아오지 않음)"
    )
    canceled_by_staff: bool = Field(description="운영진이 취소함 (V14)")
    reason: str | None = Field(description="운영진 취소 사유 (수강생 취소는 없음)")


class VacationRequestResponse(BaseModel):
    id: uuid.UUID
    cohort_id: uuid.UUID
    status: VacationStatus = Field(
        description="PENDING 승인 대기 · APPROVED 승인 · REJECTED 반려 · CANCELED 모든 날 취소"
    )
    start_date: date = Field(description="신청한 기간 시작 (달력 날짜)")
    end_date: date
    day_count: int = Field(description="신청한 훈련일 수")
    active_day_count: int = Field(description="사용 중인 날 수")
    reason: str | None
    created_at: datetime | None
    decided_at: datetime | None
    reject_reason: str | None
    canceled_at: datetime | None = Field(description="모든 날을 취소한 시각")
    hrd_processed_at: datetime | None = Field(description="승인 신청의 HRD 처리 완료 시각")
    days: list[VacationDayResponse]
    cancellations: list[VacationCancellationResponse]


def vacation_response(request: VacationRequest) -> VacationRequestResponse:
    return VacationRequestResponse(
        id=request.id,
        cohort_id=request.cohort_id,
        status=request.status,
        start_date=request.start_date,
        end_date=request.end_date,
        day_count=len(request.days),
        active_day_count=len(request.active_days),
        reason=request.reason,
        created_at=request.created_at,
        decided_at=request.decided_at,
        reject_reason=request.reject_reason,
        canceled_at=request.canceled_at,
        hrd_processed_at=request.hrd_processed_at,
        days=[
            VacationDayResponse(date=d.day, status=d.status, cancellation_id=d.cancellation_id)
            for d in request.days
        ],
        cancellations=[
            VacationCancellationResponse(
                id=c.id,
                canceled_at=c.canceled_at,
                dates=sorted(d.day for d in request.days if d.cancellation_id == c.id),
                requires_hrd=c.requires_hrd,
                hrd_processed_at=c.hrd_processed_at,
                refund_pending=c.refund_pending,
                canceled_by_staff=c.canceled_by != request.applicant_id,
                reason=c.reason,
            )
            for c in request.cancellations
        ],
    )


class VacationPageResponse(BaseModel):
    items: list[VacationRequestResponse]
    next_cursor: uuid.UUID | None = Field(description="다음 페이지 cursor (없으면 끝)")


class CancelRequest(BaseModel):
    dates: list[date] = Field(min_length=1, max_length=100, description="취소할 날")


class PdfLinkResponse(BaseModel):
    url: str = Field(description="presigned GET (만료 10분)")


@router.get("/summary", response_model=VacationSummaryResponse)
async def vacation_summary(
    user: ApprovedUser, service: ServiceDep, cohort_id: Annotated[uuid.UUID, Query()]
) -> VacationSummaryResponse:
    return _summary(cohort_id, await service.balance(user.id, cohort_id))


@router.get("/form", response_model=VacationFormResponse)
async def vacation_form(
    user: ApprovedUser, service: ServiceDep, cohort_id: Annotated[uuid.UUID, Query()]
) -> VacationFormResponse:
    form = await service.form(user.id, cohort_id)
    return VacationFormResponse(
        name=form.name,
        birth_date=form.birth_date,
        course_name=form.course_name,
        cohort_number=form.cohort_number,
        written_on=form.written_on,
        default_reason=form.default_reason,
    )


@router.post("/check", response_model=VacationCheckResponse)
async def check_vacation(
    user: ApprovedUser, service: ServiceDep, body: VacationCheckRequest
) -> VacationCheckResponse:
    days = await service.check(user.id, body.cohort_id, start=body.start_date, end=body.end_date)
    return VacationCheckResponse(days=days, day_count=len(days))


@router.get("", response_model=VacationPageResponse)
async def list_vacations(
    user: ApprovedUser,
    service: ServiceDep,
    cohort_id: Annotated[uuid.UUID, Query()],
    cursor: Annotated[uuid.UUID | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> VacationPageResponse:
    page = await service.page(user.id, cohort_id, cursor=cursor, limit=limit)
    return VacationPageResponse(
        items=[vacation_response(r) for r in page.items], next_cursor=page.next_cursor
    )


@router.post("", response_model=VacationRequestResponse, status_code=status.HTTP_201_CREATED)
async def submit_vacation(
    user: ApprovedUser,
    service: ServiceDep,
    cohort_id: Annotated[uuid.UUID, Form()],
    start_date: Annotated[date, Form()],
    end_date: Annotated[date, Form()],
    signature: Annotated[UploadFile, File(description="서명 이미지 PNG (500KB까지)")],
    # 앞뒤 공백까지 받는 상한. 사유 200자는 도메인이 검사한다 (V20 ④)
    reason: Annotated[str | None, Form(max_length=1000)] = None,
) -> VacationRequestResponse:
    body = await signature.read(SIGNATURE_MAX_BYTES + 1)
    if len(body) > SIGNATURE_MAX_BYTES:
        raise BusinessRuleViolation(
            "서명 이미지는 500KB까지 올릴 수 있습니다.", code="vacation_signature_too_large"
        )
    request = await service.submit(
        user.id, cohort_id, start=start_date, end=end_date, reason=reason, signature=body
    )
    return vacation_response(request)


@router.get("/{request_id}", response_model=VacationRequestResponse)
async def get_vacation(
    user: ApprovedUser, service: ServiceDep, request_id: uuid.UUID
) -> VacationRequestResponse:
    return vacation_response(await service.get(user.id, request_id))


@router.post("/{request_id}/cancel", response_model=VacationRequestResponse)
async def cancel_vacation(
    user: ApprovedUser, service: ServiceDep, request_id: uuid.UUID, body: CancelRequest
) -> VacationRequestResponse:
    return vacation_response(await service.cancel(user.id, request_id, body.dates))


@router.post("/{request_id}/pdf-link", response_model=PdfLinkResponse)
async def vacation_pdf_link(
    user: ApprovedUser, service: ServiceDep, request_id: uuid.UUID
) -> PdfLinkResponse:
    return PdfLinkResponse(url=await service.pdf_link(user.id, request_id))
