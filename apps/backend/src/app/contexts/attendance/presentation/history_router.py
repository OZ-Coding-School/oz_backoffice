"""출결 히스토리 조회·확인 API (decisions T53·T54 ④·T56, 계획 AT-12a).

GET  /admin/cohorts/{cohort_id}/attendance/histories                    목록 (monitor.read)
GET  /admin/cohorts/{cohort_id}/attendance/histories/{history_id}       단건 (monitor.read)
POST /admin/cohorts/{cohort_id}/attendance/histories/{history_id}/check
     '정정 불필요'로 확인 + 메모·휴식 처리, 다시 고르기 허용 (monitor.manage)
"""

import uuid
from datetime import date, datetime
from typing import Annotated, cast

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field

from app.contexts.access.presentation.dependencies import require_permission
from app.contexts.attendance.application.alert_sender import AlertKicker
from app.contexts.attendance.application.history_check import (
    HistoryCheckService,
    HistoryDirectory,
    HistoryView,
)
from app.contexts.attendance.domain.enums import (
    BreakKind,
    CheckResult,
    CheckStatus,
    HistoryType,
)
from app.contexts.attendance.domain.history_check import (
    MEMO_MAX_LENGTH,
    CheckFilter,
    HistoryQuery,
)
from app.contexts.attendance.infrastructure.deliveries import TortoiseDeliveryStore
from app.contexts.attendance.infrastructure.repositories import (
    TortoiseAttendanceSettingsRepository,
    TortoiseDayHistoryStore,
    TortoiseHistoryStore,
)
from app.contexts.audit.application.recorder import AuditRecorder
from app.contexts.identity.domain.entities import User
from app.core.clock import Clock
from app.core.dependencies import get_clock
from app.core.uow import UnitOfWork

router = APIRouter(prefix="/admin", tags=["admin-attendance"])

MonitorReader = Annotated[
    User, Depends(require_permission("attendance.monitor.read", cohort_param="cohort_id"))
]
MonitorManager = Annotated[
    User, Depends(require_permission("attendance.monitor.manage", cohort_param="cohort_id"))
]


def get_history_service(
    request: Request, clock: Annotated[Clock, Depends(get_clock)]
) -> HistoryCheckService:
    return HistoryCheckService(
        histories=TortoiseHistoryStore(),
        day_histories=TortoiseDayHistoryStore(),
        settings=TortoiseAttendanceSettingsRepository(),
        directory=cast("HistoryDirectory", request.app.state.attendance_cohorts),
        deliveries=TortoiseDeliveryStore(),
        alerts=cast("AlertKicker", request.app.state.attendance_alerts),
        audit=cast("AuditRecorder", request.app.state.audit_recorder),
        clock=clock,
        uow=UnitOfWork(),
    )


ServiceDep = Annotated[HistoryCheckService, Depends(get_history_service)]


class HistoryIntervalResponse(BaseModel):
    id: uuid.UUID
    kind: BreakKind = Field(description="CAMERA_OFF 카메라 OFF 휴식 · ZEP_EXIT 수업 중 ZEP 퇴실")
    started_at: datetime
    ended_at: datetime | None
    minutes: int = Field(description="수업 시간(점심 제외) 안의 분, 올림")
    over_limit_seq: int | None = Field(description="1회 휴식 제한 초과 그달 순번")
    counted_as_break: bool = Field(description="재입실 확인에서 휴식으로 처리함")


class HistoryResponse(BaseModel):
    id: uuid.UUID
    student_id: uuid.UUID
    student_name: str
    attend_date: date
    type: HistoryType
    occurred_at: datetime = Field(description="일이 생긴 시각 (이벤트·제한에 닿은 시각 등)")
    message_text: str | None = Field(description="근거 ZEP 로그 메시지")
    interval: HistoryIntervalResponse | None = Field(description="근거 구간")
    needs_check: bool
    check_status: CheckStatus | None
    check_result: CheckResult | None
    checked_by_id: uuid.UUID | None
    checked_by_name: str | None
    checked_at: datetime | None
    memo: str | None
    correction_id: uuid.UUID | None = Field(
        description="묶인 출결 정정 기록 (정정 요청함일 때, 취소된 정정 제외)"
    )


class HistoryCounts(BaseModel):
    pending: int = Field(description="확인 대기")
    done: int = Field(description="확인 완료")
    reference: int = Field(description="참고 (확인 필요 아님)")


class HistoryPageResponse(BaseModel):
    items: list[HistoryResponse]
    counts: HistoryCounts = Field(description="확인 상태 조건만 빼고 같은 조건의 건수")
    next_cursor: uuid.UUID | None


class HistoryCheckRequest(BaseModel):
    memo: str = Field(
        min_length=1, max_length=MEMO_MAX_LENGTH, description="확인 사유 (필수, T58 ⑤)"
    )
    counted_as_break: bool | None = Field(
        default=None,
        description="재입실(수업 중 퇴실 구간이 있었던)만: 그 구간을 휴식으로 처리. 없으면 그대로",
    )


def history_response(view: HistoryView) -> HistoryResponse:
    r = view.record
    interval = r.interval
    return HistoryResponse(
        id=r.id,
        student_id=r.student_id,
        student_name=view.student_name,
        attend_date=r.attend_date,
        type=r.type,
        occurred_at=r.occurred_at,
        message_text=r.message.text if r.message else None,
        interval=HistoryIntervalResponse(
            id=interval.id,
            kind=interval.kind,
            started_at=interval.started_at,
            ended_at=interval.ended_at,
            minutes=interval.minutes,
            over_limit_seq=interval.over_limit_seq,
            counted_as_break=interval.counted_as_break,
        )
        if interval is not None
        else None,
        needs_check=r.needs_check,
        check_status=r.check_status,
        check_result=r.check_result,
        checked_by_id=r.checked_by,
        checked_by_name=view.checked_by_name,
        checked_at=r.checked_at,
        memo=r.memo,
        correction_id=r.correction_id,
    )


@router.get("/cohorts/{cohort_id}/attendance/histories", response_model=HistoryPageResponse)
async def list_histories(
    cohort_id: uuid.UUID,
    _: MonitorReader,
    service: ServiceDep,
    from_: Annotated[date | None, Query(alias="from")] = None,
    to: date | None = None,
    student_id: uuid.UUID | None = None,
    type: Annotated[list[HistoryType] | None, Query()] = None,  # 쿼리 이름
    check: CheckFilter | None = None,
    cursor: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> HistoryPageResponse:
    page = await service.page(
        cohort_id,
        HistoryQuery(
            start=from_,
            end=to,
            student_id=student_id,
            types=tuple(type or ()),
            check=check,
            before=cursor,
            limit=limit,
        ),
    )
    return HistoryPageResponse(
        items=[history_response(v) for v in page.items],
        counts=HistoryCounts(**page.counts),
        next_cursor=page.next_cursor,
    )


@router.get(
    "/cohorts/{cohort_id}/attendance/histories/{history_id}", response_model=HistoryResponse
)
async def get_history(
    cohort_id: uuid.UUID, history_id: uuid.UUID, _: MonitorReader, service: ServiceDep
) -> HistoryResponse:
    return history_response(await service.get(cohort_id, history_id))


@router.post(
    "/cohorts/{cohort_id}/attendance/histories/{history_id}/check",
    response_model=HistoryResponse,
)
async def check_history(
    cohort_id: uuid.UUID,
    history_id: uuid.UUID,
    body: HistoryCheckRequest,
    admin: MonitorManager,
    service: ServiceDep,
) -> HistoryResponse:
    view = await service.check(
        cohort_id,
        history_id,
        memo=body.memo,
        counted_as_break=body.counted_as_break,
        actor_id=admin.id,
    )
    return history_response(view)
