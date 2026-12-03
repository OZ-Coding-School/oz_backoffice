"""디스코드 서버의 채널·카테고리·역할 조회·변경 (계획 DB-4, 원본 GuildResourceService).

- 권한: 서버별 범위는 `GuildService.require_access`(G9).
  위험 권한을 붙이거나 떼는 것은 최고 관리자만.
- 조회는 60초 캐시(`refresh`면 새로 읽음), 변경에 성공하면 그 서버의 채널·역할 캐시를 지운다.
- 변경은 Discord 감사 로그 사유(`[admin] 이름: 동작`)와 백오피스 `audit_logs`에 남긴다.
- 채널 덮어쓰기는 역할별 보기·보내기만 바꾸고 멤버별 설정·다른 비트는 그대로 둔다.
  역할 권한도 화면이 모르는 비트는 그대로 둔다.
"""

import logging
import uuid
from collections.abc import Awaitable, Sequence
from dataclasses import dataclass
from typing import Any

from app.contexts.audit.application.recorder import AuditRecorder
from app.contexts.discord.application.guilds import (
    GuildService,
    discord_read,
    require_gateway,
)
from app.contexts.discord.domain.guilds import (
    DiscordCallError,
    DiscordGuildGateway,
    GuildChannel,
    GuildRole,
    Overwrite,
    ResourceCache,
)
from app.contexts.discord.domain.permissions import (
    CHANNEL_TYPE_VALUES,
    ChannelType,
    RoleOverwrite,
    changed_dangerous,
    channel_type_of,
    has_other_overwrites,
    keep_unknown_bits,
    merge_overwrites,
    permission_bits,
    permission_names,
    role_overwrites_of,
)
from app.shared.errors import (
    BusinessRuleViolation,
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    ServiceUnavailableError,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ChannelView:
    id: str
    type: ChannelType
    name: str
    position: int
    parent_id: str | None
    topic: str | None
    role_overwrites: list[RoleOverwrite]
    has_other_overwrites: bool


@dataclass(frozen=True, slots=True)
class CategoryView:
    category: ChannelView
    channels: list[ChannelView]


@dataclass(frozen=True, slots=True)
class ChannelTree:
    categories: list[CategoryView]
    uncategorized: list[ChannelView]


@dataclass(frozen=True, slots=True)
class RoleView:
    id: str
    name: str
    color: str | None  # #RRGGBB
    hoist: bool
    mentionable: bool
    managed: bool
    is_everyone: bool
    position: int
    permissions: list[str]
    manageable: bool  # 봇이 수정·삭제·부여할 수 있음 (봇의 가장 높은 역할보다 아래)


@dataclass(frozen=True, slots=True)
class ChannelCreate:
    type: ChannelType
    name: str
    parent_id: str | None = None
    topic: str | None = None
    role_overwrites: Sequence[RoleOverwrite] = ()


@dataclass(frozen=True, slots=True)
class RoleCreate:
    name: str
    color: str | None = None
    hoist: bool = False
    mentionable: bool = False
    permissions: Sequence[str] = ()


@dataclass(frozen=True, slots=True)
class Actor:
    user_id: uuid.UUID
    name: str
    is_super_admin: bool


async def discord_mutate[T](call: Awaitable[T]) -> T:
    """변경: 403은 봇 권한·역할 순서 문제(409), 400은 Discord 검증 실패(422), 404는 대상 없음."""
    try:
        return await call
    except DiscordCallError as e:
        if e.status == 403:
            raise ConflictError(
                "봇에 필요한 권한이 없거나 대상이 봇 역할보다 위에 있습니다. 봇 점검을 확인하세요.",
                code="discord_missing_permissions",
            ) from e
        if e.status == 400:
            detail = f" ({e.message})" if e.message else ""
            raise BusinessRuleViolation(
                f"Discord가 요청을 거부했습니다{detail}.", code="discord_bad_request"
            ) from e
        if e.status == 404:
            raise NotFoundError(
                "Discord에서 대상을 찾을 수 없습니다.", code="discord_resource_not_found"
            ) from e
        logger.warning("Discord API 변경 실패 - status=%s", e.status)
        raise ServiceUnavailableError(
            "Discord API 호출에 실패했습니다.", code="discord_api_error"
        ) from e


def color_value(color: str | None) -> int:
    return int(color[1:], 16) if color else 0


def _reason(actor: Actor, action: str) -> str:
    return f"[admin] {actor.name}: {action}"


def _ensure_dangerous_allowed(before: int, after: int, actor: Actor) -> None:
    if changed_dangerous(before, after) and not actor.is_super_admin:
        raise PermissionDeniedError(
            "관리자·서버 관리 등 위험 권한은 최고 관리자만 바꿀 수 있습니다.",
            code="dangerous_permission_super_admin_only",
        )


def _ensure_confirm(confirm: str, name: str) -> None:
    if confirm != name:
        raise BusinessRuleViolation("확인용 이름이 실제 이름과 다릅니다.", code="confirm_mismatch")


def to_channel_view(channel: GuildChannel) -> ChannelView:
    return ChannelView(
        id=channel.id,
        type=channel_type_of(channel.type),
        name=channel.name,
        position=channel.position,
        parent_id=channel.parent_id,
        topic=channel.topic,
        role_overwrites=role_overwrites_of(channel.overwrites),
        has_other_overwrites=has_other_overwrites(channel.overwrites),
    )


def build_tree(channels: Sequence[GuildChannel]) -> ChannelTree:
    """카테고리(위치순)와 그 안의 채널, 카테고리 밖 채널. 텍스트 계열이 음성보다 먼저."""

    def order(channel: GuildChannel) -> tuple[int, int, int]:
        is_voice = channel_type_of(channel.type) in (ChannelType.VOICE, ChannelType.STAGE)
        return (int(is_voice), channel.position, int(channel.id))

    categories = sorted(
        (c for c in channels if channel_type_of(c.type) is ChannelType.CATEGORY),
        key=lambda c: (c.position, int(c.id)),
    )
    children: dict[str, list[GuildChannel]] = {c.id: [] for c in categories}
    uncategorized: list[GuildChannel] = []
    for channel in channels:
        if channel.id in children:
            continue
        if channel.parent_id in children:
            children[channel.parent_id].append(channel)
        else:
            uncategorized.append(channel)
    return ChannelTree(
        categories=[
            CategoryView(
                to_channel_view(c), [to_channel_view(x) for x in sorted(children[c.id], key=order)]
            )
            for c in categories
        ],
        uncategorized=[to_channel_view(c) for c in sorted(uncategorized, key=order)],
    )


def to_role_view(role: GuildRole, guild_id: str, bot_top_position: int) -> RoleView:
    return RoleView(
        id=role.id,
        name=role.name,
        color=f"#{role.color:06X}" if role.color else None,
        hoist=role.hoist,
        mentionable=role.mentionable,
        managed=role.managed,
        is_everyone=role.id == guild_id,
        position=role.position,
        permissions=permission_names(role.permissions),
        manageable=not role.managed and role.id != guild_id and role.position < bot_top_position,
    )


def _ordered(roles: Sequence[GuildRole]) -> list[GuildRole]:
    return sorted(roles, key=lambda r: (r.position, int(r.id)), reverse=True)


class GuildResourceService:
    def __init__(
        self,
        *,
        guilds: GuildService,
        discord: DiscordGuildGateway | None,
        cache: ResourceCache,
        audit: AuditRecorder,
    ) -> None:
        self._guilds = guilds
        self._gateway = discord
        self._cache = cache
        self._audit = audit

    @property
    def _discord(self) -> DiscordGuildGateway:
        return require_gateway(self._gateway)

    # ------------------------------------------------------------------ 채널
    async def text_channel_ids(self, guild_id: str) -> set[str]:
        """메시지를 보낼 수 있는 채널(텍스트·공지) ID — 작업의 직접 선택 채널 확인용(캐시 사용).
        권한은 부르는 쪽이 본다."""
        return {c.id for c in await self._channels(guild_id, refresh=False) if c.type in (0, 5)}

    async def list_channels(
        self, user_id: uuid.UUID, guild_id: str, *, refresh: bool = False
    ) -> ChannelTree:
        await self._guilds.require_access(user_id, guild_id)
        return build_tree(await self._channels(guild_id, refresh=refresh))

    async def create_channel(
        self, actor: Actor, guild_id: str, request: ChannelCreate
    ) -> ChannelView:
        await self._guilds.require_access(actor.user_id, guild_id, manage=True)
        payload: dict[str, Any] = {"name": request.name, "type": CHANNEL_TYPE_VALUES[request.type]}
        if request.parent_id is not None:
            payload["parent_id"] = request.parent_id
        if request.topic is not None:
            payload["topic"] = request.topic
        if request.role_overwrites:
            payload["permission_overwrites"] = _overwrite_payload([], request.role_overwrites)
        channel = await discord_mutate(
            self._discord.create_channel(
                guild_id, payload, reason=_reason(actor, f"채널 생성 {request.name}")
            )
        )
        await self._cache.invalidate_channels(guild_id)
        await self._record(actor, "discord.channel.create", guild_id, channel.id, channel.name)
        return to_channel_view(channel)

    async def update_channel(
        self,
        actor: Actor,
        guild_id: str,
        channel_id: str,
        changes: dict[str, Any],
        role_overwrites: Sequence[RoleOverwrite] | None,
    ) -> ChannelView:
        """`changes`는 보낸 칸만(name·topic·parent_id·position, null이면 해제)."""
        await self._guilds.require_access(actor.user_id, guild_id, manage=True)
        channel = await self._channel(guild_id, channel_id)
        payload = dict(changes)
        if role_overwrites is not None:
            payload["permission_overwrites"] = _overwrite_payload(
                channel.overwrites, role_overwrites
            )
        if not payload:
            return to_channel_view(channel)
        updated = await discord_mutate(
            self._discord.modify_channel(
                channel_id, payload, reason=_reason(actor, f"채널 수정 {channel.name}")
            )
        )
        await self._cache.invalidate_channels(guild_id)
        await self._record(actor, "discord.channel.update", guild_id, channel.id, updated.name)
        return to_channel_view(updated)

    async def delete_channel(
        self, actor: Actor, guild_id: str, channel_id: str, *, confirm: str
    ) -> None:
        await self._guilds.require_access(actor.user_id, guild_id, manage=True)
        channel = await self._channel(guild_id, channel_id)
        _ensure_confirm(confirm, channel.name)
        await discord_mutate(
            self._discord.delete_channel(
                channel_id, reason=_reason(actor, f"채널 삭제 {channel.name}")
            )
        )
        await self._cache.invalidate_channels(guild_id)
        await self._record(actor, "discord.channel.delete", guild_id, channel.id, channel.name)

    # ------------------------------------------------------------------ 역할
    async def list_roles(
        self, user_id: uuid.UUID, guild_id: str, *, refresh: bool = False
    ) -> list[RoleView]:
        await self._guilds.require_access(user_id, guild_id)
        roles = await self._roles(guild_id, refresh=refresh)
        bot_top = await self._bot_top_position(guild_id, roles)
        return [to_role_view(r, guild_id, bot_top) for r in _ordered(roles)]

    async def create_role(self, actor: Actor, guild_id: str, request: RoleCreate) -> RoleView:
        await self._guilds.require_access(actor.user_id, guild_id, manage=True)
        bits = permission_bits(request.permissions)
        _ensure_dangerous_allowed(0, bits, actor)
        payload = {
            "name": request.name,
            "color": color_value(request.color),
            "hoist": request.hoist,
            "mentionable": request.mentionable,
            "permissions": str(bits),
        }
        role = await discord_mutate(
            self._discord.create_role(
                guild_id, payload, reason=_reason(actor, f"역할 생성 {request.name}")
            )
        )
        await self._cache.invalidate_roles(guild_id)
        await self._record(actor, "discord.role.create", guild_id, role.id, role.name)
        return to_role_view(role, guild_id, await self._bot_top_position(guild_id))

    async def update_role(
        self,
        actor: Actor,
        guild_id: str,
        role_id: str,
        changes: dict[str, Any],
        permissions: Sequence[str] | None,
    ) -> RoleView:
        """`changes`는 보낸 칸만(name·color·hoist·mentionable, color null이면 색 없음)."""
        await self._guilds.require_access(actor.user_id, guild_id, manage=True)
        role = await self._role(guild_id, role_id)
        if role.managed:
            raise BusinessRuleViolation(
                "봇·연동이 관리하는 역할은 수정할 수 없습니다.", code="role_not_editable"
            )
        payload = {k: v for k, v in changes.items() if k in ("name", "hoist", "mentionable")}
        if "color" in changes:
            payload["color"] = color_value(changes["color"])
        if permissions is not None:
            bits = keep_unknown_bits(role.permissions, permissions)
            _ensure_dangerous_allowed(role.permissions, bits, actor)
            payload["permissions"] = str(bits)
        if not payload:
            return to_role_view(role, guild_id, await self._bot_top_position(guild_id))
        updated = await discord_mutate(
            self._discord.modify_role(
                guild_id, role_id, payload, reason=_reason(actor, f"역할 수정 {role.name}")
            )
        )
        await self._cache.invalidate_roles(guild_id)
        await self._record(actor, "discord.role.update", guild_id, role.id, updated.name)
        return to_role_view(updated, guild_id, await self._bot_top_position(guild_id))

    async def delete_role(self, actor: Actor, guild_id: str, role_id: str, *, confirm: str) -> None:
        await self._guilds.require_access(actor.user_id, guild_id, manage=True)
        role = await self._role(guild_id, role_id)
        if role.id == guild_id or role.managed:
            raise BusinessRuleViolation(
                "@everyone이나 봇·연동이 관리하는 역할은 삭제할 수 없습니다.",
                code="role_not_editable",
            )
        _ensure_confirm(confirm, role.name)
        await discord_mutate(
            self._discord.delete_role(
                guild_id, role_id, reason=_reason(actor, f"역할 삭제 {role.name}")
            )
        )
        await self._cache.invalidate_roles(guild_id)
        await self._record(actor, "discord.role.delete", guild_id, role.id, role.name)

    async def reorder_roles(
        self, actor: Actor, guild_id: str, positions: list[tuple[str, int]]
    ) -> list[RoleView]:
        await self._guilds.require_access(actor.user_id, guild_id, manage=True)
        roles = await discord_mutate(
            self._discord.modify_role_positions(
                guild_id, positions, reason=_reason(actor, "역할 순서 변경")
            )
        )
        await self._cache.invalidate_roles(guild_id)
        await self._record(actor, "discord.role.reorder", guild_id, None, None)
        bot_top = await self._bot_top_position(guild_id, roles)
        return [to_role_view(r, guild_id, bot_top) for r in _ordered(roles)]

    # ------------------------------------------------------------------ 내부
    async def _channels(self, guild_id: str, *, refresh: bool) -> list[GuildChannel]:
        if not refresh and (cached := await self._cache.get_channels(guild_id)) is not None:
            return cached
        channels = await discord_read(self._discord.channels(guild_id))
        await self._cache.set_channels(guild_id, channels)
        return channels

    async def _roles(self, guild_id: str, *, refresh: bool) -> list[GuildRole]:
        if not refresh and (cached := await self._cache.get_roles(guild_id)) is not None:
            return cached
        roles = await discord_read(self._discord.roles(guild_id))
        await self._cache.set_roles(guild_id, roles)
        return roles

    async def _channel(self, guild_id: str, channel_id: str) -> GuildChannel:
        """캐시 없이 최신 채널 (덮어쓰기 병합의 기준)."""
        channel = await discord_read(self._discord.channel(channel_id))
        if channel is None or channel.guild_id != guild_id:
            raise NotFoundError("서버에 없는 채널입니다.", code="channel_not_found")
        return channel

    async def _role(self, guild_id: str, role_id: str) -> GuildRole:
        roles = await discord_read(self._discord.roles(guild_id))
        role = next((r for r in roles if r.id == role_id), None)
        if role is None:
            raise NotFoundError("서버에 없는 역할입니다.", code="role_not_found")
        return role

    async def _bot_top_position(
        self, guild_id: str, roles: Sequence[GuildRole] | None = None
    ) -> int:
        roles = roles if roles is not None else await self._roles(guild_id, refresh=False)
        bot_role_ids = set(await discord_read(self._discord.bot_role_ids(guild_id)))
        return max((r.position for r in roles if r.id in bot_role_ids), default=0)

    async def _record(
        self, actor: Actor, action: str, guild_id: str, target: str | None, name: str | None
    ) -> None:
        after: dict[str, Any] = {"guild_id": guild_id}
        if target is not None:
            after |= {"id": target, "name": name}
        await self._audit.record(
            actor_user_id=actor.user_id,
            action=action,
            target_type="discord_guild",
            target_id=None,
            after=after,
        )


def _overwrite_payload(
    existing: Sequence[Overwrite], requested: Sequence[RoleOverwrite]
) -> list[dict[str, Any]]:
    return [
        {"id": o.id, "type": o.type, "allow": str(o.allow), "deny": str(o.deny)}
        for o in merge_overwrites(existing, requested)
    ]
