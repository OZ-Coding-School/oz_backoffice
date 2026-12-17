"""출결 정정 기록 API (decisions T56·T57, 계획 AT-12b).

GET   /admin/cohorts/{cohort_id}/attendance/corrections                      목록 (monitor.read)
GET   /admin/cohorts/{cohort_id}/attendance/corrections/{correction_id}      단건 (monitor.read)
POST  /admin/cohorts/{cohort_id}/attendance/corrections                      만들기 (monitor.manage)
PATCH /admin/cohorts/{cohort_id}/attendance/corrections/{correction_id}      수정 (monitor.manage)
POST  /admin/cohorts/{cohort_id}/attendance/corrections/{correction_id}/cancel
      취소 (monitor.manage)
"""

import uuid
from datetime import date, datetime
from typing import Annotated, cast

from fastapi import APIRouter, Depends, Query, Request, status
from pydantic import BaseModel, Field

from app.contexts.attendance.application.alert_sender import AlertKicker
from app.contexts.attendance.application.correction import (
    CorrectionDetail,
    CorrectionService,
    CorrectionView,
)
from app.contexts.attendance.application.history_check import HistoryDirectory
from app.contexts.attendance.domain.correction import (
    REASON_MAX_LENGTH,
    CorrectionQuery,
    CorrectionRequest,
    CorrectionStatus,
    RequestedCode,
)
from app.contexts.attendance.domain.history_check import MEMO_MAX_LENGTH
from app.contexts.attendance.domain.hrd_sync import HrdDayValues
from app.contexts.attendance.infrastructure.deliveries import TortoiseDeliveryStore
from app.contexts.attendance.infrastructure.repositories import (
    TortoiseAttendanceRecordStore,
    TortoiseAttendanceSettingsRepository,
    TortoiseCorrectionStore,
    TortoiseHistoryStore,
)
from app.contexts.attendance.presentation.history_router import (
    HistoryResponse,
    MonitorManager,
    MonitorReader,
    history_response,
)
from app.contexts.audit.application.recorder import AuditRecorder
from app.core.clock import Clock
from app.core.dependencies import get_clock
from app.core.uow import UnitOfWork

router = APIRouter(prefix="/admin", tags=["admin-attendance"])

Minute = Annotated[int, Field(ge=0, le=1439)]
CODE_DESCRIPTION = "요청 HRD 출결 코드: 01 출석 · 02 결석 · 03 지각 · 04 외출 · 05 조퇴"


def get_correction_service(
    request: Request, clock: Annotated[Clock, Depends(get_clock)]
) -> CorrectionService:
    return CorrectionService(
        corrections=TortoiseCorrectionStore(),
        histories=TortoiseHistoryStore(),
        records=TortoiseAttendanceRecordStore(),
        directory=cast("HistoryDirectory", request.app.state.attendance_cohorts),
        settings=TortoiseAttendanceSettingsRepository(),
        deliveries=TortoiseDeliveryStore(),
        alerts=cast("AlertKicker", request.app.state.attendance_alerts),
        audit=cast("AuditRecorder", request.app.state.audit_recorder),
        clock=clock,
        uow=UnitOfWork(),
    )


ServiceDep = Annotated[CorrectionService, Depends(get_correction_service)]


class HrdValuesResponse(BaseModel):
    status_code: str | None = Field(description="HRD 출결 코드 (휴가는 없음)")
    status_name: str | None = Field(description="HRD 출결 이름 (반영 기록에는 없음)")
    entry_minute: int | None = Field(description="HRD 입실 시각 (자정부터 분)")
    exit_minute: int | None = Field(description="HRD 퇴실 시각")


class CorrectionResponse(BaseModel):
    id: uuid.UUID
    student_id: uuid.UUID
    student_name: str
    hrd_linked: bool = Field(
        description="수강생에게 HRD 훈련생 ID가 있는지. 없으면 반영 비교를 못 하므로 화면이 "
        "Airtable에 HRD-Net 고유 ID 입력을 안내한다(T57)"
    )
    attend_date: date
    status: CorrectionStatus = Field(
        description="PENDING 반영 대기 · REFLECTED 반영됨 · NOT_REFLECTED 미반영 · CANCELED 취소"
    )
    requested_code: str = Field(description=CODE_DESCRIPTION)
    requested_entry_minute: int | None = Field(description="요청 입실 시각 (자정부터 분)")
    requested_exit_minute: int | None = Field(description="요청 퇴실 시각")
    reason: str
    memo: str | None
    history_ids: list[uuid.UUID] = Field(description="근거 히스토리")
    requested_by_id: uuid.UUID | None
    requested_by_name: str | None
    requested_at: datetime = Field(description="처음 요청한 시각 (30일 미반영 기준)")
    reflected_at: datetime | None
    reflected_hrd: HrdValuesResponse | None = Field(description="반영됐을 때 HRD 값")
    closed_at: datetime | None = Field(description="미반영·취소된 시각")
    canceled_by_id: uuid.UUID | None
    canceled_by_name: str | None


class CorrectionDetailResponse(CorrectionResponse):
    histories: list[HistoryResponse] = Field(description="근거 히스토리 (일이 생긴 순)")
    hrd: HrdValuesResponse | None = Field(description="그날 지금 HRD 값 (받은 적 없으면 없음)")


class CorrectionCounts(BaseModel):
    pending: int = Field(description="반영 대기")
    reflected: int = Field(description="반영됨")
    not_reflected: int = Field(description="미반영")
    canceled: int = Field(description="취소")


class CorrectionPageResponse(BaseModel):
    items: list[CorrectionResponse]
    counts: CorrectionCounts = Field(description="상태 조건만 빼고 같은 조건의 건수")
    next_cursor: uuid.UUID | None


class CorrectionCreateRequest(BaseModel):
    history_ids: list[uuid.UUID] = Field(
        min_length=1,
        description="근거 히스토리 (같은 수강생·같은 날 확인 필요 히스토리). "
        "수강생·날짜는 여기서 정한다",
    )
    requested_code: RequestedCode = Field(description=CODE_DESCRIPTION)
    requested_entry_minute: Minute | None = None
    requested_exit_minute: Minute | None = None
    reason: str = Field(min_length=1, max_length=REASON_MAX_LENGTH)
    memo: str | None = Field(default=None, max_length=MEMO_MAX_LENGTH)


class CorrectionUpdateRequest(BaseModel):
    """보낸 칸만 바꾼다. 반영됨·미반영은 `memo`만."""

    history_ids: list[uuid.UUID] | None = Field(default=None, min_length=1)
    requested_code: RequestedCode | None = Field(default=None, description=CODE_DESCRIPTION)
    requested_entry_minute: Minute | None = Field(default=None, description="null이면 지움")
    requested_exit_minute: Minute | None = Field(default=None, description="null이면 지움")
    reason: str | None = Field(default=None, min_length=1, max_length=REASON_MAX_LENGTH)
    memo: str | None = Field(default=None, max_length=MEMO_MAX_LENGTH)


def _hrd(values: HrdDayValues | None) -> HrdValuesResponse | None:
    if values is None:
        return None
    return HrdValuesResponse(
        status_code=values.status_code,
        status_name=values.status_name,
        entry_minute=values.entry_minute,
        exit_minute=values.exit_minute,
    )


def _fields(view: CorrectionView) -> dict[str, object]:
    c = view.correction
    return {
        "id": c.id,
        "student_id": c.student_id,
        "student_name": view.student_name,
        "hrd_linked": view.hrd_linked,
        "attend_date": c.attend_date,
        "status": c.status,
        "requested_code": c.request.code,
        "requested_entry_minute": c.request.entry_minute,
        "requested_exit_minute": c.request.exit_minute,
        "reason": c.request.reason,
        "memo": c.memo,
        "history_ids": list(c.history_ids),
        "requested_by_id": c.requested_by,
        "requested_by_name": view.requested_by_name,
        "requested_at": c.requested_at,
        "reflected_at": c.reflected_at,
        "reflected_hrd": _hrd(c.reflected_hrd),
        "closed_at": c.closed_at,
        "canceled_by_id": c.canceled_by,
        "canceled_by_name": view.canceled_by_name,
    }


def _detail(detail: CorrectionDetail) -> CorrectionDetailResponse:
    return CorrectionDetailResponse.model_validate(
        {
            **_fields(detail.view),
            "histories": [history_response(h) for h in detail.histories],
            "hrd": _hrd(detail.hrd),
        }
    )


@router.get("/cohorts/{cohort_id}/attendance/corrections", response_model=CorrectionPageResponse)
async def list_corrections(
    cohort_id: uuid.UUID,
    _: MonitorReader,
    service: ServiceDep,
    from_: Annotated[date | None, Query(alias="from")] = None,
    to: date | None = None,
    student_id: uuid.UUID | None = None,
    status_: Annotated[list[CorrectionStatus] | None, Query(alias="status")] = None,
    cursor: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> CorrectionPageResponse:
    """만든 순서 최신순, 커서는 마지막 항목 id. `status`는 여러 개."""
    page = await service.page(
        cohort_id,
        CorrectionQuery(
            start=from_,
            end=to,
            student_id=student_id,
            statuses=tuple(status_ or ()),
            before=cursor,
            limit=limit,
        ),
    )
    counts = page.counts
    return CorrectionPageResponse(
        items=[CorrectionResponse.model_validate(_fields(v)) for v in page.items],
        counts=CorrectionCounts(
            pending=counts[CorrectionStatus.PENDING],
            reflected=counts[CorrectionStatus.REFLECTED],
            not_reflected=counts[CorrectionStatus.NOT_REFLECTED],
            canceled=counts[CorrectionStatus.CANCELED],
        ),
        next_cursor=page.next_cursor,
    )


@router.get(
    "/cohorts/{cohort_id}/attendance/corrections/{correction_id}",
    response_model=CorrectionDetailResponse,
)
async def get_correction(
    cohort_id: uuid.UUID, correction_id: uuid.UUID, _: MonitorReader, service: ServiceDep
) -> CorrectionDetailResponse:
    return _detail(await service.get(cohort_id, correction_id))


@router.post(
    "/cohorts/{cohort_id}/attendance/corrections",
    response_model=CorrectionDetailResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_correction(
    cohort_id: uuid.UUID,
    body: CorrectionCreateRequest,
    admin: MonitorManager,
    service: ServiceDep,
) -> CorrectionDetailResponse:
    """근거 히스토리는 '정정 요청함' 확인 완료가 된다. 근거가 섞였거나 확인 필요가 아니면 422,
    이미 다른 정정에 묶였거나 같은 수강생·날짜에 반영 대기가 있으면 409."""
    detail = await service.create(
        cohort_id,
        request=CorrectionRequest(
            code=body.requested_code,
            entry_minute=body.requested_entry_minute,
            exit_minute=body.requested_exit_minute,
            reason=body.reason,
        ),
        memo=body.memo,
        history_ids=body.history_ids,
        actor_id=admin.id,
    )
    return _detail(detail)


@router.patch(
    "/cohorts/{cohort_id}/attendance/corrections/{correction_id}",
    response_model=CorrectionDetailResponse,
)
async def update_correction(
    cohort_id: uuid.UUID,
    correction_id: uuid.UUID,
    body: CorrectionUpdateRequest,
    admin: MonitorManager,
    service: ServiceDep,
) -> CorrectionDetailResponse:
    """반영 대기면 요청 내용·사유·메모·근거, 반영됨·미반영이면 메모만(그 밖은 409), 취소는 409.
    근거에서 빠진 히스토리는 확인 대기로 돌아간다."""
    sent = body.model_fields_set
    names = {
        "requested_code": "code",
        "requested_entry_minute": "entry_minute",
        "requested_exit_minute": "exit_minute",
        "reason": "reason",
    }
    changes: dict[str, object] = {}
    for field, name in names.items():
        if field in sent:
            value = getattr(body, field)
            if value is None and field in ("requested_code", "reason"):
                continue  # 필수 칸은 null로 지울 수 없다 (보내지 않은 것과 같게)
            changes[name] = value
    detail = await service.update(
        cohort_id,
        correction_id,
        request_changes=changes or None,
        memo=body.memo,
        memo_set="memo" in sent,
        history_ids=body.history_ids if "history_ids" in sent else None,
        actor_id=admin.id,
    )
    return _detail(detail)


@router.post(
    "/cohorts/{cohort_id}/attendance/corrections/{correction_id}/cancel",
    response_model=CorrectionDetailResponse,
)
async def cancel_correction(
    cohort_id: uuid.UUID, correction_id: uuid.UUID, admin: MonitorManager, service: ServiceDep
) -> CorrectionDetailResponse:
    """반영 대기만(그 밖은 409). 근거 히스토리는 확인 대기로 돌아간다."""
    return _detail(await service.cancel(cohort_id, correction_id, actor_id=admin.id))
