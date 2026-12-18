"""디스코드 봇 작업 실행 (decisions G3·G15·G16, 얇은 래퍼).

- `discord.run_execution(execution_id)`: 수동 실행·즉시 발송·정기 실행이 만든 실행을
  `ExecutionWorker`로 처리한다. 실행기: 예약 메시지·역할부여(기수 대상 DB-11a, 수료생 서버 DB-11b).
- `discord.schedule` (1분마다, Redis 잠금으로 하나만): 정기 실행 만들기·자동 끄기·멈춘 실행
  다시 보내기·만료(`DiscordScheduler`, G17). 시도마다 `oz:discord:scheduler:heartbeat`를 남긴다.
- `discord.cleanup` (매일 04:40 KST): 끝난 실행 이력 180일 지난 것 삭제.
- `discord.apply_guild_template(application_id, reason)`: 서버 템플릿 적용(DB-9c). 멈춘 적용은
  `discord.schedule`이 10분 뒤 FAILED로 정리한다.

이 모듈은 composition root라 여러 컨텍스트의 infrastructure를 직접 조립한다.
"""

import json
import logging
import uuid
from typing import Any

import httpx

from app.composition.discord_message_context import DiscordMessageContextComposer
from app.composition.discord_role_roster import DiscordGraduateRoster, DiscordRoleRoster
from app.composition.discord_task_cohorts import DiscordTaskCohortsComposer
from app.contexts.discord.application.alumni_role_runner import AlumniRoleAutomationRunner
from app.contexts.discord.application.execution_worker import (
    ExecutionWorker,
    RunInput,
    Runner,
)
from app.contexts.discord.application.executions import RUNNABLE, ExecutionPublisher
from app.contexts.discord.application.guild_template_apply import TemplateApplicationWorker
from app.contexts.discord.application.reservation_runner import ReservationMessageRunner
from app.contexts.discord.application.role_automation_runner import RoleAutomationRunner
from app.contexts.discord.application.scheduler import DiscordScheduler
from app.contexts.discord.domain.enums import (
    BotTaskType,
    DiscordGuildType,
    ExecutionFailureReason,
)
from app.contexts.discord.domain.guild_template_applications import STALE_AFTER
from app.contexts.discord.domain.run import Checkpoint, ProgressReporter, RunnerError
from app.contexts.discord.infrastructure.cache import RedisResourceCache
from app.contexts.discord.infrastructure.discord_gateway import RestGuildGateway
from app.contexts.discord.infrastructure.executions import TortoiseExecutionRepository
from app.contexts.discord.infrastructure.guild_template_applications import (
    TortoiseTemplateApplicationRepository,
)
from app.contexts.discord.infrastructure.repositories import TortoiseConnectedGuildRepository
from app.contexts.discord.infrastructure.run_state import RedisCheckpoint, RedisLock
from app.contexts.discord.infrastructure.tasks import (
    TortoiseBotTaskRepository,
    TortoiseTaskTargetRepository,
)
from app.core.clock import SystemClock
from app.core.config import get_settings
from app.core.integration_status import with_activity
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
@with_activity("봇 작업 실행 · 디스코드 관리")
async def run_execution(execution_id: str) -> None:
    settings = get_settings()
    redis = create_redis(settings.redis_url)
    async with httpx.AsyncClient() as http:
        try:
            setup = build_discord(settings, http)
            gateway = RestGuildGateway(setup.client) if setup.client else None
            clock = SystemClock()
            reservation: Runner = ReservationMessageRunner(gateway) if gateway else _NotConfigured()
            roles: Runner = (
                RoleAutomationRunner(
                    gateway,
                    gateway,
                    DiscordRoleRoster(token=settings.airtable_token.get_secret_value()),
                    now=clock.now,
                )
                if gateway
                else _NotConfigured()
            )
            alumni: Runner = (
                AlumniRoleAutomationRunner(gateway, gateway, DiscordGraduateRoster(), now=clock.now)
                if gateway
                else _NotConfigured()
            )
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
                runners={
                    (BotTaskType.RESERVATION_MESSAGE, DiscordGuildType.COHORT): reservation,
                    (BotTaskType.ROLE_AUTOMATION, DiscordGuildType.COHORT): roles,
                    (BotTaskType.ROLE_AUTOMATION, DiscordGuildType.ALUMNI): alumni,
                },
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


@broker.task(task_name="discord.apply_guild_template")
@with_activity("서버 템플릿 적용 · 디스코드 관리")
async def apply_guild_template(application_id: str, reason: str) -> None:
    settings = get_settings()
    redis = create_redis(settings.redis_url)
    async with httpx.AsyncClient() as http:
        try:
            setup = build_discord(settings, http)
            worker = TemplateApplicationWorker(
                applications=TortoiseTemplateApplicationRepository(),
                discord=RestGuildGateway(setup.client) if setup.client else None,
                cache=RedisResourceCache(redis),
                now=SystemClock().now,
            )
            await worker.run(uuid.UUID(application_id), reason=reason)
        finally:
            await redis.aclose()


class TaskiqTemplateApplicationDispatcher:
    """서버 템플릿 적용을 워커로 보낸다 (API → taskiq). app.main이 app.state에 연결한다."""

    async def dispatch(self, application_id: uuid.UUID, *, reason: str) -> None:
        await apply_guild_template.kiq(str(application_id), reason)


EVERY_MINUTE = {"cron": "* * * * *"}
DAILY_0440_KST = {"cron": "40 4 * * *", "cron_offset": "Asia/Seoul"}
HEARTBEAT_KEY = "oz:discord:scheduler:heartbeat"
HEARTBEAT_TTL_SECONDS = 24 * 60 * 60
SCHEDULER_LOCK = "scheduler"


def _scheduler() -> DiscordScheduler:
    executions = TortoiseExecutionRepository()
    return DiscordScheduler(
        tasks=TortoiseBotTaskRepository(),
        targets=TortoiseTaskTargetRepository(),
        executions=executions,
        retry=executions,
        cohorts=DiscordTaskCohortsComposer(),
        contexts=DiscordMessageContextComposer(),
        dispatcher=ExecutionPublisher(executions, TaskiqExecutionDispatcher()),
        runnable=RUNNABLE,
    )


@broker.task(task_name="discord.schedule", schedule=[EVERY_MINUTE])
async def schedule() -> None:
    redis = create_redis(get_settings().redis_url)
    lock = RedisLock(redis, SCHEDULER_LOCK, lease_ms=2 * 60 * 1000)
    try:
        if not await lock.acquire():
            return  # 앞 주기가 아직 돈다
        now = SystemClock().now()
        failed = False
        try:
            result = await _scheduler().run_once(now)
            if result.changed:
                logger.info("디스코드 스케줄러 - %s", result)
            stale = await TortoiseTemplateApplicationRepository().fail_stale(
                now - STALE_AFTER, now=now
            )
            if stale:
                logger.info("멈춘 서버 템플릿 적용 정리 - %s건", stale)
        except Exception:
            logger.exception("디스코드 스케줄러 실행 실패")
            failed = True
        await _heartbeat(redis, now=now, failed=failed)
    finally:
        await lock.release()
        await redis.aclose()


async def _heartbeat(redis: Any, *, now: Any, failed: bool) -> None:
    """서비스 운영 대시보드용: 마지막 시도 시각과 마지막 실패 시각 (원본 scheduler:heartbeat)."""
    previous = await redis.get(HEARTBEAT_KEY)
    last_error = json.loads(previous).get("last_error_at") if previous else None
    payload = {
        "last_run_at": now.isoformat(),
        "interval_seconds": 60,
        "last_error_at": now.isoformat() if failed else last_error,
    }
    await redis.set(HEARTBEAT_KEY, json.dumps(payload), ex=HEARTBEAT_TTL_SECONDS)


@broker.task(task_name="discord.cleanup", schedule=[DAILY_0440_KST])
async def cleanup() -> None:
    deleted = await _scheduler().cleanup(SystemClock().now())
    logger.info("디스코드 실행 이력 정리 - %s건 삭제", deleted)
