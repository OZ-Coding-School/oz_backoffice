"""수강생 ZEP 처리의 Redis 조정 (계획 §2.4, decisions T52·T53).

수강생 현재 상태는 DB `attendance_presences`에 둔다(T53 ⑥). Redis에는 잃어도 되는 것만 둔다.
- `oz:attendance:due`: 다음 확인 시각 정렬 집합(멤버 `{cohort_id}:{student_id}`, 1분 작업이 쓴다).
- `oz:attendance:lock:{cohort_id}:{student_id}`: 수강생 잠금 10초. 잡지 못하면 잠깐 기다린다.
"""

import asyncio
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime

from redis.asyncio import Redis

from app.shared.errors import ServiceUnavailableError

LOCK_TTL_MS = 10_000
LOCK_WAIT_SECONDS = 5.0
LOCK_RETRY_SECONDS = 0.05
DUE_KEY = "oz:attendance:due"


def due_member(cohort_id: uuid.UUID, student_id: uuid.UUID) -> str:
    return f"{cohort_id}:{student_id}"


class RedisZepCoordinator:
    def __init__(self, redis: "Redis") -> None:
        self._redis = redis

    async def set_due(
        self, cohort_id: uuid.UUID, student_id: uuid.UUID, due: datetime | None
    ) -> None:
        member = due_member(cohort_id, student_id)
        if due is None:
            await self._redis.zrem(DUE_KEY, member)
        else:
            await self._redis.zadd(DUE_KEY, {member: due.timestamp()})

    @asynccontextmanager
    async def lock(self, cohort_id: uuid.UUID, student_id: uuid.UUID) -> AsyncIterator[None]:
        key = f"oz:attendance:lock:{cohort_id}:{student_id}"
        token = uuid.uuid4().hex
        loop = asyncio.get_running_loop()
        deadline = loop.time() + LOCK_WAIT_SECONDS
        while not await self._redis.set(key, token, nx=True, px=LOCK_TTL_MS):
            if loop.time() >= deadline:
                raise ServiceUnavailableError(
                    "수강생 상태를 처리하는 중입니다. 잠시 뒤 다시 시도하세요.",
                    code="attendance_student_busy",
                )
            await asyncio.sleep(LOCK_RETRY_SECONDS)
        try:
            yield
        finally:
            value = await self._redis.get(key)
            if value is not None and _text(value) == token:
                await self._redis.delete(key)


def _text(value: str | bytes) -> str:
    return value.decode() if isinstance(value, bytes) else value
