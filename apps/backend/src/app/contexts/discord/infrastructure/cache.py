"""디스코드 서버 목록·상세 Redis 캐시 (계획 DB-3: 5분, 연결 변경 때 지움)."""

import json
from dataclasses import asdict

from redis.asyncio import Redis

from app.contexts.discord.domain.guilds import GuildInfo

GUILDS_KEY = "oz:discord:guilds"
GUILD_TTL_SECONDS = 300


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
