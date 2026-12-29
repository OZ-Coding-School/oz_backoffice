"""운영진 휴가 신청 API (decisions V7·V13·V14, 계획 VA-3a).

경로 앞부분은 `/admin/cohorts/{cohort_id}/vacations`.

GET  ?status=&cursor=&limit=          목록 (최신순, 상태별 건수) (read)
GET  /{request_id}                    단건 (read)
POST /{request_id}/pdf-link           휴가신청서 링크 (read)
POST /{request_id}/approve            승인 (manage)
POST /{request_id}/reject             반려, 사유 필수 (manage)
POST /{request_id}/cancel             날짜 골라 취소, 사유 필수 (manage)
POST /{request_id}/hrd-processed      승인 묶음 HRD 처리 완료 (manage)
POST /{request_id}/cancellations/{cancellation_id}/hrd-processed  취소 묶음 HRD 처리 완료 (manage)
"""

import uuid
from datetime import date, datetime
from typing import Annotated, cast

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field

from app.contexts.access.presentation.dependencies import require_permission
from app.contexts.attendance.application.alert_sender import AlertKicker
from app.contexts.attendance.application.vacation_admin import (
    AdminVacationDirectory,
    AdminVacationService,
    AdminVacationView,
)
from app.contexts.attendance.application.vacation_notices import VacationNotifier
from app.contexts.attendance.domain.vacation import (
    CANCEL_REASON_MAX_LENGTH,
    REJECT_REASON_MAX_LENGTH,
    VacationStatus,
)
from app.contexts.attendance.infrastructure.vacations import TortoiseVacationRequestRepository
from app.contexts.attendance.presentation.vacation_router import (
    PdfLinkResponse,
    VacationDayResponse,
    get_alert_kicker,
    get_vacation_notifier,
)
from app.contexts.audit.application.recorder import AuditRecorder
from app.contexts.identity.domain.entities import User
from app.core.clock import Clock
from app.core.dependencies import get_clock, get_file_storage
from app.core.uow import UnitOfWork
from app.integrations.s3 import S3Storage

router = APIRouter(prefix="/admin/cohorts/{cohort_id}/vacations", tags=["admin-vacations"])

VacationReader = Annotated[
    User, Depends(require_permission("attendance.vacation.read", cohort_param="cohort_id"))
]
VacationManager = Annotated[
    User, Depends(require_permission("attendance.vacation.manage", cohort_param="cohort_id"))
]


def get_admin_vacation_service(
    request: Request,
    clock: Annotated[Clock, Depends(get_clock)],
    storage: Annotated[S3Storage, Depends(get_file_storage)],
    notifier: Annotated[VacationNotifier, Depends(get_vacation_notifier)],
    kicker: Annotated[AlertKicker | None, Depends(get_alert_kicker)],
) -> AdminVacationService:
    return AdminVacationService(
        notifier=notifier,
        kicker=kicker,
        directory=cast("AdminVacationDirectory", request.app.state.attendance_cohorts),
        requests=TortoiseVacationRequestRepository(),
        files=storage,
        audit=cast("AuditRecorder", request.app.state.audit_recorder),
        clock=clock,
        uow=UnitOfWork(),
    )


ServiceDep = Annotated[AdminVacationService, Depends(get_admin_vacation_service)]


class AdminVacationStudentResponse(BaseModel):
    id: uuid.UUID
    name: str
    enrolled: bool = Field(description="지금 수강 중")


class AdminVacationCancellationResponse(BaseModel):
    id: uuid.UUID
    canceled_at: datetime
    dates: list[date]
    canceled_by_staff: bool = Field(description="운영진이 취소함")
    canceled_by_name: str | None
    reason: str | None = Field(description="운영진 취소 사유")
    requires_hrd: bool = Field(description="HRD에 반영된 날을 취소함 (HRD 처리 필요)")
    hrd_processed_at: datetime | None
    hrd_processed_by_name: str | None
    refund_pending: bool = Field(description="반납 대기 (HRD 처리 완료 전)")


class AdminVacationResponse(BaseModel):
    id: uuid.UUID
    cohort_id: uuid.UUID
    student: AdminVacationStudentResponse | None
    status: VacationStatus = Field(
        description="PENDING 승인 대기 · APPROVED 승인 · REJECTED 반려 · CANCELED 모든 날 취소"
    )
    start_date: date
    end_date: date
    day_count: int = Field(description="신청한 훈련일 수")
    active_day_count: int = Field(description="사용 중인 날 수")
    reason: str | None
    created_at: datetime | None
    decided_at: datetime | None
    decided_by_name: str | None
    reject_reason: str | None
    canceled_at: datetime | None = Field(description="모든 날을 취소한 시각")
    hrd_processed_at: datetime | None = Field(description="승인 묶음 HRD 처리 완료 시각")
    hrd_processed_by_name: str | None
    hrd_pending: bool = Field(
        description="HRD 처리 대기: 승인 후 HRD 처리 전이거나 HRD 처리 필요 취소 묶음이 있음"
    )
    days: list[VacationDayResponse]
    cancellations: list[AdminVacationCancellationResponse]


def _name(view: AdminVacationView, user_id: uuid.UUID | None) -> str | None:
    return view.user_names.get(user_id) if user_id else None


def admin_response(view: AdminVacationView) -> AdminVacationResponse:
    r = view.request
    return AdminVacationResponse(
        id=r.id,
        cohort_id=r.cohort_id,
        student=(
            AdminVacationStudentResponse(
                id=view.student.student_id, name=view.student.name, enrolled=view.student.enrolled
            )
            if view.student
            else None
        ),
        status=r.status,
        start_date=r.start_date,
        end_date=r.end_date,
        day_count=len(r.days),
        active_day_count=len(r.active_days),
        reason=r.reason,
        created_at=r.created_at,
        decided_at=r.decided_at,
        decided_by_name=_name(view, r.decided_by),
        reject_reason=r.reject_reason,
        canceled_at=r.canceled_at,
        hrd_processed_at=r.hrd_processed_at,
        hrd_processed_by_name=_name(view, r.hrd_processed_by),
        hrd_pending=r.hrd_pending,
        days=[
            VacationDayResponse(date=d.day, status=d.status, cancellation_id=d.cancellation_id)
            for d in r.days
        ],
        cancellations=[
            AdminVacationCancellationResponse(
                id=c.id,
                canceled_at=c.canceled_at,
                dates=sorted(d.day for d in r.days if d.cancellation_id == c.id),
                canceled_by_staff=c.canceled_by != r.applicant_id,
                canceled_by_name=_name(view, c.canceled_by),
                reason=c.reason,
                requires_hrd=c.requires_hrd,
                hrd_processed_at=c.hrd_processed_at,
                hrd_processed_by_name=_name(view, c.hrd_processed_by),
                refund_pending=c.refund_pending,
            )
            for c in r.cancellations
        ],
    )


class VacationCountsResponse(BaseModel):
    PENDING: int
    APPROVED: int
    REJECTED: int
    CANCELED: int


class AdminVacationPageResponse(BaseModel):
    items: list[AdminVacationResponse]
    next_cursor: uuid.UUID | None = Field(description="다음 페이지 cursor (없으면 끝)")
    counts: VacationCountsResponse = Field(description="상태별 건수 (상태 필터와 무관)")


class RejectRequest(BaseModel):
    reason: str = Field(max_length=REJECT_REASON_MAX_LENGTH, description="반려 사유 (필수)")


class AdminCancelRequest(BaseModel):
    dates: list[date] = Field(min_length=1, max_length=100, description="취소할 날")
    reason: str = Field(max_length=CANCEL_REASON_MAX_LENGTH, description="취소 사유 (필수)")


@router.get("", response_model=AdminVacationPageResponse)
async def list_vacations(
    cohort_id: uuid.UUID,
    _: VacationReader,
    service: ServiceDep,
    status_: Annotated[list[VacationStatus] | None, Query(alias="status")] = None,
    cursor: Annotated[uuid.UUID | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> AdminVacationPageResponse:
    page = await service.page(cohort_id, statuses=status_, cursor=cursor, limit=limit)
    return AdminVacationPageResponse(
        items=[admin_response(v) for v in page.items],
        next_cursor=page.next_cursor,
        counts=VacationCountsResponse(**{s.value: n for s, n in page.counts.items()}),
    )


@router.get("/{request_id}", response_model=AdminVacationResponse)
async def get_vacation(
    cohort_id: uuid.UUID, request_id: uuid.UUID, _: VacationReader, service: ServiceDep
) -> AdminVacationResponse:
    return admin_response(await service.get(cohort_id, request_id))


@router.post("/{request_id}/pdf-link", response_model=PdfLinkResponse)
async def vacation_pdf_link(
    cohort_id: uuid.UUID, request_id: uuid.UUID, _: VacationReader, service: ServiceDep
) -> PdfLinkResponse:
    return PdfLinkResponse(url=await service.pdf_link(cohort_id, request_id))


@router.post("/{request_id}/approve", response_model=AdminVacationResponse)
async def approve_vacation(
    cohort_id: uuid.UUID, request_id: uuid.UUID, user: VacationManager, service: ServiceDep
) -> AdminVacationResponse:
    return admin_response(await service.approve(user.id, cohort_id, request_id))


@router.post("/{request_id}/reject", response_model=AdminVacationResponse)
async def reject_vacation(
    cohort_id: uuid.UUID,
    request_id: uuid.UUID,
    body: RejectRequest,
    user: VacationManager,
    service: ServiceDep,
) -> AdminVacationResponse:
    return admin_response(await service.reject(user.id, cohort_id, request_id, reason=body.reason))


@router.post("/{request_id}/cancel", response_model=AdminVacationResponse)
async def cancel_vacation(
    cohort_id: uuid.UUID,
    request_id: uuid.UUID,
    body: AdminCancelRequest,
    user: VacationManager,
    service: ServiceDep,
) -> AdminVacationResponse:
    return admin_response(
        await service.cancel(user.id, cohort_id, request_id, days=body.dates, reason=body.reason)
    )


@router.post("/{request_id}/hrd-processed", response_model=AdminVacationResponse)
async def mark_vacation_hrd_processed(
    cohort_id: uuid.UUID, request_id: uuid.UUID, user: VacationManager, service: ServiceDep
) -> AdminVacationResponse:
    return admin_response(await service.mark_hrd_processed(user.id, cohort_id, request_id))


@router.post(
    "/{request_id}/cancellations/{cancellation_id}/hrd-processed",
    response_model=AdminVacationResponse,
)
async def mark_cancellation_hrd_processed(
    cohort_id: uuid.UUID,
    request_id: uuid.UUID,
    cancellation_id: uuid.UUID,
    user: VacationManager,
    service: ServiceDep,
) -> AdminVacationResponse:
    return admin_response(
        await service.mark_cancellation_hrd_processed(
            user.id, cohort_id, request_id, cancellation_id
        )
    )
