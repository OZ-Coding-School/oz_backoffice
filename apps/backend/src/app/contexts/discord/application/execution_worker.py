"""워커 실행 틀 (decisions G3·G15·G16, 계획 DB-7b, 원본 봇 execution_consumer).

`discord.run_execution(execution_id)`가 부른다.
1. 대기(PENDING): 정기 실행이 예정 시각 30분을 넘겼으면 FAILED `EXPIRED_LATE_PICKUP`.
   역할부여는 전체 1건씩 잠금을 잡고(G15), 차례를 30분 넘게 못 받으면 만료(G16).
   그다음 조건부로 IN_PROGRESS(겹친 취소·중복 전달은 여기서 걸러진다).
   진행 중(IN_PROGRESS)으로 다시 온 실행은 멈춘 실행을 스케줄러가 다시 보낸 것이라(DB-8)
   체크포인트에서 이어서 실행한다. 그 밖의 상태는 건너뛴다.
2. 실행 중에는 1분마다 `progress.updated_at`을 갱신하고 잠금을 연장한다(멈춤 판단·잠금 유지).
3. COMPLETED(결과) 또는 FAILED(실패 사유 코드) → 체크포인트 삭제.
"""

import asyncio
import contextlib
import logging
import uuid
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from app.contexts.discord.application.bot_tasks import TaskCohort, TaskCohorts
from app.contexts.discord.domain.enums import (
    BotTaskExecutionBy,
    BotTaskType,
    DiscordGuildType,
    ExecutionFailureReason,
    ExecutionStatus,
)
from app.contexts.discord.domain.executions import EXPIRE_AFTER, Execution, ExecutionRepository
from app.contexts.discord.domain.guilds import ConnectedGuildRepository
from app.contexts.discord.domain.run import (
    Checkpoint,
    ProgressReporter,
    RunnerError,
    failure_reason_of,
)
from app.contexts.discord.domain.tasks import (
    BotTask,
    BotTaskRepository,
    TaskTarget,
    TaskTargetRepository,
)

logger = logging.getLogger(__name__)

HEARTBEAT_SECONDS = 60
LOCK_POLL_SECONDS = 2.0
ROLE_LOCK = "role_automation"


@dataclass(frozen=True, slots=True)
class RunInput:
    execution: Execution
    task: BotTask
    target: TaskTarget | None  # 기수 대상 실행
    cohort: TaskCohort | None
    guild_id: str | None  # 서버 대상 실행의 디스코드 서버 ID


class Runner(Protocol):
    async def __call__(self, run: RunInput, checkpoint: Checkpoint) -> dict[str, Any]: ...


class Lock(Protocol):
    async def acquire(self) -> bool: ...
    async def extend(self) -> None: ...
    async def release(self) -> None: ...


class ExecutionProgress(Protocol):
    async def set_progress(self, execution_id: uuid.UUID, progress: dict[str, Any]) -> bool:
        """진행 중일 때만 진행 단계를 남긴다."""
        ...


CheckpointFactory = Callable[[uuid.UUID, int, ProgressReporter], Checkpoint]
Sleep = Callable[[float], Awaitable[None]]


class ExecutionWorker:
    def __init__(
        self,
        *,
        executions: ExecutionRepository,
        progress: ExecutionProgress,
        tasks: BotTaskRepository,
        targets: TaskTargetRepository,
        cohorts: TaskCohorts,
        guilds: ConnectedGuildRepository,
        runners: Mapping[tuple[BotTaskType, DiscordGuildType], Runner],
        checkpoints: CheckpointFactory,
        lock: Callable[[str], Lock],
        now: Callable[[], datetime],
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        self._executions = executions
        self._progress = progress
        self._tasks = tasks
        self._targets = targets
        self._cohorts = cohorts
        self._guilds = guilds
        self._runners = runners
        self._checkpoints = checkpoints
        self._lock = lock
        self._now = now
        self._sleep = sleep

    async def run(self, execution_id: uuid.UUID) -> None:
        execution = await self._executions.get(execution_id)
        if execution is None:
            return
        if execution.status not in (ExecutionStatus.PENDING, ExecutionStatus.IN_PROGRESS):
            logger.info(
                "대기·진행 중이 아닌 실행이라 건너뜁니다 - %s %s", execution.id, execution.status
            )
            return
        task = await self._tasks.get(execution.bot_task_id)
        if task is None:
            return
        pending = execution.status is ExecutionStatus.PENDING
        if pending and _expired(execution, self._now()):
            await self._fail_pending(
                execution,
                ExecutionFailureReason.EXPIRED_LATE_PICKUP,
                f"만료: 예정 시각({execution.scheduled_at})이 30분 넘게 지나 실행하지 않았습니다.",
            )
            return
        runner = self._runners.get((task.task_type, task.target_type))
        if runner is None:
            await self._finish_unsupported(execution)
            return
        lock = self._lock(ROLE_LOCK) if task.task_type is BotTaskType.ROLE_AUTOMATION else None
        if lock is not None and not await self._wait_lock(execution, lock):
            return
        try:
            if pending and not await self._start(execution):
                return
            await self._execute(execution, task, runner, lock)
        finally:
            if lock is not None:
                await lock.release()

    # ------------------------------------------------------------------ 단계
    async def _wait_lock(self, execution: Execution, lock: Lock) -> bool:
        """역할부여는 전체 1건씩 (G15). 차례를 30분 넘게 못 받으면 만료 (G16)."""
        base = execution.scheduled_at or execution.created_at or self._now()
        while not await lock.acquire():
            if self._now() >= base + EXPIRE_AFTER:
                await self._fail_pending(
                    execution,
                    ExecutionFailureReason.EXPIRED_LATE_PICKUP,
                    "만료: 앞선 역할부여 실행이 끝나지 않아 30분 안에 시작하지 못했습니다.",
                )
                return False
            current = await self._executions.get(execution.id)
            if current is None or current.status not in (
                ExecutionStatus.PENDING,
                ExecutionStatus.IN_PROGRESS,
            ):
                return False  # 기다리는 동안 취소됨
            await self._sleep(LOCK_POLL_SECONDS)
        return True

    async def _start(self, execution: Execution) -> bool:
        now = self._now()
        started = await self._executions.transition(
            execution.id,
            from_status=ExecutionStatus.PENDING,
            status=ExecutionStatus.IN_PROGRESS,
            started_at=now,
            progress={"stage": "STARTED", "done": None, "total": None, "updated_at": _iso(now)},
            updated_at=now,
        )
        if not started:
            logger.info("시작할 수 없는 상태라 건너뜁니다 - %s", execution.id)
        return started

    async def _execute(
        self, execution: Execution, task: BotTask, runner: Runner, lock: Lock | None
    ) -> None:
        progress = _ProgressWriter(self._progress, execution.id, self._now)
        reporter = ProgressReporter(progress.report)
        checkpoint = self._checkpoints(execution.id, execution.attempt, reporter)
        if not checkpoint.resumed:
            await checkpoint.delete()  # 같은 실행의 오래된 기록이 있으면 처음부터
        heartbeat = asyncio.create_task(self._heartbeat(progress, lock))
        try:
            run = await self._input(execution, task)
            result = await runner(run, checkpoint)
        except Exception as e:
            if not isinstance(e, RunnerError):
                logger.exception("디스코드 실행 중 예외 - %s", execution.id)
            await self._finish(
                execution,
                ExecutionStatus.FAILED,
                failure_reason=failure_reason_of(e),
                error_message=str(e) if isinstance(e, RunnerError) else f"실행 중 예외: {e!r}",
            )
        else:
            merged = {**(execution.result or {}), **result}
            if checkpoint.resumed:
                merged["resumed"] = True
            await self._finish(execution, ExecutionStatus.COMPLETED, result=merged)
        finally:
            heartbeat.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await heartbeat
            with contextlib.suppress(Exception):
                await checkpoint.delete()

    async def _input(self, execution: Execution, task: BotTask) -> RunInput:
        target = cohort = None
        guild_id = None
        if execution.cohort_id is not None:
            target = await self._targets.get(task.id or 0, execution.cohort_id)
            cohort = (await self._cohorts.get_many([execution.cohort_id])).get(execution.cohort_id)
        elif task.guild_id is not None:
            guilds = await self._guilds.list_by_ids([task.guild_id])
            guild_id = guilds[0].discord_guild_id if guilds else None
        return RunInput(execution, task, target, cohort, guild_id)

    async def _heartbeat(self, progress: "_ProgressWriter", lock: Lock | None) -> None:
        while True:
            await self._sleep(HEARTBEAT_SECONDS)
            if lock is not None:
                await lock.extend()
            await progress.touch()

    async def _finish(self, execution: Execution, status: ExecutionStatus, **fields: Any) -> None:
        now = self._now()
        done = await self._executions.transition(
            execution.id,
            from_status=ExecutionStatus.IN_PROGRESS,
            status=status,
            finished_at=now,
            updated_at=now,
            **fields,
        )
        if not done:
            logger.warning(
                "실행 상태가 이미 바뀌어 %s 기록을 건너뜁니다 - %s", status, execution.id
            )

    async def _fail_pending(
        self, execution: Execution, reason: ExecutionFailureReason, message: str
    ) -> None:
        now = self._now()
        await self._executions.transition(
            execution.id,
            from_status=execution.status,
            status=ExecutionStatus.FAILED,
            failure_reason=reason,
            error_message=message,
            finished_at=now,
            updated_at=now,
        )

    async def _finish_unsupported(self, execution: Execution) -> None:
        await self._fail_pending(
            execution,
            ExecutionFailureReason.UNSUPPORTED_TASK_TYPE,
            "아직 실행기가 없는 작업입니다.",
        )


class _ProgressWriter:
    """진행 단계를 실행 이력에 남긴다. 마지막 값을 들고 있다가 잠금 안에서 순서대로 쓰므로
    1분마다의 갱신(touch)이 더 새로운 단계를 덮어쓰지 않는다."""

    def __init__(
        self, store: ExecutionProgress, execution_id: uuid.UUID, now: Callable[[], datetime]
    ) -> None:
        self._store = store
        self._id = execution_id
        self._now = now
        self._lock = asyncio.Lock()
        self._state: dict[str, Any] = {"stage": "STARTED", "done": None, "total": None}

    async def report(self, stage: str, done: int | None, total: int | None) -> None:
        async with self._lock:
            self._state = {"stage": stage, "done": done, "total": total}
            await self._write()

    async def touch(self) -> None:
        async with self._lock:
            await self._write()

    async def _write(self) -> None:
        await self._store.set_progress(self._id, {**self._state, "updated_at": _iso(self._now())})


def _expired(execution: Execution, now: datetime) -> bool:
    """정기 실행만: 예정 시각 30분이 지나면 실행하지 않는다 (밀린 실행을 몰아서 하지 않음)."""
    return (
        execution.execution_by is BotTaskExecutionBy.AUTO
        and execution.scheduled_at is not None
        and now >= execution.scheduled_at + EXPIRE_AFTER
    )


def _iso(at: datetime) -> str:
    return at.isoformat()
