"""출결 발송 이력 API (FA-6, decisions T97).

GET  /admin/cohorts/{cohort_id}/attendance/deliveries                         목록 (delivery.read)
GET  /admin/cohorts/{cohort_id}/attendance/deliveries/{delivery_id}           단건 (delivery.read)
POST /admin/cohorts/{cohort_id}/attendance/deliveries/{delivery_id}/review    확인 처리 (manage)
"""

import uuid
from datetime import date, datetime
from typing import Annotated, cast

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field

from app.contexts.access.presentation.dependencies import require_permission
from app.contexts.attendance.application.alert_sender import AlertKicker
from app.contexts.attendance.application.delivery_log import (
    DeliveryLogDirectory,
    DeliveryLogService,
    DeliveryView,
)
from app.contexts.attendance.domain.delivery import MAX_MANUAL_RETRIES
from app.contexts.attendance.domain.delivery_log import (
    DeliveryFilter,
    DeliveryLogQuery,
    DeliveryTab,
    ReviewAction,
    decode_cursor,
    preview,
)
from app.contexts.attendance.domain.enums import (
    DeliveryChannel,
    DeliveryKind,
    DeliveryStatus,
    HistoryType,
)
from app.contexts.attendance.infrastructure.delivery_log import TortoiseDeliveryLog
from app.contexts.attendance.presentation.history_router import SlackContentResponse
from app.contexts.audit.application.recorder import AuditRecorder
from app.contexts.identity.domain.entities import User
from app.core.clock import Clock
from app.core.dependencies import get_clock
from app.core.uow import UnitOfWork

router = APIRouter(prefix="/admin", tags=["admin-attendance"])

DeliveryReader = Annotated[
    User, Depends(require_permission("attendance.delivery.read", cohort_param="cohort_id"))
]
DeliveryManager = Annotated[
    User, Depends(require_permission("attendance.delivery.manage", cohort_param="cohort_id"))
]


def get_delivery_log_service(
    request: Request, clock: Annotated[Clock, Depends(get_clock)]
) -> DeliveryLogService:
    return DeliveryLogService(
        log=TortoiseDeliveryLog(),
        directory=cast("DeliveryLogDirectory", request.app.state.attendance_cohorts),
        audit=cast("AuditRecorder", request.app.state.audit_recorder),
        kicker=cast("AlertKicker | None", getattr(request.app.state, "attendance_alerts", None)),
        clock=clock,
        uow=UnitOfWork(),
    )


ServiceDep = Annotated[DeliveryLogService, Depends(get_delivery_log_service)]


class DeliveryItemResponse(BaseModel):
    id: str
    kind: DeliveryKind = Field(
        description="HISTORY_ALERT Slack 즉시 알림 · DAILY_SUMMARY Slack 하루 요약 · STUDENT_DM DM"
    )
    channel: DeliveryChannel
    notice: str | None = Field(description="알림 종류 (Slack 알림·DM 종류 값)")
    status: DeliveryStatus = Field(
        description="SENT 전송 완료 · FAILED 전송 실패 · UNCERTAIN 확인 필요 · CANCELLED 취소됨"
    )
    error: str | None = Field(description="실패·확인 필요·취소 사유 코드")
    created_at: datetime
    sent_at: datetime | None = Field(description="마지막으로 보내려고 잡은 시각")
    day: date | None = Field(description="발송이 다루는 날 (히스토리·요약·입실 점검의 날짜)")
    student_id: uuid.UUID | None = Field(description="수강생별 발송의 수강생 (요약은 null)")
    people: list[str] | None = Field(
        description="사람 칸 이름: 수강생별 발송은 그 수강생, 요약은 든 수강생(없으면 빈 목록), "
        "요약에 든 수강생을 남기기 전 행은 null"
    )
    preview: str = Field(description="보낸 문구 한 줄 (꾸밈·태그·링크를 뺌, 200자)")
    manual_retries: int = Field(description="[다시 보내기] 한 횟수")
    max_manual_retries: int = MAX_MANUAL_RETRIES
    reviewable: bool = Field(description="전송 실패·확인 필요라 확인 처리할 수 있음")
    can_resend: bool = Field(description="확인 처리할 수 있고 다시 보내기 횟수가 남음")


class DeliveryTransitionResponse(BaseModel):
    at: datetime
    status: DeliveryStatus
    reason: str | None


class DeliveryHistoryResponse(BaseModel):
    id: uuid.UUID
    type: HistoryType
    attend_date: date
    occurred_at: datetime


class DeliveryDetailResponse(DeliveryItemResponse):
    attempts: int = Field(description="이번 발송의 자동 시도 수")
    provider_channel_id: str | None = Field(description="보낸 Slack 채널 id")
    slack: SlackContentResponse | None = Field(description="보낸(보내려던) Slack 메시지")
    dm_content: str | None = Field(description="보낸 DM 본문 (Discord 마크다운)")
    transitions: list[DeliveryTransitionResponse] = Field(description="상태 이력 (오래된 순)")
    history: DeliveryHistoryResponse | None = Field(description="근거 히스토리")
    reviewed_at: datetime | None
    reviewed_by_name: str | None
    review_decision: str | None = Field(
        description="마지막 확인 처리: DELIVERED 전달됨 · NOT_DELIVERED 다시 보내기"
    )


class DeliveryCountsResponse(BaseModel):
    all: int
    sent: int
    failed: int = Field(description="전송 실패 + 확인 필요")
    cancelled: int


class DeliveryTabCountsResponse(BaseModel):
    slack: int
    dm: int


class DeliveryPageResponse(BaseModel):
    items: list[DeliveryItemResponse]
    counts: DeliveryCountsResponse = Field(description="이 탭의 상태별 건수 (검색어만 따름)")
    tab_counts: DeliveryTabCountsResponse = Field(description="탭별 전체 건수 (검색어만 따름)")
    next_cursor: str | None


class DeliveryReviewRequest(BaseModel):
    action: ReviewAction = Field(
        description="DELIVERED [전달됨] → 전송 완료 · RESEND [다시 보내기] (최대 3번)"
    )


def _item_fields(view: DeliveryView) -> dict[str, object]:
    e = view.entry
    return {
        "id": e.id,
        "kind": e.kind,
        "channel": e.channel,
        "notice": e.notice,
        "status": e.status,
        "error": e.error,
        "created_at": e.created_at,
        "sent_at": e.sent_at,
        "day": e.day,
        "student_id": e.student_id,
        "people": view.people,
        "preview": preview(e),
        "manual_retries": e.manual_retries,
        "reviewable": e.reviewable,
        "can_resend": e.can_resend,
    }


def detail_response(view: DeliveryView) -> DeliveryDetailResponse:
    e = view.entry
    return DeliveryDetailResponse.model_validate(
        {
            **_item_fields(view),
            "attempts": e.attempts,
            "provider_channel_id": e.provider_channel_id,
            "slack": (
                SlackContentResponse(
                    text=e.slack.text,
                    blocks=e.slack.blocks,
                    color=e.slack.color,
                    mention_names=e.slack.mention_names,
                )
                if e.slack is not None
                else None
            ),
            "dm_content": e.dm_content,
            "transitions": [
                DeliveryTransitionResponse(at=t.at, status=t.status, reason=t.reason)
                for t in e.transitions
            ],
            "history": (
                DeliveryHistoryResponse(
                    id=e.history.id,
                    type=e.history.type,
                    attend_date=e.history.attend_date,
                    occurred_at=e.history.occurred_at,
                )
                if e.history is not None
                else None
            ),
            "reviewed_at": e.reviewed_at,
            "reviewed_by_name": view.reviewed_by_name,
            "review_decision": e.review_decision,
        }
    )


@router.get("/cohorts/{cohort_id}/attendance/deliveries", response_model=DeliveryPageResponse)
async def list_deliveries(
    cohort_id: uuid.UUID,
    _: DeliveryReader,
    service: ServiceDep,
    tab: DeliveryTab = DeliveryTab.SLACK,
    status: DeliveryFilter = DeliveryFilter.ALL,
    q: Annotated[str | None, Query(max_length=100)] = None,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> DeliveryPageResponse:
    page = await service.page(
        cohort_id,
        DeliveryLogQuery(
            tab=tab,
            filter=status,
            before=decode_cursor(cursor) if cursor else None,
            limit=limit,
        ),
        search=q,
    )
    return DeliveryPageResponse(
        items=[DeliveryItemResponse.model_validate(_item_fields(v)) for v in page.items],
        counts=DeliveryCountsResponse(
            all=page.counts.all,
            sent=page.counts.sent,
            failed=page.counts.failed,
            cancelled=page.counts.cancelled,
        ),
        tab_counts=DeliveryTabCountsResponse(
            slack=page.tab_counts.get(DeliveryTab.SLACK, 0),
            dm=page.tab_counts.get(DeliveryTab.DM, 0),
        ),
        next_cursor=page.next_cursor,
    )


@router.get(
    "/cohorts/{cohort_id}/attendance/deliveries/{delivery_id}",
    response_model=DeliveryDetailResponse,
)
async def get_delivery(
    cohort_id: uuid.UUID, delivery_id: str, _: DeliveryReader, service: ServiceDep
) -> DeliveryDetailResponse:
    return detail_response(await service.get(cohort_id, delivery_id))


@router.post(
    "/cohorts/{cohort_id}/attendance/deliveries/{delivery_id}/review",
    response_model=DeliveryDetailResponse,
)
async def review_delivery(
    cohort_id: uuid.UUID,
    delivery_id: str,
    body: DeliveryReviewRequest,
    user: DeliveryManager,
    service: ServiceDep,
) -> DeliveryDetailResponse:
    view = await service.review(cohort_id, delivery_id, body.action, actor_id=user.id)
    return detail_response(view)
