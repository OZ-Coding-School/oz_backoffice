"""수강생 ZEP 처리의 Redis 조정 (계획 §2.4, decisions T52·T53).

수강생 현재 상태는 DB `attendance_presences`에 둔다(T53 ⑥). Redis에는 잃어도 되는 것만 둔다.
- `oz:attendance:due`: 다음 확인 시각 정렬 집합(멤버 `{cohort_id}:{student_id}`, 1분 작업이 쓴다).
- `oz:attendance:lock:{cohort_id}:{student_id}`: 수강생 잠금 10초. 잡지 못하면 잠깐 기다린다.
- `oz:attendance:lock:tick`: 1분 작업을 한 번에 하나만 (AT-11). 못 잡으면 그 회차는 건너뛴다.
- `oz:attendance:started:{cohort_id}:{date}`: 그날 휴식 계산을 시작했음 (기수 × 날짜 한 번, 2일).
"""

import asyncio
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime
from typing import cast

from redis.asyncio import Redis

from app.shared.errors import ServiceUnavailableError

LOCK_TTL_MS = 10_000
LOCK_WAIT_SECONDS = 5.0
LOCK_RETRY_SECONDS = 0.05
DUE_KEY = "oz:attendance:due"
TICK_LOCK_KEY = "oz:attendance:lock:tick"
TICK_LEASE_MS = 120_000  # 1분 작업 상한 (다음 회차와 겹치면 다음 회차가 건너뜀)
STARTED_TTL_SECONDS = 2 * 24 * 3600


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

    async def due_until(self, now: datetime) -> list[tuple[uuid.UUID, uuid.UUID, datetime]]:
        """확인 시각이 `now` 이하인 (기수, 수강생, 확인 시각), 이른 순."""
        rows = await self._redis.zrangebyscore(DUE_KEY, "-inf", now.timestamp(), withscores=True)
        found = []
        for member, score in cast("list[tuple[str | bytes, float]]", rows):
            parsed = _parse_member(_text(member))
            if parsed is not None:
                found.append((*parsed, datetime.fromtimestamp(float(score), UTC)))
        return found

    async def due_of(self, cohort_id: uuid.UUID, student_id: uuid.UUID) -> datetime | None:
        score = await self._redis.zscore(DUE_KEY, due_member(cohort_id, student_id))
        return None if score is None else datetime.fromtimestamp(score, UTC)

    async def start_day(self, cohort_id: uuid.UUID, day: date) -> bool:
        """그날 휴식 계산 시작을 처음 표시하면 True (이미 했으면 False)."""
        key = f"oz:attendance:started:{cohort_id}:{day.isoformat()}"
        return bool(await self._redis.set(key, "1", nx=True, ex=STARTED_TTL_SECONDS))

    async def clear_day(self, cohort_id: uuid.UUID, day: date) -> None:
        """시작 표시를 지운다 (처리에 실패해 다음 회차에 다시 하도록)."""
        await self._redis.delete(f"oz:attendance:started:{cohort_id}:{day.isoformat()}")

    async def claim_check(self, cohort_id: uuid.UUID, day: date, check: str) -> bool:
        """입실 점검(qr·zep)을 그날 처음 잡으면 True (R-3a)."""
        key = f"oz:attendance:entry_check:{check}:{cohort_id}:{day.isoformat()}"
        return bool(await self._redis.set(key, "1", nx=True, ex=STARTED_TTL_SECONDS))

    async def release_check(self, cohort_id: uuid.UUID, day: date, check: str) -> None:
        """점검 표시를 지운다 (HRD를 받지 못해 다음 분에 다시 하도록)."""
        await self._redis.delete(f"oz:attendance:entry_check:{check}:{cohort_id}:{day.isoformat()}")

    @asynccontextmanager
    async def tick(self) -> AsyncIterator[bool]:
        """1분 작업 단일 실행 잠금. 못 잡으면 False."""
        token = uuid.uuid4().hex
        acquired = bool(await self._redis.set(TICK_LOCK_KEY, token, nx=True, px=TICK_LEASE_MS))
        try:
            yield acquired
        finally:
            if acquired:
                value = await self._redis.get(TICK_LOCK_KEY)
                if value is not None and _text(value) == token:
                    await self._redis.delete(TICK_LOCK_KEY)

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


def _parse_member(member: str) -> tuple[uuid.UUID, uuid.UUID] | None:
    cohort, _, student = member.partition(":")
    try:
        return uuid.UUID(cohort), uuid.UUID(student)
    except ValueError:
        return None


def _text(value: str | bytes) -> str:
    return value.decode() if isinstance(value, bytes) else value
