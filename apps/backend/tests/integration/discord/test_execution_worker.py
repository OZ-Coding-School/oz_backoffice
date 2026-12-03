"""워커 실행 틀 (DB-7b, decisions G3·G15·G16).

상태 전이·만료·실패 사유·이어서 실행·역할부여 잠금.
"""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fakeredis import FakeAsyncRedis

from app.composition.discord_task_cohorts import DiscordTaskCohortsComposer
from app.contexts.discord.application.execution_worker import ExecutionWorker, RunInput, Runner
from app.contexts.discord.domain.enums import (
    BotTaskExecutionBy,
    BotTaskScheduleType,
    BotTaskType,
    DiscordGuildType,
    ExecutionFailureReason,
    ExecutionStatus,
)
from app.contexts.discord.domain.guilds import DiscordCallError
from app.contexts.discord.domain.run import Checkpoint, ProgressReporter, RunnerError
from app.contexts.discord.infrastructure.executions import TortoiseExecutionRepository
from app.contexts.discord.infrastructure.models import (
    DiscordBotExecutionModel,
    DiscordBotTaskModel,
    DiscordTaskTargetModel,
)
from app.contexts.discord.infrastructure.repositories import TortoiseConnectedGuildRepository
from app.contexts.discord.infrastructure.run_state import RedisCheckpoint, RedisLock
from app.contexts.discord.infrastructure.tasks import (
    TortoiseBotTaskRepository,
    TortoiseTaskTargetRepository,
)
from tests.factories.academy import create_cohort

pytestmark = pytest.mark.integration

NOW = datetime(2026, 11, 6, 1, 0, tzinfo=UTC)
MESSAGE = (BotTaskType.RESERVATION_MESSAGE, DiscordGuildType.COHORT)
ROLE = (BotTaskType.ROLE_AUTOMATION, DiscordGuildType.COHORT)


class Clock:
    def __init__(self) -> None:
        self.at = NOW

    def now(self) -> datetime:
        return self.at


def _worker(
    redis: FakeAsyncRedis, runners: dict[Any, Runner], clock: Clock, sleeps: list[float]
) -> ExecutionWorker:
    executions = TortoiseExecutionRepository()

    async def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        clock.at += timedelta(seconds=seconds)
        if len(sleeps) > 2000:
            raise RuntimeError("멈추지 않음")

    def checkpoint(eid: uuid.UUID, attempt: int, progress: ProgressReporter) -> Checkpoint:
        return RedisCheckpoint(redis, eid, attempt=attempt, progress=progress)

    return ExecutionWorker(
        executions=executions,
        progress=executions,
        tasks=TortoiseBotTaskRepository(),
        targets=TortoiseTaskTargetRepository(),
        cohorts=DiscordTaskCohortsComposer(),
        guilds=TortoiseConnectedGuildRepository(),
        runners=runners,
        checkpoints=checkpoint,
        lock=lambda name: RedisLock(redis, name),
        now=clock.now,
        sleep=sleep,
    )


async def _execution(
    task_type: BotTaskType = BotTaskType.RESERVATION_MESSAGE, **fields: Any
) -> uuid.UUID:
    cohort = await create_cohort()
    values: dict[str, Any] = {
        "name": "작업",
        "task_type": task_type,
        "schedule_type": BotTaskScheduleType.CRON,
        "cron_expression": "0 * * * *",
    }
    if task_type is BotTaskType.RESERVATION_MESSAGE:
        values |= {
            "message_body": "본문",
            "target_channel_name": "공지",
            "send_stages": ["IN_PROGRESS"],
        }
    task = await DiscordBotTaskModel.create(**values)
    target = await DiscordTaskTargetModel.create(bot_task=task, cohort_id=cohort.id)
    row = await DiscordBotExecutionModel.create(
        bot_task=task, target=target, cohort_id=cohort.id, message_body="본문", **fields
    )
    return row.id


async def _row(execution_id: uuid.UUID) -> DiscordBotExecutionModel:
    return await DiscordBotExecutionModel.get(id=execution_id)


async def test_completes_with_result_and_progress(fake_redis: FakeAsyncRedis) -> None:
    seen: list[RunInput] = []

    async def runner(run: RunInput, checkpoint: Checkpoint) -> dict[str, Any]:
        seen.append(run)
        await checkpoint.progress.stage("SENDING")
        await checkpoint.set("message_id", "1")
        return {"message_id": "1"}

    execution_id = await _execution(result={"mention_user_ids": ["9"]})
    await _worker(fake_redis, {MESSAGE: runner}, Clock(), []).run(execution_id)
    row = await _row(execution_id)
    assert (row.status, row.started_at) == (ExecutionStatus.COMPLETED, NOW)
    assert row.finished_at is not None
    assert row.result == {"mention_user_ids": ["9"], "message_id": "1"}
    assert row.progress is not None
    assert row.progress["stage"] == "SENDING"
    assert seen[0].cohort is not None
    assert seen[0].target is not None
    assert await fake_redis.keys("oz:discord:checkpoint:*") == []  # 끝나면 기록 삭제


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (
            RunnerError("서버 없음", reason=ExecutionFailureReason.GUILD_NOT_LINKED),
            "GUILD_NOT_LINKED",
        ),
        (DiscordCallError(403), "DISCORD_FORBIDDEN"),
        (DiscordCallError(502), "DISCORD_API_ERROR"),
        (ValueError("버그"), "UNEXPECTED_ERROR"),
    ],
)
async def test_failure_reasons(fake_redis: FakeAsyncRedis, error: Exception, reason: str) -> None:
    async def runner(run: RunInput, checkpoint: Checkpoint) -> dict[str, Any]:
        raise error

    execution_id = await _execution()
    await _worker(fake_redis, {MESSAGE: runner}, Clock(), []).run(execution_id)
    row = await _row(execution_id)
    assert (row.status, row.failure_reason) == (ExecutionStatus.FAILED, reason)
    assert row.error_message


async def test_expired_unsupported_and_skipped(fake_redis: FakeAsyncRedis) -> None:
    calls: list[str] = []

    async def runner(run: RunInput, checkpoint: Checkpoint) -> dict[str, Any]:
        calls.append("run")
        return {}

    late = await _execution(scheduled_at=NOW - timedelta(minutes=31))
    manual = await _execution(
        scheduled_at=NOW - timedelta(hours=1), execution_by=BotTaskExecutionBy.USER
    )
    canceled = await _execution(status=ExecutionStatus.CANCELED)
    unsupported = await _execution(task_type=BotTaskType.ROLE_AUTOMATION)
    worker = _worker(fake_redis, {MESSAGE: runner}, Clock(), [])
    for execution_id in (late, manual, canceled, unsupported):
        await worker.run(execution_id)
    assert ((await _row(late)).status, (await _row(late)).failure_reason) == (
        ExecutionStatus.FAILED,
        "EXPIRED_LATE_PICKUP",
    )
    assert (await _row(manual)).status == ExecutionStatus.COMPLETED  # 수동 실행은 만료 없음
    assert (await _row(canceled)).status == ExecutionStatus.CANCELED
    assert (await _row(unsupported)).failure_reason == "UNSUPPORTED_TASK_TYPE"
    assert calls == ["run"]


async def test_resumes_in_progress_with_checkpoint(fake_redis: FakeAsyncRedis) -> None:
    """멈춘 실행을 다시 받으면(attempt 2) 이전 기록에서 이어서 실행한다."""

    async def runner(run: RunInput, checkpoint: Checkpoint) -> dict[str, Any]:
        assert checkpoint.resumed
        return {"message_id": await checkpoint.get("message_id")}

    execution_id = await _execution(status=ExecutionStatus.IN_PROGRESS, attempt=2)
    await RedisCheckpoint(fake_redis, execution_id).set("message_id", "555")
    await _worker(fake_redis, {MESSAGE: runner}, Clock(), []).run(execution_id)
    row = await _row(execution_id)
    assert (row.status, row.result) == (
        ExecutionStatus.COMPLETED,
        {"message_id": "555", "resumed": True},
    )


async def test_role_automation_waits_for_lock_then_expires(fake_redis: FakeAsyncRedis) -> None:
    """G15·G16: 역할부여는 전체 1건씩. 앞선 실행이 잠금을 쥐고 있으면 기다리다 30분 넘으면 만료."""

    async def runner(run: RunInput, checkpoint: Checkpoint) -> dict[str, Any]:
        return {}

    held = RedisLock(fake_redis, "role_automation", lease_ms=24 * 60 * 60 * 1000)
    assert await held.acquire()
    execution_id = await _execution(task_type=BotTaskType.ROLE_AUTOMATION, scheduled_at=NOW)
    clock, sleeps = Clock(), list[float]()
    await _worker(fake_redis, {ROLE: runner}, clock, sleeps).run(execution_id)
    row = await _row(execution_id)
    assert (row.status, row.failure_reason) == (ExecutionStatus.FAILED, "EXPIRED_LATE_PICKUP")
    assert "앞선 역할부여" in (row.error_message or "")
    assert sleeps  # 기다렸다

    await held.release()
    second = await _execution(task_type=BotTaskType.ROLE_AUTOMATION, scheduled_at=clock.at)
    await _worker(fake_redis, {ROLE: runner}, clock, []).run(second)
    assert (await _row(second)).status == ExecutionStatus.COMPLETED
    assert await fake_redis.get("oz:discord:lock:role_automation") is None  # 끝나면 푼다


async def test_message_tasks_do_not_take_role_lock(fake_redis: FakeAsyncRedis) -> None:
    async def runner(run: RunInput, checkpoint: Checkpoint) -> dict[str, Any]:
        return {}

    held = RedisLock(fake_redis, "role_automation")
    assert await held.acquire()
    execution_id = await _execution()
    await _worker(fake_redis, {MESSAGE: runner}, Clock(), []).run(execution_id)
    assert (await _row(execution_id)).status == ExecutionStatus.COMPLETED


async def test_checkpoint_and_lock(fake_redis: FakeAsyncRedis) -> None:
    checkpoint = RedisCheckpoint(fake_redis, "e1")
    await checkpoint.set("channel_id", 10)
    await checkpoint.add("granted", "7", "홍길동")
    assert (await checkpoint.get("channel_id"), await checkpoint.members("granted")) == (
        "10",
        {"7": "홍길동"},
    )
    assert 0 < await fake_redis.ttl(checkpoint.key) <= 24 * 60 * 60
    a, b = RedisLock(fake_redis, "x"), RedisLock(fake_redis, "x")
    assert await a.acquire()
    assert not await b.acquire()
    await b.release()  # 남의 잠금은 풀지 않는다
    assert not await b.acquire()
    await a.release()
    assert await b.acquire()
