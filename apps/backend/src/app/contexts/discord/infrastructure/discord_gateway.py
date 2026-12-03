"""Discord REST 클라이언트를 서버 조회 포트로 감싼다 (계획 DB-3).

클라이언트 오류는 `DiscordCallError(status)`로 바꾼다(토큰·본문 없음).
"""

from app.contexts.discord.domain.guilds import (
    DiscordCallError,
    GuildChannel,
    GuildInfo,
    GuildRole,
)
from app.integrations.discord.client import DiscordApiError, DiscordClient, DiscordGuildDetail


def _info(guild: DiscordGuildDetail) -> GuildInfo:
    return GuildInfo(
        id=guild.id,
        name=guild.name,
        icon_url=guild.icon_url,
        approximate_member_count=guild.approximate_member_count,
        approximate_presence_count=guild.approximate_presence_count,
    )


class RestGuildGateway:
    def __init__(self, client: DiscordClient) -> None:
        self._client = client

    async def application_id(self) -> str:
        try:
            return await self._client.application_id()
        except DiscordApiError as e:
            raise DiscordCallError(e.status) from e

    async def bot_guilds(self) -> list[GuildInfo]:
        try:
            return [_info(g) for g in await self._client.list_bot_guilds()]
        except DiscordApiError as e:
            raise DiscordCallError(e.status) from e

    async def guild(self, guild_id: str) -> GuildInfo | None:
        try:
            guild = await self._client.get_guild(guild_id)
        except DiscordApiError as e:
            raise DiscordCallError(e.status) from e
        return _info(guild) if guild else None

    async def roles(self, guild_id: str) -> list[GuildRole]:
        try:
            rows = await self._client.list_roles(guild_id)
        except DiscordApiError as e:
            raise DiscordCallError(e.status) from e
        return [
            GuildRole(
                id=r.id,
                name=r.name,
                position=r.position,
                permissions=r.permissions,
                managed=r.managed,
            )
            for r in rows
        ]

    async def bot_role_ids(self, guild_id: str) -> list[str]:
        try:
            return await self._client.bot_role_ids(guild_id)
        except DiscordApiError as e:
            raise DiscordCallError(e.status) from e

    async def channels(self, guild_id: str) -> list[GuildChannel]:
        try:
            rows = await self._client.list_channels(guild_id)
        except DiscordApiError as e:
            raise DiscordCallError(e.status) from e
        return [
            GuildChannel(
                id=c.id, name=c.name, type=c.type, position=c.position, parent_id=c.parent_id
            )
            for c in rows
        ]
