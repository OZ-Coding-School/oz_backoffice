"""출결 히스토리 조회 API (계획 AT-12a, 재설계 계획 §4).

GET  /admin/cohorts/{cohort_id}/attendance/histories                    목록 (monitor.read)
GET  /admin/cohorts/{cohort_id}/attendance/histories/{history_id}       단건 (monitor.read)

히스토리 처리(`…/check`)는 없앴다(T82 ②). 1회 휴식 제한 초과의 경고 결정은 근거 휴식에 있다.
묶음은 없고(T94 ⑥) 항목마다 보낸 알림(`deliveries`)과 확인 필요(`check`)를 준다.
"""

import uuid
from datetime import date, datetime
from typing import Annotated, Any, cast

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field

from app.contexts.access.presentation.dependencies import require_permission
from app.contexts.attendance.application.history_query import (
    HistoryDirectory,
    HistoryQueryService,
    HistoryView,
)
from app.contexts.attendance.domain.enums import (
    BreakEndReason,
    BreakKind,
    BreakReturn,
    DeliveryKind,
    DeliveryStatus,
    HistoryType,
    WarningDecision,
)
from app.contexts.attendance.domain.history_record import (
    HistoryCheck,
    HistoryDelivery,
    HistoryQuery,
    history_check,
)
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
    returned_by: BreakReturn | None = Field(
        description="복귀 근거: CAMERA_ON 카메라 ON · ZEP_REENTRY ZEP 재입실 (복귀가 아니면 null)"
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
            returned_by=row.returned_by,
            minutes=row.minutes,
            overflow_minutes=row.overflow_minutes,
            over_limit_at=row.over_limit_at,
            warning_decision=row.warning_decision,
        )


class SlackContentResponse(BaseModel):
    text: str = Field(description="알림 대체 글")
    blocks: list[dict[str, Any]] = Field(description="Slack 블록 (section·actions·context)")
    color: str | None = Field(description="왼쪽 색 띠 (#RRGGBB)")
    mention_names: dict[str, str] = Field(
        description="블록의 `<@멤버 ID>` 태그 → 직원 이름 (보낸 때 기준)"
    )


class HistoryDeliveryResponse(BaseModel):
    kind: DeliveryKind = Field(description="HISTORY_ALERT Slack 알림 · STUDENT_DM 수강생 DM")
    notice: str | None = Field(description="알림 종류 (Slack 알림·DM 종류 값)")
    status: DeliveryStatus
    sent_at: datetime | None = Field(description="보낸 시각 (보내지 않았으면 null)")
    slack: SlackContentResponse | None = Field(
        default=None,
        description="보낸 Slack 메시지 (단건 조회만, 마지막으로 보내거나 고친 모양)",
    )
    dm_content: str | None = Field(
        default=None, description="보낸 DM 본문 (단건 조회만, Discord 마크다운)"
    )

    @classmethod
    def of(cls, d: HistoryDelivery) -> "HistoryDeliveryResponse":
        slack = (
            SlackContentResponse(
                text=d.slack.text,
                blocks=d.slack.blocks,
                color=d.slack.color,
                mention_names=d.slack.mention_names,
            )
            if d.slack is not None
            else None
        )
        return cls(
            kind=d.kind,
            notice=d.notice,
            status=d.status,
            sent_at=d.sent_at,
            slack=slack,
            dm_content=d.dm_content,
        )


class HistoryResponse(BaseModel):
    id: uuid.UUID
    student_id: uuid.UUID
    student_name: str
    attend_date: date
    type: HistoryType
    occurred_at: datetime = Field(
        description="일이 생긴 시각 (이벤트·제한에 닿은 시각·HRD 시각 등)"
    )
    message_text: str | None = Field(description="근거 ZEP 로그 메시지")
    interval: HistoryIntervalResponse | None = Field(description="근거 휴식")
    warning_order: int | None = Field(
        description="근거 휴식이 경고 처리면 그달 몇 번째 경고인지 (2 이상이면 외출 처리 대상)"
    )
    check: HistoryCheck | None = Field(
        description="확인 필요: WARNING_DECISION 경고 결정(근거 휴식의 결정 상태) · "
        "HRD_CHECK HRD 확인 필요 · 할 일이 없는 유형은 null"
    )
    deliveries: list[HistoryDeliveryResponse] = Field(description="이 히스토리로 보낸 알림")


class HistoryPageResponse(BaseModel):
    items: list[HistoryResponse]
    next_cursor: uuid.UUID | None


def history_response(view: HistoryView) -> HistoryResponse:
    r = view.record
    return HistoryResponse(
        id=r.id,
        student_id=r.student_id,
        student_name=view.student_name,
        attend_date=r.attend_date,
        type=r.type,
        occurred_at=r.occurred_at,
        message_text=r.message.text if r.message else None,
        interval=HistoryIntervalResponse.of(r.interval) if r.interval is not None else None,
        warning_order=r.warning_order,
        check=history_check(r.type),
        deliveries=[HistoryDeliveryResponse.of(d) for d in r.deliveries],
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
            before=cursor,
            limit=limit,
        ),
    )
    return HistoryPageResponse(
        items=[history_response(v) for v in page.items],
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
