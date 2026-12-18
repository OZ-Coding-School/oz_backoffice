"""설정 › 외부 연결 API (decisions T66). 최고 관리자만.

GET  /admin/integrations        연결 6개의 상태·값·최근 성공/실패·환경 변수 (점검 결과 1분 재사용)
POST /admin/integrations/check  지금 다시 점검하고 같은 응답을 준다

환경 변수는 값을 주지 않고 빠진 이름만 준다.
"""

from collections.abc import Callable
from datetime import datetime
from typing import Annotated, Literal, cast

import httpx
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from app.contexts.access.presentation.dependencies import SuperAdmin
from app.contexts.system.application.overview import (
    IntegrationOverview,
    IntegrationOverviewItem,
    IntegrationOverviewService,
    IntegrationProbe,
)
from app.contexts.system.infrastructure.repositories import TortoiseIntegrationStatusRepository
from app.core.clock import Clock
from app.core.dependencies import get_clock, get_http_client

router = APIRouter(prefix="/admin/integrations", tags=["admin-integrations"])

Kind = Literal["slack", "discord", "hrd", "google", "airtable", "data_go_kr"]
State = Literal["connected", "warning", "error", "not_configured", "test_mode"]

ProbeFactory = Callable[[httpx.AsyncClient], list[IntegrationProbe]]


def get_overview_service(
    request: Request,
    http: Annotated[httpx.AsyncClient, Depends(get_http_client)],
    clock: Annotated[Clock, Depends(get_clock)],
) -> IntegrationOverviewService:
    """점검 결과를 1분 동안 다시 쓰도록 앱에 하나만 둔다."""
    service = getattr(request.app.state, "integration_overview", None)
    if service is None:
        factory = cast(ProbeFactory, request.app.state.integration_probe_factory)
        service = IntegrationOverviewService(
            factory(http), TortoiseIntegrationStatusRepository(), clock
        )
        request.app.state.integration_overview = service
    return cast(IntegrationOverviewService, service)


ServiceDep = Annotated[IntegrationOverviewService, Depends(get_overview_service)]


class IntegrationScopeResponse(BaseModel):
    name: Literal["mail", "meet", "drive"]
    ok: bool = Field(description="위임 토큰을 받았는지")


class IntegrationHolidayYearResponse(BaseModel):
    year: int
    holiday_count: int
    synced_at: datetime


class IntegrationDetailsResponse(BaseModel):
    workspace_name: str | None = Field(default=None, description="Slack 워크스페이스 이름")
    workspace_matches: bool | None = Field(
        default=None, description="SLACK_WORKSPACE_ID와 같은지 (설정이 없으면 null)"
    )
    bot_name: str | None = Field(default=None, description="Slack·Discord 봇 이름")
    guild_count: int | None = Field(default=None, description="Discord 봇이 들어간 서버 수")
    checked_target: str | None = Field(default=None, description="HRD: 확인에 쓴 기수")
    scopes: list[IntegrationScopeResponse] = Field(
        default_factory=list, description="Google 위임 범위 (쓰는 것만)"
    )
    holiday_years: list[IntegrationHolidayYearResponse] = Field(
        default_factory=list, description="공공데이터포털: 받은 해(올해·내년)"
    )


class IntegrationEnvResponse(BaseModel):
    driver: str | None = Field(description="드라이버 환경 변수 값 (드라이버가 없으면 null)")
    missing: list[str] = Field(description="필요한데 비었거나 형식이 틀린 환경 변수 이름")


class IntegrationSuccessResponse(BaseModel):
    at: datetime
    detail: str = Field(description="무엇을 하다가 (예: 명단 동기화 · 학사)")


class IntegrationFailureResponse(BaseModel):
    at: datetime
    detail: str
    error: str = Field(description="사유 코드 (예: http_401, timeout, invalid_auth)")


class IntegrationItemResponse(BaseModel):
    kind: Kind
    state: State = Field(
        description="connected · warning(확인 필요) · error · not_configured · test_mode(개발용)"
    )
    error: str | None = Field(
        default=None,
        description="점검 사유 코드 (예: invalid_auth, workspace_mismatch, no_target)",
    )
    details: IntegrationDetailsResponse
    env: IntegrationEnvResponse
    last_success: IntegrationSuccessResponse | None
    last_failure: IntegrationFailureResponse | None


class IntegrationOverviewResponse(BaseModel):
    checked_at: datetime = Field(description="점검한 시각")
    items: list[IntegrationItemResponse]


def _item(item: IntegrationOverviewItem) -> IntegrationItemResponse:
    probe, status = item.probe, item.status
    success = (
        IntegrationSuccessResponse(
            at=status.last_success_at, detail=status.last_success_detail or ""
        )
        if status.last_success_at
        else None
    )
    failure = (
        IntegrationFailureResponse(
            at=status.last_failure_at,
            detail=status.last_failure_detail or "",
            error=status.last_failure_error or "unknown",
        )
        if status.last_failure_at
        else None
    )
    return IntegrationItemResponse(
        kind=cast(Kind, item.kind),
        state=probe.state,
        error=probe.error,
        details=IntegrationDetailsResponse(
            workspace_name=probe.workspace_name,
            workspace_matches=probe.workspace_matches,
            bot_name=probe.bot_name,
            guild_count=probe.guild_count,
            checked_target=probe.checked_target,
            scopes=[IntegrationScopeResponse(name=s.name, ok=s.ok) for s in probe.scopes],
            holiday_years=[
                IntegrationHolidayYearResponse(
                    year=y.year, holiday_count=y.holiday_count, synced_at=y.synced_at
                )
                for y in probe.holiday_years
            ],
        ),
        env=IntegrationEnvResponse(driver=item.env.driver, missing=list(item.env.missing)),
        last_success=success,
        last_failure=failure,
    )


def _response(overview: IntegrationOverview) -> IntegrationOverviewResponse:
    return IntegrationOverviewResponse(
        checked_at=overview.checked_at, items=[_item(i) for i in overview.items]
    )


@router.get("", response_model=IntegrationOverviewResponse)
async def get_integrations(_: SuperAdmin, service: ServiceDep) -> IntegrationOverviewResponse:
    return _response(await service.overview())


@router.post("/check", response_model=IntegrationOverviewResponse)
async def check_integrations(_: SuperAdmin, service: ServiceDep) -> IntegrationOverviewResponse:
    return _response(await service.overview(refresh=True))
