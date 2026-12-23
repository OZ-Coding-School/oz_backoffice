"""1회 휴식 제한 초과 경고 결정 API (재설계 문서 15번, decisions T88 ③, 계획 R-3b).

POST /admin/cohorts/{cohort_id}/attendance/breaks/{break_id}/warning   결정 (monitor.manage)

Slack [제재 없음]·[경고 처리] 버튼과 같은 서비스다. 화면은 FR-2에서 붙인다.
"""

import uuid
from datetime import datetime
from typing import Annotated, Literal, cast

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from app.contexts.access.presentation.dependencies import require_permission
from app.contexts.attendance.application.alert_sender import AlertKicker
from app.contexts.attendance.application.warning_decision import (
    WarningDecisionService,
    WarningResult,
)
from app.contexts.attendance.domain.enums import WarningDecision
from app.contexts.attendance.domain.warning import REASON_MAX_LENGTH
from app.contexts.attendance.infrastructure.deliveries import TortoiseDeliveryStore
from app.contexts.attendance.infrastructure.repositories import (
    TortoiseAttendanceSettingsRepository,
    TortoiseHistoryStore,
    TortoiseWarningStore,
)
from app.contexts.identity.domain.entities import User
from app.core.clock import Clock
from app.core.dependencies import get_clock
from app.core.uow import UnitOfWork

router = APIRouter(prefix="/admin", tags=["admin-attendance"])

MonitorManager = Annotated[
    User, Depends(require_permission("attendance.monitor.manage", cohort_param="cohort_id"))
]


def get_warning_service(
    request: Request, clock: Annotated[Clock, Depends(get_clock)]
) -> WarningDecisionService:
    return WarningDecisionService(
        warnings=TortoiseWarningStore(),
        histories=TortoiseHistoryStore(),
        deliveries=TortoiseDeliveryStore(),
        settings=TortoiseAttendanceSettingsRepository(),
        kicker=cast("AlertKicker | None", getattr(request.app.state, "attendance_alerts", None)),
        clock=clock,
        uow=UnitOfWork(),
    )


class WarningDecisionRequest(BaseModel):
    decision: Literal["NO_SANCTION", "WARNED"] = Field(
        description="NO_SANCTION 제재 없음(사유 필수) · WARNED 경고 처리(사유 자동)"
    )
    reason: str | None = Field(
        default=None,
        max_length=REASON_MAX_LENGTH,
        description="제재 없음의 사유. 경고 처리는 무시하고 자동 사유를 쓴다",
    )


class WarningDecisionResponse(BaseModel):
    break_id: uuid.UUID
    decision: WarningDecision
    reason: str
    decided_at: datetime
    monthly_warnings: int = Field(description="결정 뒤 그 휴식이 있던 달의 경고 처리 수")
    outing_target: bool = Field(
        description="이번 경고 처리로 그달 경고가 2회 이상이 되어 그날 외출 처리 대상이 됨"
    )

    @classmethod
    def of(cls, result: WarningResult) -> "WarningDecisionResponse":
        return cls(
            break_id=result.break_id,
            decision=result.decision,
            reason=result.reason,
            decided_at=result.decided_at,
            monthly_warnings=result.monthly_warnings,
            outing_target=result.outing_target,
        )


@router.post(
    "/cohorts/{cohort_id}/attendance/breaks/{break_id}/warning",
    response_model=WarningDecisionResponse,
)
async def decide_warning(
    cohort_id: uuid.UUID,
    break_id: uuid.UUID,
    body: WarningDecisionRequest,
    user: MonitorManager,
    service: Annotated[WarningDecisionService, Depends(get_warning_service)],
) -> WarningDecisionResponse:
    """1회 휴식 제한 초과 휴식에 [제재 없음] 또는 [경고 처리]를 고른다.

    그 휴식이 있었던 날 안에만, 한 번만 고를 수 있다(T88). 이미 처리했으면 409
    `warning_already_decided`, 날이 지났으면 422 `warning_decision_closed`.
    """
    result = await service.decide(
        cohort_id, break_id, WarningDecision(body.decision), body.reason, actor_id=user.id
    )
    return WarningDecisionResponse.of(result)
