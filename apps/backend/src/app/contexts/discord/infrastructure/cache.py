"""디스코드 서버 목록·상세 Redis 캐시 (계획 DB-3: 5분, 연결 변경 때 지움)."""

import json
from dataclasses import asdict
from typing import Any

from redis.asyncio import Redis

from app.contexts.discord.domain.guilds import GuildChannel, GuildInfo, GuildRole, Overwrite

GUILDS_KEY = "oz:discord:guilds"
GUILD_TTL_SECONDS = 300
RESOURCE_TTL_SECONDS = 60


def guild_key(guild_id: str) -> str:
    return f"oz:discord:guild:{guild_id}"


class RedisGuildCache:
    def __init__(self, redis: "Redis") -> None:
        self._redis = redis

    async def get_guilds(self) -> list[GuildInfo] | None:
        raw = await self._redis.get(GUILDS_KEY)
        return [GuildInfo(**row) for row in json.loads(raw)] if raw is not None else None

    async def set_guilds(self, guilds: list[GuildInfo]) -> None:
        payload = json.dumps([asdict(g) for g in guilds], ensure_ascii=False)
        await self._redis.set(GUILDS_KEY, payload, ex=GUILD_TTL_SECONDS)

    async def get_guild(self, guild_id: str) -> GuildInfo | None:
        raw = await self._redis.get(guild_key(guild_id))
        return GuildInfo(**json.loads(raw)) if raw is not None else None

    async def set_guild(self, guild: GuildInfo) -> None:
        payload = json.dumps(asdict(guild), ensure_ascii=False)
        await self._redis.set(guild_key(guild.id), payload, ex=GUILD_TTL_SECONDS)

    async def invalidate(self, *guild_ids: str) -> None:
        await self._redis.delete(GUILDS_KEY, *(guild_key(g) for g in guild_ids))


def channels_key(guild_id: str) -> str:
    return f"oz:discord:guild:{guild_id}:channels"


def roles_key(guild_id: str) -> str:
    return f"oz:discord:guild:{guild_id}:roles"


def _channel(row: dict[str, Any]) -> GuildChannel:
    overwrites = tuple(Overwrite(**o) for o in row.pop("overwrites"))
    return GuildChannel(**row, overwrites=overwrites)


class RedisResourceCache:
    def __init__(self, redis: "Redis") -> None:
        self._redis = redis

    async def get_channels(self, guild_id: str) -> list[GuildChannel] | None:
        raw = await self._redis.get(channels_key(guild_id))
        return [_channel(row) for row in json.loads(raw)] if raw is not None else None

    async def set_channels(self, guild_id: str, channels: list[GuildChannel]) -> None:
        payload = json.dumps([asdict(c) for c in channels], ensure_ascii=False)
        await self._redis.set(channels_key(guild_id), payload, ex=RESOURCE_TTL_SECONDS)

    async def get_roles(self, guild_id: str) -> list[GuildRole] | None:
        raw = await self._redis.get(roles_key(guild_id))
        return [GuildRole(**row) for row in json.loads(raw)] if raw is not None else None

    async def set_roles(self, guild_id: str, roles: list[GuildRole]) -> None:
        payload = json.dumps([asdict(r) for r in roles], ensure_ascii=False)
        await self._redis.set(roles_key(guild_id), payload, ex=RESOURCE_TTL_SECONDS)

    async def invalidate_channels(self, guild_id: str) -> None:
        await self._redis.delete(channels_key(guild_id))

    async def invalidate_roles(self, guild_id: str) -> None:
        await self._redis.delete(roles_key(guild_id))
