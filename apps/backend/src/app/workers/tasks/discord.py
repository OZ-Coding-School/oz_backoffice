"""디스코드 봇 작업 실행 (decisions G3·G15·G16, 얇은 래퍼).

- `discord.run_execution(execution_id)`: 수동 실행·즉시 발송·정기 실행이 만든 실행을
  `ExecutionWorker`로 처리한다. 실행기: 예약 메시지(기수 대상). 역할부여는 DB-11.

이 모듈은 composition root라 여러 컨텍스트의 infrastructure를 직접 조립한다.
"""

import logging
import uuid
from typing import Any

import httpx

from app.composition.discord_task_cohorts import DiscordTaskCohortsComposer
from app.contexts.discord.application.execution_worker import (
    ExecutionWorker,
    RunInput,
    Runner,
)
from app.contexts.discord.application.reservation_runner import ReservationMessageRunner
from app.contexts.discord.domain.enums import (
    BotTaskType,
    DiscordGuildType,
    ExecutionFailureReason,
)
from app.contexts.discord.domain.run import Checkpoint, ProgressReporter, RunnerError
from app.contexts.discord.infrastructure.discord_gateway import RestGuildGateway
from app.contexts.discord.infrastructure.executions import TortoiseExecutionRepository
from app.contexts.discord.infrastructure.repositories import TortoiseConnectedGuildRepository
from app.contexts.discord.infrastructure.run_state import RedisCheckpoint, RedisLock
from app.contexts.discord.infrastructure.tasks import (
    TortoiseBotTaskRepository,
    TortoiseTaskTargetRepository,
)
from app.core.clock import SystemClock
from app.core.config import get_settings
from app.core.messaging import build_discord
from app.core.redis import create_redis
from app.workers.broker import broker

logger = logging.getLogger(__name__)


class _NotConfigured:
    """봇 토큰이 없으면 실행하지 않고 실패로 남긴다."""

    async def __call__(self, run: RunInput, checkpoint: Checkpoint) -> dict[str, Any]:
        raise RunnerError(
            "Discord 봇 토큰이 설정되지 않아 실행하지 않았습니다.",
            reason=ExecutionFailureReason.DISCORD_API_ERROR,
        )


@broker.task(task_name="discord.run_execution")
async def run_execution(execution_id: str) -> None:
    settings = get_settings()
    redis = create_redis(settings.redis_url)
    async with httpx.AsyncClient() as http:
        try:
            setup = build_discord(settings, http)
            gateway = RestGuildGateway(setup.client) if setup.client else None
            reservation: Runner = ReservationMessageRunner(gateway) if gateway else _NotConfigured()
            clock = SystemClock()
            executions = TortoiseExecutionRepository()

            def checkpoint(eid: uuid.UUID, attempt: int, progress: ProgressReporter) -> Checkpoint:
                return RedisCheckpoint(redis, eid, attempt=attempt, progress=progress)

            worker = ExecutionWorker(
                executions=executions,
                progress=executions,
                tasks=TortoiseBotTaskRepository(),
                targets=TortoiseTaskTargetRepository(),
                cohorts=DiscordTaskCohortsComposer(),
                guilds=TortoiseConnectedGuildRepository(),
                runners={(BotTaskType.RESERVATION_MESSAGE, DiscordGuildType.COHORT): reservation},
                checkpoints=checkpoint,
                lock=lambda name: RedisLock(redis, name),
                now=clock.now,
            )
            await worker.run(uuid.UUID(execution_id))
        finally:
            await redis.aclose()


class TaskiqExecutionDispatcher:
    """실행을 워커로 보낸다 (API → taskiq). app.main이 app.state에 연결한다."""

    async def dispatch(self, execution_id: uuid.UUID) -> None:
        await run_execution.kiq(str(execution_id))
