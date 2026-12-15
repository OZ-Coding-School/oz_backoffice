"""수강생 하루 ZEP 상태의 Redis 저장 (계획 §2.4, decisions T52).

- `oz:attendance:student:{cohort_id}:{student_id}`: 상태 JSON + 만들 때의 감시 시작 시각, 2일 TTL.
- `oz:attendance:due`: 다음 확인 시각 정렬 집합(멤버 `{cohort_id}:{student_id}`, 1분 작업이 쓴다).
- `oz:attendance:lock:{cohort_id}:{student_id}`: 수강생 잠금 10초. 잡지 못하면 잠깐 기다린다.
"""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from typing import Any

from redis.asyncio import Redis

from app.contexts.attendance.domain.enums import BreakKind
from app.contexts.attendance.domain.state import OpenInterval, SlackRef, StudentDayState
from app.contexts.attendance.domain.zep_ingest import StoredState
from app.shared.errors import ServiceUnavailableError

STATE_TTL_SECONDS = 2 * 24 * 60 * 60
LOCK_TTL_MS = 10_000
LOCK_WAIT_SECONDS = 5.0
LOCK_RETRY_SECONDS = 0.05
DUE_KEY = "oz:attendance:due"


def state_key(cohort_id: uuid.UUID, student_id: uuid.UUID) -> str:
    return f"oz:attendance:student:{cohort_id}:{student_id}"


def due_member(cohort_id: uuid.UUID, student_id: uuid.UUID) -> str:
    return f"{cohort_id}:{student_id}"


# ---------------------------------------------------------------- JSON
def _time(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _parse_time(value: Any) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def _ref(value: SlackRef | None) -> dict[str, str] | None:
    return {"ts": value.ts, "text": value.text} if value is not None else None


def _parse_ref(value: Any) -> SlackRef | None:
    return SlackRef(ts=value["ts"], text=value["text"]) if value else None


def _interval(value: OpenInterval | None) -> dict[str, Any] | None:
    if value is None:
        return None
    return {
        "kind": value.kind.value,
        "since": value.since.isoformat(),
        "start": _ref(value.start),
        "break_id": str(value.break_id) if value.break_id else None,
        "over_limit_seq": value.over_limit_seq,
        "over_daily": value.over_daily,
        "written_minutes": value.written_minutes,
    }


def _parse_interval(value: Any) -> OpenInterval | None:
    if not value:
        return None
    since = _parse_time(value["since"])
    if since is None:
        raise ValueError("구간 시작 시각이 없습니다.")
    return OpenInterval(
        kind=BreakKind(value["kind"]),
        since=since,
        start=_parse_ref(value["start"]),
        break_id=uuid.UUID(value["break_id"]) if value["break_id"] else None,
        over_limit_seq=value["over_limit_seq"],
        over_daily=value["over_daily"],
        written_minutes=value["written_minutes"],
    )


def dump_state(stored: StoredState) -> str:
    s = stored.state
    return json.dumps(
        {
            "activated_at": _time(stored.activated_at),
            "day": s.day.isoformat(),
            "known": s.known,
            "online": s.online,
            "camera_on": s.camera_on,
            "zep_entered_at": _time(s.zep_entered_at),
            "ready_at": _time(s.ready_at),
            "break_total": s.break_total.total_seconds(),
            "handled_break": s.handled_break.total_seconds(),
            "month_over_count": s.month_over_count,
            "daily_exceeded": s.daily_exceeded,
            "open_break": _interval(s.open_break),
            "open_exit": _interval(s.open_exit),
            "ended": s.ended,
            "last_event_at": _time(s.last_event_at),
        },
        ensure_ascii=False,
    )


def load_state(raw: str | bytes) -> StoredState:
    v = json.loads(raw)
    state = StudentDayState(
        day=date.fromisoformat(v["day"]),
        known=v["known"],
        online=v["online"],
        camera_on=v["camera_on"],
        zep_entered_at=_parse_time(v["zep_entered_at"]),
        ready_at=_parse_time(v["ready_at"]),
        break_total=timedelta(seconds=v["break_total"]),
        handled_break=timedelta(seconds=v["handled_break"]),
        month_over_count=v["month_over_count"],
        daily_exceeded=v["daily_exceeded"],
        open_break=_parse_interval(v["open_break"]),
        open_exit=_parse_interval(v["open_exit"]),
        ended=v["ended"],
        last_event_at=_parse_time(v["last_event_at"]),
    )
    return StoredState(state=state, activated_at=_parse_time(v["activated_at"]))


# ---------------------------------------------------------------- 저장소
class RedisZepStateStore:
    def __init__(self, redis: "Redis") -> None:
        self._redis = redis

    async def load(self, cohort_id: uuid.UUID, student_id: uuid.UUID) -> StoredState | None:
        raw = await self._redis.get(state_key(cohort_id, student_id))
        if raw is None:
            return None
        try:
            return load_state(raw)
        except (ValueError, KeyError, TypeError):  # 형식이 바뀐 옛 값은 없는 것으로 본다
            return None

    async def store(
        self,
        cohort_id: uuid.UUID,
        student_id: uuid.UUID,
        stored: StoredState,
        due: datetime | None,
    ) -> None:
        member = due_member(cohort_id, student_id)
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.set(state_key(cohort_id, student_id), dump_state(stored), ex=STATE_TTL_SECONDS)
            if due is None:
                pipe.zrem(DUE_KEY, member)
            else:
                pipe.zadd(DUE_KEY, {member: due.timestamp()})
            await pipe.execute()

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
