"""디스코드 서버 채널·카테고리·역할 API (계획 DB-4, 원본 guilds 라우터).

GET    /admin/discord/guilds/{guild_id}/channels                채널 트리
POST   /admin/discord/guilds/{guild_id}/channels                채널·카테고리 만들기
PATCH  /admin/discord/guilds/{guild_id}/channels/{channel_id}   보낸 칸만 수정
DELETE /admin/discord/guilds/{guild_id}/channels/{channel_id}   이름 확인 후 삭제
GET    /admin/discord/guilds/{guild_id}/roles                   역할 (위에서부터)
POST   /admin/discord/guilds/{guild_id}/roles                   역할 만들기
PATCH  /admin/discord/guilds/{guild_id}/roles/positions         순서 바꾸기
PATCH  /admin/discord/guilds/{guild_id}/roles/{role_id}         보낸 칸만 수정
DELETE /admin/discord/guilds/{guild_id}/roles/{role_id}         이름 확인 후 삭제

조회는 `discord.guild.read`, 변경은 `discord.guild.manage`(서버별 범위는 서비스, G9).
위험 권한(관리자·서버 관리 등)을 붙이거나 떼는 것은 최고 관리자만.
"""

from typing import Annotated, Literal, Self, cast

from fastapi import APIRouter, Body, Depends, Path, Request, Response, status
from pydantic import BaseModel, Field, model_validator
from redis.asyncio import Redis

from app.contexts.access.presentation.dependencies import require_permission
from app.contexts.audit.application.recorder import AuditRecorder
from app.contexts.discord.application.guild_resources import (
    Actor,
    ChannelCreate,
    ChannelView,
    GuildResourceService,
    RoleCreate,
    RoleView,
)
from app.contexts.discord.application.guilds import GuildService
from app.contexts.discord.domain.permissions import ChannelType, DiscordPermission, RoleOverwrite
from app.contexts.discord.infrastructure.cache import RedisResourceCache
from app.contexts.discord.presentation.guild_router import (
    GuildId,
    Refresh,
    get_guild_service,
)
from app.contexts.identity.domain.entities import User
from app.core.redis import get_redis

router = APIRouter(prefix="/admin/discord/guilds", tags=["admin-discord"])

Reader = Annotated[User, Depends(require_permission("discord.guild.read", any_scope=True))]
Manager = Annotated[User, Depends(require_permission("discord.guild.manage", any_scope=True))]
Snowflake = Annotated[str, Field(pattern=r"^\d{1,32}$")]
ChannelId = Annotated[str, Path(pattern=r"^\d{1,32}$", description="Discord 채널 ID")]
RoleId = Annotated[str, Path(pattern=r"^\d{1,32}$", description="Discord 역할 ID")]
OverwriteState = Literal["allow", "deny", "inherit"]
ChannelName = Annotated[str, Field(min_length=1, max_length=100)]
ChannelTopic = Annotated[str, Field(max_length=1024)]
RoleName = Annotated[str, Field(min_length=1, max_length=100)]
RoleColor = Annotated[str, Field(pattern=r"^#[0-9A-Fa-f]{6}$", description="#RRGGBB")]


def get_resource_service(
    request: Request,
    guilds: Annotated[GuildService, Depends(get_guild_service)],
    redis: Annotated["Redis", Depends(get_redis)],
) -> GuildResourceService:
    return GuildResourceService(
        guilds=guilds,
        discord=guilds.gateway,
        cache=RedisResourceCache(redis),
        audit=cast("AuditRecorder", request.app.state.audit_recorder),
    )


ServiceDep = Annotated[GuildResourceService, Depends(get_resource_service)]


def _actor(user: User) -> Actor:
    return Actor(user_id=user.id, name=user.name, is_super_admin=user.is_super_admin)


def _reject_null(model: BaseModel, names: tuple[str, ...]) -> None:
    for name in names:
        if name in model.model_fields_set and getattr(model, name) is None:
            raise ValueError(f"{name}은(는) null일 수 없습니다.")


# ------------------------------------------------------------------ 채널
class DiscordChannelRoleOverwrite(BaseModel):
    """역할(@everyone은 서버 ID)별 채널 보기·메시지 보내기. inherit = 서버 기본 권한."""

    role_id: Snowflake
    view_channel: OverwriteState = "inherit"
    send_messages: OverwriteState = "inherit"


class DiscordChannelResponse(BaseModel):
    id: str
    type: ChannelType
    name: str
    position: int
    parent_id: str | None
    topic: str | None
    role_overwrites: list[DiscordChannelRoleOverwrite]
    has_other_overwrites: bool = Field(
        description="멤버별 설정이나 보기·보내기 외 권한 설정이 있음 (화면은 그대로 둠)"
    )


class DiscordCategoryResponse(DiscordChannelResponse):
    channels: list[DiscordChannelResponse]


class DiscordChannelTreeResponse(BaseModel):
    categories: list[DiscordCategoryResponse] = Field(description="카테고리와 그 안의 채널")
    uncategorized: list[DiscordChannelResponse] = Field(description="카테고리 밖 채널")


class DiscordChannelCreateRequest(BaseModel):
    type: Literal[ChannelType.TEXT, ChannelType.VOICE, ChannelType.CATEGORY] = ChannelType.TEXT
    name: ChannelName
    parent_id: Snowflake | None = Field(default=None, description="넣을 카테고리 ID")
    topic: ChannelTopic | None = None
    role_overwrites: list[DiscordChannelRoleOverwrite] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def _category_has_no_parent(self) -> Self:
        if self.type == ChannelType.CATEGORY and (
            self.parent_id is not None or self.topic is not None
        ):
            raise ValueError("카테고리는 상위 카테고리·토픽을 가질 수 없습니다.")
        return self


class DiscordChannelUpdateRequest(BaseModel):
    """보낸 칸만 고친다. parent_id·topic은 null이면 해제. role_overwrites는 역할별 설정 전체."""

    name: ChannelName | None = None
    topic: ChannelTopic | None = None
    parent_id: Snowflake | None = None
    position: int | None = Field(default=None, ge=0)
    role_overwrites: list[DiscordChannelRoleOverwrite] | None = Field(default=None, max_length=50)

    @model_validator(mode="after")
    def _required_not_null(self) -> Self:
        _reject_null(self, ("name", "position", "role_overwrites"))
        return self


class DiscordDeleteConfirmRequest(BaseModel):
    confirm: str = Field(description="삭제할 채널·역할의 이름 (같아야 삭제)")


def _overwrites(items: list[DiscordChannelRoleOverwrite]) -> list[RoleOverwrite]:
    return [RoleOverwrite(i.role_id, i.view_channel, i.send_messages) for i in items]


def _channel_fields(view: ChannelView) -> dict[str, object]:
    return {
        "id": view.id,
        "type": view.type,
        "name": view.name,
        "position": view.position,
        "parent_id": view.parent_id,
        "topic": view.topic,
        "role_overwrites": [
            DiscordChannelRoleOverwrite(
                role_id=o.role_id, view_channel=o.view_channel, send_messages=o.send_messages
            )
            for o in view.role_overwrites
        ],
        "has_other_overwrites": view.has_other_overwrites,
    }


def _channel(view: ChannelView) -> DiscordChannelResponse:
    return DiscordChannelResponse.model_validate(_channel_fields(view))


@router.get("/{guild_id}/channels", response_model=DiscordChannelTreeResponse)
async def list_channels(
    user: Reader, service: ServiceDep, guild_id: GuildId, refresh: Refresh = False
) -> DiscordChannelTreeResponse:
    tree = await service.list_channels(user.id, guild_id, refresh=refresh)
    return DiscordChannelTreeResponse(
        categories=[
            DiscordCategoryResponse.model_validate(
                _channel_fields(c.category) | {"channels": [_channel(x) for x in c.channels]}
            )
            for c in tree.categories
        ],
        uncategorized=[_channel(c) for c in tree.uncategorized],
    )


@router.post(
    "/{guild_id}/channels",
    response_model=DiscordChannelResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_channel(
    user: Manager, service: ServiceDep, guild_id: GuildId, body: DiscordChannelCreateRequest
) -> DiscordChannelResponse:
    request = ChannelCreate(
        type=ChannelType(body.type),
        name=body.name,
        parent_id=body.parent_id,
        topic=body.topic,
        role_overwrites=_overwrites(body.role_overwrites),
    )
    return _channel(await service.create_channel(_actor(user), guild_id, request))


@router.patch("/{guild_id}/channels/{channel_id}", response_model=DiscordChannelResponse)
async def update_channel(
    user: Manager,
    service: ServiceDep,
    guild_id: GuildId,
    channel_id: ChannelId,
    body: DiscordChannelUpdateRequest,
) -> DiscordChannelResponse:
    changes = body.model_dump(exclude_unset=True, exclude={"role_overwrites"})
    overwrites = _overwrites(body.role_overwrites) if body.role_overwrites is not None else None
    view = await service.update_channel(_actor(user), guild_id, channel_id, changes, overwrites)
    return _channel(view)


@router.delete("/{guild_id}/channels/{channel_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_channel(
    user: Manager,
    service: ServiceDep,
    guild_id: GuildId,
    channel_id: ChannelId,
    body: Annotated[DiscordDeleteConfirmRequest, Body()],
) -> Response:
    await service.delete_channel(_actor(user), guild_id, channel_id, confirm=body.confirm)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ------------------------------------------------------------------ 역할
class DiscordRoleResponse(BaseModel):
    id: str
    name: str
    color: str | None = Field(description="#RRGGBB (색 없음이면 null)")
    hoist: bool = Field(description="멤버 목록에 따로 표시")
    mentionable: bool
    managed: bool = Field(description="봇·연동이 관리하는 역할 (수정·삭제 불가)")
    is_everyone: bool
    position: int
    permissions: list[DiscordPermission]
    manageable: bool = Field(
        description="봇이 수정·삭제·부여할 수 있음 (봇의 가장 높은 역할보다 아래)"
    )


class DiscordRoleListResponse(BaseModel):
    items: list[DiscordRoleResponse] = Field(description="위(높은 순서)부터")


class DiscordRoleCreateRequest(BaseModel):
    name: RoleName
    color: RoleColor | None = None
    hoist: bool = False
    mentionable: bool = False
    permissions: list[DiscordPermission] = Field(
        default_factory=list, description="위험 권한은 최고 관리자만"
    )


class DiscordRoleUpdateRequest(BaseModel):
    """보낸 칸만 고친다. color null이면 색 없음. permissions는 권한 전체 목록."""

    name: RoleName | None = None
    color: RoleColor | None = None
    hoist: bool | None = None
    mentionable: bool | None = None
    permissions: list[DiscordPermission] | None = None

    @model_validator(mode="after")
    def _required_not_null(self) -> Self:
        _reject_null(self, ("name", "hoist", "mentionable", "permissions"))
        return self


class DiscordRolePosition(BaseModel):
    role_id: Snowflake
    position: int = Field(ge=1, description="1이 @everyone 바로 위, 클수록 위")


class DiscordRolePositionsRequest(BaseModel):
    positions: list[DiscordRolePosition] = Field(min_length=1, max_length=250)


def _role(view: RoleView) -> DiscordRoleResponse:
    return DiscordRoleResponse(
        id=view.id,
        name=view.name,
        color=view.color,
        hoist=view.hoist,
        mentionable=view.mentionable,
        managed=view.managed,
        is_everyone=view.is_everyone,
        position=view.position,
        permissions=[DiscordPermission(p) for p in view.permissions],
        manageable=view.manageable,
    )


@router.get("/{guild_id}/roles", response_model=DiscordRoleListResponse)
async def list_roles(
    user: Reader, service: ServiceDep, guild_id: GuildId, refresh: Refresh = False
) -> DiscordRoleListResponse:
    views = await service.list_roles(user.id, guild_id, refresh=refresh)
    return DiscordRoleListResponse(items=[_role(v) for v in views])


@router.post(
    "/{guild_id}/roles", response_model=DiscordRoleResponse, status_code=status.HTTP_201_CREATED
)
async def create_role(
    user: Manager, service: ServiceDep, guild_id: GuildId, body: DiscordRoleCreateRequest
) -> DiscordRoleResponse:
    request = RoleCreate(
        name=body.name,
        color=body.color,
        hoist=body.hoist,
        mentionable=body.mentionable,
        permissions=[str(p) for p in body.permissions],
    )
    return _role(await service.create_role(_actor(user), guild_id, request))


# /roles/positions는 /roles/{role_id}보다 먼저 등록해야 경로가 겹치지 않는다
@router.patch("/{guild_id}/roles/positions", response_model=DiscordRoleListResponse)
async def reorder_roles(
    user: Manager, service: ServiceDep, guild_id: GuildId, body: DiscordRolePositionsRequest
) -> DiscordRoleListResponse:
    positions = [(p.role_id, p.position) for p in body.positions]
    views = await service.reorder_roles(_actor(user), guild_id, positions)
    return DiscordRoleListResponse(items=[_role(v) for v in views])


@router.patch("/{guild_id}/roles/{role_id}", response_model=DiscordRoleResponse)
async def update_role(
    user: Manager,
    service: ServiceDep,
    guild_id: GuildId,
    role_id: RoleId,
    body: DiscordRoleUpdateRequest,
) -> DiscordRoleResponse:
    changes = body.model_dump(exclude_unset=True, exclude={"permissions"})
    permissions = [str(p) for p in body.permissions] if body.permissions is not None else None
    view = await service.update_role(_actor(user), guild_id, role_id, changes, permissions)
    return _role(view)


@router.delete("/{guild_id}/roles/{role_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_role(
    user: Manager,
    service: ServiceDep,
    guild_id: GuildId,
    role_id: RoleId,
    body: Annotated[DiscordDeleteConfirmRequest, Body()],
) -> Response:
    await service.delete_role(_actor(user), guild_id, role_id, confirm=body.confirm)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
