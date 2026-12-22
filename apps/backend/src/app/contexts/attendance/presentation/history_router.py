"""출결 히스토리 조회 API (계획 AT-12a, 재설계 계획 §4).

GET  /admin/cohorts/{cohort_id}/attendance/histories                    목록 (monitor.read)
GET  /admin/cohorts/{cohort_id}/attendance/histories/{history_id}       단건 (monitor.read)

히스토리 처리(`…/check`)는 없앴다(T82 ②). 1회 휴식 제한 초과의 경고 결정은 근거 휴식에 있다.
"""

import uuid
from datetime import date, datetime
from typing import Annotated, cast

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field

from app.contexts.access.presentation.dependencies import require_permission
from app.contexts.attendance.application.history_query import (
    HistoryDirectory,
    HistoryQueryService,
    HistoryView,
)
from app.contexts.attendance.domain.enums import (
    HISTORY_GROUPS,
    BreakEndReason,
    BreakKind,
    HistoryGroup,
    HistoryType,
    WarningDecision,
)
from app.contexts.attendance.domain.history_record import HistoryQuery
from app.contexts.attendance.domain.state import IntervalRow
from app.contexts.attendance.infrastructure.repositories import TortoiseHistoryStore
from app.contexts.identity.domain.entities import User

router = APIRouter(prefix="/admin", tags=["admin-attendance"])

MonitorReader = Annotated[
    User, Depends(require_permission("attendance.monitor.read", cohort_param="cohort_id"))
]


def get_history_service(request: Request) -> HistoryQueryService:
    return HistoryQueryService(
        histories=TortoiseHistoryStore(),
        directory=cast("HistoryDirectory", request.app.state.attendance_cohorts),
    )


ServiceDep = Annotated[HistoryQueryService, Depends(get_history_service)]


class HistoryIntervalResponse(BaseModel):
    id: uuid.UUID
    kind: BreakKind = Field(description="휴식 원인: CAMERA_OFF 카메라 OFF · ZEP_EXIT ZEP 퇴장")
    started_at: datetime
    ended_at: datetime | None
    end_reason: BreakEndReason | None = Field(
        description="RETURNED 복귀 · CLASS_END 수업 종료 · EXCLUDED 감시 제외"
    )
    minutes: int = Field(description="계산 구간(점심 제외) 안의 분, 올림")
    overflow_minutes: int = Field(description="그중 1일 제한을 넘어 훈련 불참으로 본 분")
    over_limit_at: datetime | None = Field(description="1회 휴식 제한을 넘은 시각")
    warning_decision: WarningDecision | None = Field(
        description="경고 결정: PENDING 대기 · NO_SANCTION 제재 없음 · WARNED 경고 처리"
    )

    @classmethod
    def of(cls, row: IntervalRow) -> "HistoryIntervalResponse":
        return cls(
            id=row.id,
            kind=row.kind,
            started_at=row.started_at,
            ended_at=row.ended_at,
            end_reason=row.end_reason,
            minutes=row.minutes,
            overflow_minutes=row.overflow_minutes,
            over_limit_at=row.over_limit_at,
            warning_decision=row.warning_decision,
        )


class HistoryResponse(BaseModel):
    id: uuid.UUID
    student_id: uuid.UUID
    student_name: str
    attend_date: date
    type: HistoryType
    group: HistoryGroup = Field(
        description="RECORD 기록 · ENTRY_CHECK 입실 점검 · ALERT 알림 · CORRECTION 정정 필요"
    )
    occurred_at: datetime = Field(description="일이 생긴 시각 (이벤트·제한에 닿은 시각 등)")
    message_text: str | None = Field(description="근거 ZEP 로그 메시지")
    interval: HistoryIntervalResponse | None = Field(description="근거 휴식")


class HistoryCounts(BaseModel):
    record: int = Field(description="기록")
    entry_check: int = Field(description="입실 점검")
    alert: int = Field(description="알림")
    correction: int = Field(description="정정 필요")

    @classmethod
    def of(cls, counts: dict[HistoryGroup, int]) -> "HistoryCounts":
        return cls(**{g.value.lower(): counts.get(g, 0) for g in HistoryGroup})


class HistoryPageResponse(BaseModel):
    items: list[HistoryResponse]
    counts: HistoryCounts = Field(description="묶음 조건만 빼고 같은 조건의 건수")
    next_cursor: uuid.UUID | None


def history_response(view: HistoryView) -> HistoryResponse:
    r = view.record
    return HistoryResponse(
        id=r.id,
        student_id=r.student_id,
        student_name=view.student_name,
        attend_date=r.attend_date,
        type=r.type,
        group=HISTORY_GROUPS[r.type],
        occurred_at=r.occurred_at,
        message_text=r.message.text if r.message else None,
        interval=HistoryIntervalResponse.of(r.interval) if r.interval is not None else None,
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
    group: HistoryGroup | None = None,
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
            group=group,
            before=cursor,
            limit=limit,
        ),
    )
    return HistoryPageResponse(
        items=[history_response(v) for v in page.items],
        counts=HistoryCounts.of(page.counts),
        next_cursor=page.next_cursor,
    )


@router.get(
    "/cohorts/{cohort_id}/attendance/histories/{history_id}",
    response_model=HistoryResponse,
)
async def get_history(
    cohort_id: uuid.UUID, history_id: uuid.UUID, _: MonitorReader, service: ServiceDep
) -> HistoryResponse:
    return history_response(await service.get(cohort_id, history_id))
