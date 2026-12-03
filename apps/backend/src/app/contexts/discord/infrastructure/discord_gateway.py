"""Discord REST 클라이언트를 서버 조회·변경 포트로 감싼다 (계획 DB-3·DB-4).

클라이언트 오류는 `DiscordCallError(status, message)`로 바꾼다(토큰·본문 없음).
"""

from collections.abc import Awaitable
from datetime import datetime
from typing import Any

from app.contexts.discord.domain.guilds import (
    DiscordCallError,
    GuildChannel,
    GuildInfo,
    GuildMember,
    GuildRole,
    Overwrite,
)
from app.integrations.discord.client import (
    DiscordApiError,
    DiscordClient,
    DiscordGuildChannel,
    DiscordGuildDetail,
    DiscordRole,
    snowflake_at,
)


def _info(guild: DiscordGuildDetail) -> GuildInfo:
    return GuildInfo(
        id=guild.id,
        name=guild.name,
        icon_url=guild.icon_url,
        approximate_member_count=guild.approximate_member_count,
        approximate_presence_count=guild.approximate_presence_count,
        owner_id=guild.owner_id,
    )


def _role(r: DiscordRole) -> GuildRole:
    return GuildRole(
        id=r.id,
        name=r.name,
        position=r.position,
        permissions=r.permissions,
        managed=r.managed,
        color=r.color,
        hoist=r.hoist,
        mentionable=r.mentionable,
    )


def _channel(c: DiscordGuildChannel) -> GuildChannel:
    return GuildChannel(
        id=c.id,
        name=c.name,
        type=c.type,
        position=c.position,
        parent_id=c.parent_id,
        guild_id=c.guild_id,
        topic=c.topic,
        overwrites=tuple(Overwrite(o.id, o.type, o.allow, o.deny) for o in c.overwrites),
    )


async def _call[T](call: Awaitable[T]) -> T:
    try:
        return await call
    except DiscordApiError as e:
        raise DiscordCallError(e.status, e.message, e.code) from e


class RestGuildGateway:
    def __init__(self, client: DiscordClient) -> None:
        self._client = client

    async def application_id(self) -> str:
        return await _call(self._client.application_id())

    async def bot_guilds(self) -> list[GuildInfo]:
        return [_info(g) for g in await _call(self._client.list_bot_guilds())]

    async def guild(self, guild_id: str) -> GuildInfo | None:
        guild = await _call(self._client.get_guild(guild_id))
        return _info(guild) if guild else None

    async def roles(self, guild_id: str) -> list[GuildRole]:
        return [_role(r) for r in await _call(self._client.list_roles(guild_id))]

    async def bot_role_ids(self, guild_id: str) -> list[str]:
        return await _call(self._client.bot_role_ids(guild_id))

    async def channels(self, guild_id: str) -> list[GuildChannel]:
        return [_channel(c) for c in await _call(self._client.list_channels(guild_id))]

    async def channel(self, channel_id: str) -> GuildChannel | None:
        found = await _call(self._client.get_channel(channel_id))
        return _channel(found) if found else None

    async def create_channel(
        self, guild_id: str, payload: dict[str, Any], *, reason: str
    ) -> GuildChannel:
        return _channel(await _call(self._client.create_channel(guild_id, payload, reason=reason)))

    async def modify_channel(
        self, channel_id: str, payload: dict[str, Any], *, reason: str
    ) -> GuildChannel:
        return _channel(
            await _call(self._client.modify_channel(channel_id, payload, reason=reason))
        )

    async def delete_channel(self, channel_id: str, *, reason: str) -> None:
        await _call(self._client.delete_channel(channel_id, reason=reason))

    async def create_role(
        self, guild_id: str, payload: dict[str, Any], *, reason: str
    ) -> GuildRole:
        return _role(await _call(self._client.create_role(guild_id, payload, reason=reason)))

    async def modify_role(
        self, guild_id: str, role_id: str, payload: dict[str, Any], *, reason: str
    ) -> GuildRole:
        return _role(
            await _call(self._client.modify_role(guild_id, role_id, payload, reason=reason))
        )

    async def delete_role(self, guild_id: str, role_id: str, *, reason: str) -> None:
        await _call(self._client.delete_role(guild_id, role_id, reason=reason))

    async def modify_role_positions(
        self, guild_id: str, positions: list[tuple[str, int]], *, reason: str
    ) -> list[GuildRole]:
        roles = await _call(self._client.modify_role_positions(guild_id, positions, reason=reason))
        return [_role(r) for r in roles]

    async def bot_user_id(self) -> str:
        return await _call(self._client.bot_user_id())

    async def send_message(
        self, channel_id: str, content: str, *, role_ids: list[str], user_ids: list[str]
    ) -> str:
        return await _call(
            self._client.send_message(channel_id, content, role_ids=role_ids, user_ids=user_ids)
        )

    async def recent_messages(
        self, channel_id: str, *, after: datetime, limit: int
    ) -> list[tuple[str, str, str]]:
        rows = await _call(
            self._client.list_messages(channel_id, after=snowflake_at(after), limit=limit)
        )
        return [(m.id, m.author_id, m.content) for m in rows]

    async def members(self, guild_id: str) -> list[GuildMember]:
        rows = await _call(self._client.list_members(guild_id))
        return [GuildMember(id=m.id, name=m.name, role_ids=m.role_ids) for m in rows]

    async def add_member_role(
        self, guild_id: str, user_id: str, role_id: str, *, reason: str
    ) -> None:
        await _call(self._client.add_member_role(guild_id, user_id, role_id, reason=reason))

    async def remove_member_role(
        self, guild_id: str, user_id: str, role_id: str, *, reason: str
    ) -> None:
        await _call(self._client.remove_member_role(guild_id, user_id, role_id, reason=reason))

    async def send_direct_message(self, user_id: str, content: str) -> None:
        await _call(self._client.send_direct_message(user_id, content))
