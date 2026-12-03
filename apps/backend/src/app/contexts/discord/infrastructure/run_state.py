"""실행 체크포인트·역할부여 잠금 (Redis, decisions G3·G15·G16).

- 체크포인트: hash `oz:discord:checkpoint:{execution_id}` (TTL 1일).
- 잠금: `oz:discord:lock:{name}`에 토큰을 SET NX PX로 걸고, 실행 중 주기적으로 연장한다.
  워커가 죽으면 연장이 멈춰 임대 시간 뒤 풀린다.
"""

import uuid
from typing import Any

from redis.asyncio import Redis

from app.contexts.discord.domain.run import ProgressReporter

CHECKPOINT_TTL_SECONDS = 24 * 60 * 60
LOCK_LEASE_MS = 5 * 60 * 1000  # 5분 (실행 중 1분마다 연장)


def checkpoint_key(execution_id: object) -> str:
    return f"oz:discord:checkpoint:{execution_id}"


def _text(value: Any) -> str:
    return value.decode() if isinstance(value, bytes) else str(value)


class RedisCheckpoint:
    def __init__(
        self,
        redis: "Redis",
        execution_id: object,
        *,
        attempt: int = 1,
        progress: ProgressReporter | None = None,
    ) -> None:
        self._redis = redis
        self.key = checkpoint_key(execution_id)
        self.attempt = attempt
        self.progress = progress or ProgressReporter()

    @property
    def resumed(self) -> bool:
        return self.attempt >= 2

    async def get(self, name: str) -> str | None:
        value = await self._redis.hget(self.key, name)
        return None if value is None else _text(value)

    async def set(self, name: str, value: object) -> None:
        await self._write({name: str(value)})

    async def add(self, group: str, member_id: str, value: str = "") -> None:
        await self._write({f"{group}:{member_id}": value})

    async def members(self, group: str) -> dict[str, str]:
        raw: dict[Any, Any] = await self._redis.hgetall(self.key)
        prefix = f"{group}:"
        return {
            _text(k)[len(prefix) :]: _text(v) for k, v in raw.items() if _text(k).startswith(prefix)
        }

    async def delete(self) -> None:
        await self._redis.delete(self.key)

    async def _write(self, values: dict[str, str]) -> None:
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.hset(self.key, mapping=values)  # type: ignore[arg-type]
            pipe.expire(self.key, CHECKPOINT_TTL_SECONDS)
            await pipe.execute()


class RedisLock:
    """하나만 잡을 수 있는 잠금. 토큰이 같을 때만 연장·해제한다."""

    def __init__(self, redis: "Redis", name: str, *, lease_ms: int = LOCK_LEASE_MS) -> None:
        self._redis = redis
        self.key = f"oz:discord:lock:{name}"
        self._lease_ms = lease_ms
        self._token = uuid.uuid4().hex

    async def acquire(self) -> bool:
        return bool(await self._redis.set(self.key, self._token, nx=True, px=self._lease_ms))

    async def extend(self) -> None:
        if await self._owned():
            await self._redis.pexpire(self.key, self._lease_ms)

    async def release(self) -> None:
        if await self._owned():
            await self._redis.delete(self.key)

    async def _owned(self) -> bool:
        value = await self._redis.get(self.key)
        return value is not None and _text(value) == self._token
