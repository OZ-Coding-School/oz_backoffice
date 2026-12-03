"""디스코드 서버 API (decisions G4·G9, 계획 DB-3).

GET    /admin/discord/guilds                         봇이 들어간 서버 중 볼 수 있는 것
GET    /admin/discord/guilds/bot-invite              봇 초대 링크
GET    /admin/discord/guilds/{guild_id}              서버 상세
POST   /admin/discord/guilds/{guild_id}/connection   연결 (기수·수료생·취업지원)
DELETE /admin/discord/guilds/{guild_id}/connection   연결 해제
GET    /admin/discord/guilds/{guild_id}/bot-health   봇 권한·역할 순서·결과 채널 점검

라우터는 `discord.guild.read`가 어느 범위든 있는지만 보고, 서버별 범위(기수 서버는 담당 범위,
그 밖은 전체)는 서비스가 본다. 외부 목록이라 페이지 없이 한 번에 준다.
"""

import uuid
from typing import Annotated, Self, cast

import httpx
from fastapi import APIRouter, Depends, Path, Query, Request, Response, status
from pydantic import BaseModel, Field, model_validator
from redis.asyncio import Redis

from app.contexts.access.application.permissions import PermissionChecker
from app.contexts.access.presentation.dependencies import (
    get_permission_checker,
    require_permission,
)
from app.contexts.audit.application.recorder import AuditRecorder
from app.contexts.discord.application.guilds import (
    BotHealth,
    CohortGuildLinks,
    GuildService,
    GuildView,
)
from app.contexts.discord.domain.enums import DiscordGuildType
from app.contexts.discord.infrastructure.cache import RedisGuildCache
from app.contexts.discord.infrastructure.discord_gateway import RestGuildGateway
from app.contexts.discord.infrastructure.repositories import TortoiseConnectedGuildRepository
from app.contexts.identity.domain.entities import User
from app.core.config import Settings
from app.core.dependencies import get_app_settings, get_http_client
from app.core.messaging import build_discord
from app.core.redis import get_redis
from app.core.uow import UnitOfWork

router = APIRouter(prefix="/admin/discord/guilds", tags=["admin-discord"])

Reader = Annotated[User, Depends(require_permission("discord.guild.read", any_scope=True))]
Manager = Annotated[User, Depends(require_permission("discord.guild.manage", any_scope=True))]
GuildId = Annotated[str, Path(pattern=r"^\d{1,32}$", description="Discord 서버 ID")]
Refresh = Annotated[bool, Query(description="캐시를 쓰지 않고 Discord에서 새로 읽는다")]


def get_guild_service(
    request: Request,
    settings: Annotated[Settings, Depends(get_app_settings)],
    http: Annotated[httpx.AsyncClient, Depends(get_http_client)],
    checker: Annotated[PermissionChecker, Depends(get_permission_checker)],
    redis: Annotated["Redis", Depends(get_redis)],
) -> GuildService:
    setup = build_discord(settings, http)
    return GuildService(
        discord=RestGuildGateway(setup.client) if setup.client else None,
        cache=RedisGuildCache(redis),
        guilds=TortoiseConnectedGuildRepository(),
        cohorts=cast("CohortGuildLinks", request.app.state.discord_cohort_links),
        permissions=checker,
        audit=cast("AuditRecorder", request.app.state.audit_recorder),
        uow=UnitOfWork(),
    )


ServiceDep = Annotated[GuildService, Depends(get_guild_service)]


class DiscordGuildCohortResponse(BaseModel):
    id: uuid.UUID
    bootcamp_id: uuid.UUID
    bootcamp_name: str
    cohort_number: int


class DiscordGuildResponse(BaseModel):
    id: str
    name: str
    icon_url: str | None
    approximate_member_count: int | None = Field(description="대략적인 멤버 수 (Discord 근사치)")
    approximate_presence_count: int | None = Field(description="대략적인 접속 중 멤버 수")
    guild_type: DiscordGuildType | None = Field(description="연결된 서버 종류 (미연결이면 null)")
    cohort: DiscordGuildCohortResponse | None = Field(description="연결된 기수 (기수 서버만)")


class DiscordGuildListResponse(BaseModel):
    items: list[DiscordGuildResponse]


class DiscordBotInviteResponse(BaseModel):
    url: str = Field(description="봇을 서버에 추가하는 초대 링크 (OAuth2, scope=bot)")
    permissions: list[str] = Field(description="초대할 때 봇에 주는 권한 (관리자)")


class DiscordGuildConnectRequest(BaseModel):
    guild_type: DiscordGuildType
    cohort_id: uuid.UUID | None = Field(default=None, description="기수 서버만 필수")

    @model_validator(mode="after")
    def _cohort_only_for_cohort_guild(self) -> Self:
        if (self.guild_type is DiscordGuildType.COHORT) != (self.cohort_id is not None):
            raise ValueError("기수 서버는 기수가 필요하고, 다른 종류는 기수를 지정할 수 없습니다.")
        return self


class DiscordBotPermissionCheck(BaseModel):
    permission: str
    granted: bool


class DiscordBotRoleOrderCheck(BaseModel):
    role_name: str = Field(description="봇이 부여·관리하는 역할")
    exists: bool
    below_bot: bool | None = Field(
        description="봇의 가장 높은 역할보다 아래인지 (역할이 없으면 null)"
    )


class DiscordBotChannelCheck(BaseModel):
    channel_name: str = Field(description="연결 기수의 켜진 작업이 결과를 남기는 채널")
    exists: bool


class DiscordBotHealthResponse(BaseModel):
    guild_id: str
    healthy: bool = Field(description="필요 권한이 모두 있고 관리할 역할이 모두 봇 역할보다 아래")
    permissions: list[DiscordBotPermissionCheck]
    bot_top_role: str | None
    role_checks: list[DiscordBotRoleOrderCheck] = Field(description="미연결·비기수 서버면 빈 목록")
    channel_checks: list[DiscordBotChannelCheck] = Field(
        description="없으면 봇이 만들 수 있으므로 healthy에는 영향 없음"
    )


def _guild(view: GuildView) -> DiscordGuildResponse:
    g, c = view.guild, view.cohort
    return DiscordGuildResponse(
        id=g.id,
        name=g.name,
        icon_url=g.icon_url,
        approximate_member_count=g.approximate_member_count,
        approximate_presence_count=g.approximate_presence_count,
        guild_type=view.guild_type,
        cohort=DiscordGuildCohortResponse(
            id=c.id,
            bootcamp_id=c.bootcamp_id,
            bootcamp_name=c.bootcamp_name,
            cohort_number=c.cohort_number,
        )
        if c
        else None,
    )


def _health(health: BotHealth) -> DiscordBotHealthResponse:
    return DiscordBotHealthResponse(
        guild_id=health.guild_id,
        healthy=health.healthy,
        permissions=[
            DiscordBotPermissionCheck(permission=p.permission, granted=p.granted)
            for p in health.permissions
        ],
        bot_top_role=health.bot_top_role,
        role_checks=[
            DiscordBotRoleOrderCheck(role_name=r.role_name, exists=r.exists, below_bot=r.below_bot)
            for r in health.role_checks
        ],
        channel_checks=[
            DiscordBotChannelCheck(channel_name=c.channel_name, exists=c.exists)
            for c in health.channel_checks
        ],
    )


@router.get("", response_model=DiscordGuildListResponse)
async def list_guilds(
    user: Reader,
    service: ServiceDep,
    linked: Annotated[bool | None, Query(description="연결 여부로 거름")] = None,
    guild_type: Annotated[DiscordGuildType | None, Query()] = None,
    refresh: Refresh = False,
) -> DiscordGuildListResponse:
    views = await service.list_guilds(
        user.id, linked=linked, guild_type=guild_type, refresh=refresh
    )
    return DiscordGuildListResponse(items=[_guild(v) for v in views])


@router.get("/bot-invite", response_model=DiscordBotInviteResponse)
async def bot_invite(_: Reader, service: ServiceDep) -> DiscordBotInviteResponse:
    invite = await service.bot_invite()
    return DiscordBotInviteResponse(url=invite.url, permissions=invite.permissions)


@router.get("/{guild_id}", response_model=DiscordGuildResponse)
async def get_guild(
    user: Reader, service: ServiceDep, guild_id: GuildId, refresh: Refresh = False
) -> DiscordGuildResponse:
    return _guild(await service.get_guild(user.id, guild_id, refresh=refresh))


@router.post(
    "/{guild_id}/connection",
    response_model=DiscordGuildResponse,
    status_code=status.HTTP_201_CREATED,
)
async def connect_guild(
    user: Manager, service: ServiceDep, guild_id: GuildId, body: DiscordGuildConnectRequest
) -> DiscordGuildResponse:
    view = await service.connect(user.id, guild_id, body.guild_type, body.cohort_id)
    return _guild(view)


@router.delete("/{guild_id}/connection", status_code=status.HTTP_204_NO_CONTENT)
async def disconnect_guild(user: Manager, service: ServiceDep, guild_id: GuildId) -> Response:
    await service.disconnect(user.id, guild_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{guild_id}/bot-health", response_model=DiscordBotHealthResponse)
async def bot_health(
    user: Reader, service: ServiceDep, guild_id: GuildId
) -> DiscordBotHealthResponse:
    return _health(await service.bot_health(user.id, guild_id))
