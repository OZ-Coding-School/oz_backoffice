"""정기 실행 스케줄러 (DB-8, decisions G3·G14·G17). 원본 스케줄러 테스트를 옮겨서."""

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest

from app.composition.discord_message_context import DiscordMessageContextComposer
from app.composition.discord_task_cohorts import DiscordTaskCohortsComposer
from app.contexts.academy.infrastructure.models import CohortModel
from app.contexts.discord.application.executions import ExecutionPublisher
from app.contexts.discord.application.scheduler import DiscordScheduler
from app.contexts.discord.domain.enums import (
    BotTaskExecutionBy,
    BotTaskScheduleType,
    BotTaskType,
    DiscordGuildType,
    ExecutionStatus,
)
from app.contexts.discord.infrastructure.executions import TortoiseExecutionRepository
from app.contexts.discord.infrastructure.models import (
    DiscordBotExecutionModel,
    DiscordBotTaskModel,
    DiscordGuildModel,
    DiscordTaskTargetModel,
)
from app.contexts.discord.infrastructure.tasks import (
    TortoiseBotTaskRepository,
    TortoiseTaskTargetRepository,
)
from tests.factories.academy import create_cohort

pytestmark = pytest.mark.integration

# 2026-11-05(목) 10:00 서울 = 01:00 UTC. 기수 개강 11/1 → 역할부여 과정-기수 단계(14일) 안
NOW = datetime(2026, 11, 5, 1, 0, tzinfo=UTC)
RUNNABLE = {
    (BotTaskType.RESERVATION_MESSAGE, DiscordGuildType.COHORT),
    (BotTaskType.ROLE_AUTOMATION, DiscordGuildType.COHORT),
    (BotTaskType.ROLE_AUTOMATION, DiscordGuildType.ALUMNI),
}


class FakeDispatcher:
    def __init__(self) -> None:
        self.sent: list[uuid.UUID] = []

    async def dispatch(self, execution_id: uuid.UUID) -> None:
        self.sent.append(execution_id)


def _scheduler(dispatcher: FakeDispatcher) -> DiscordScheduler:
    executions = TortoiseExecutionRepository()
    return DiscordScheduler(
        tasks=TortoiseBotTaskRepository(),
        targets=TortoiseTaskTargetRepository(),
        executions=executions,
        retry=executions,
        cohorts=DiscordTaskCohortsComposer(),
        contexts=DiscordMessageContextComposer(),
        dispatcher=ExecutionPublisher(executions, dispatcher),
        runnable=RUNNABLE,
    )


async def _task(**fields: Any) -> DiscordBotTaskModel:
    values: dict[str, Any] = {
        "name": "역할부여",
        "task_type": BotTaskType.ROLE_AUTOMATION,
        "schedule_type": BotTaskScheduleType.CRON,
        "cron_expression": "0 * * * *",
        **fields,
    }
    return await DiscordBotTaskModel.create(**values)


def _cid(target: DiscordTaskTargetModel) -> uuid.UUID:
    return target.cohort_id  # type: ignore[attr-defined, no-any-return]


async def _target(task: DiscordBotTaskModel, **fields: Any) -> DiscordTaskTargetModel:
    cohort = await create_cohort(cohort_number=3)  # 개강 11/1
    return await DiscordTaskTargetModel.create(bot_task=task, cohort_id=cohort.id, **fields)


async def test_role_task_creates_hourly_runs_once_with_nickname_hour() -> None:
    dispatcher = FakeDispatcher()
    task = await _task()
    target = await _target(task)
    off = await _target(task, is_active=False)
    result = await _scheduler(dispatcher).run_once(NOW)
    assert result.created == 1  # 10:00 회차 하나 (09:30 이후 회차만)
    row = await DiscordBotExecutionModel.get(target_id=target.id)
    assert (row.status, row.execution_by, row.scheduled_at) == (
        ExecutionStatus.PENDING,
        BotTaskExecutionBy.AUTO,
        NOW,
    )
    assert row.notify_nickname is True  # 10시 회차
    assert dispatcher.sent == [row.id]
    assert not await DiscordBotExecutionModel.filter(target_id=off.id).exists()

    again = await _scheduler(dispatcher).run_once(NOW + timedelta(minutes=1))
    assert again.created == 0  # 같은 회차는 두 번 만들지 않는다
    later = await _scheduler(dispatcher).run_once(NOW + timedelta(hours=1))
    assert later.created == 1
    eleven = await DiscordBotExecutionModel.get(
        target_id=target.id, scheduled_at=NOW + timedelta(hours=1)
    )
    assert eleven.notify_nickname is False


async def test_out_of_period_and_window() -> None:
    dispatcher = FakeDispatcher()
    task = await _task()
    target = await _target(task)
    await CohortModel.filter(id=_cid(target)).update(
        start_date=date(2026, 9, 1), end_date=date(2027, 2, 28)
    )
    result = await _scheduler(dispatcher).run_once(NOW)
    assert (result.created, result.skipped_out_of_period) == (0, 1)  # 역할부여 기간 지남
    # 스케줄러가 멈췄다 떠도 30분 전 회차까지만 만든다
    once = await _task(
        name="지난 1회",
        schedule_type=BotTaskScheduleType.ONCE,
        cron_expression=None,
        once_scheduled_at=NOW - timedelta(minutes=31),
    )
    await _target(once)
    assert (await _scheduler(dispatcher).run_once(NOW)).created == 0


async def test_message_rendered_and_failed_and_immediate_skipped() -> None:
    dispatcher = FakeDispatcher()
    message = await _task(
        name="공지",
        task_type=BotTaskType.RESERVATION_MESSAGE,
        schedule_type=BotTaskScheduleType.ONCE,
        cron_expression=None,
        once_scheduled_at=NOW,
        message_body="{기수} 공지",
        target_channel_name="공지",
    )
    target = await _target(message)
    too_long = await _task(
        name="긴 공지",
        task_type=BotTaskType.RESERVATION_MESSAGE,
        schedule_type=BotTaskScheduleType.ONCE,
        cron_expression=None,
        once_scheduled_at=NOW,
        message_body="가" * 1995 + "{과정명}",
        target_channel_name="공지",
    )
    long_target = await _target(too_long)
    immediate = await _task(
        name="즉시",
        task_type=BotTaskType.RESERVATION_MESSAGE,
        schedule_type=BotTaskScheduleType.ONCE,
        cron_expression=None,
        once_scheduled_at=NOW,
        message_body="즉시",
        target_channel_name="공지",
        send_immediately=True,
    )
    await _target(immediate)
    result = await _scheduler(dispatcher).run_once(NOW)
    assert (result.created, result.render_failed) == (2, 1)
    sent = await DiscordBotExecutionModel.get(target_id=target.id)
    assert (sent.status, sent.message_body) == (ExecutionStatus.PENDING, "3기 공지")
    failed = await DiscordBotExecutionModel.get(target_id=long_target.id)
    assert (failed.status, failed.failure_reason) == (ExecutionStatus.FAILED, "MESSAGE_TOO_LONG")
    assert dispatcher.sent == [sent.id]


async def test_guild_task_runs_without_target() -> None:
    dispatcher = FakeDispatcher()
    guild = await DiscordGuildModel.create(discord_guild_id="3", guild_type=DiscordGuildType.ALUMNI)
    on = await _task(name="수료생", target_type=DiscordGuildType.ALUMNI, guild_id=guild.id)
    guild2 = await DiscordGuildModel.create(
        discord_guild_id="4", guild_type=DiscordGuildType.ALUMNI
    )
    await _task(
        name="꺼짐",
        target_type=DiscordGuildType.ALUMNI,
        guild_id=guild2.id,
        guild_target_active=False,
    )
    result = await _scheduler(dispatcher).run_once(NOW)
    assert result.created == 1
    row = await DiscordBotExecutionModel.get(bot_task_id=on.id)
    assert (row.target_id, row.cohort_id, row.notify_nickname) == (None, None, True)  # type: ignore[attr-defined]
    assert (await _scheduler(dispatcher).run_once(NOW)).created == 0  # 서버 대상도 회차당 하나


async def test_deactivates_finished_message_targets_not_role() -> None:
    dispatcher = FakeDispatcher()
    message = await _task(
        name="지난 공지",
        task_type=BotTaskType.RESERVATION_MESSAGE,
        schedule_type=BotTaskScheduleType.ONCE,
        cron_expression=None,
        once_scheduled_at=NOW - timedelta(hours=2),
        message_body="공지",
        target_channel_name="공지",
    )
    target = await _target(message)
    await DiscordBotExecutionModel.create(
        bot_task=message,
        target=target,
        cohort_id=_cid(target),
        status=ExecutionStatus.COMPLETED,
    )
    role = await _task(name="지난 역할부여")
    role_target = await _target(role)
    await CohortModel.filter(id=_cid(role_target)).update(
        start_date=date(2026, 9, 1), end_date=date(2026, 10, 1)
    )
    result = await _scheduler(dispatcher).run_once(NOW)
    assert (result.deactivated_targets, result.deactivated_tasks) == (1, 1)
    assert not (await DiscordTaskTargetModel.get(id=target.id)).is_active
    assert not (await DiscordBotTaskModel.get(id=message.id)).is_active
    assert (await DiscordBotTaskModel.get(id=role.id)).is_active  # 역할부여는 끄지 않는다


async def _running(task: DiscordBotTaskModel, **fields: Any) -> DiscordBotExecutionModel:
    target = await _target(task)
    return await DiscordBotExecutionModel.create(
        bot_task=task,
        target=target,
        cohort_id=_cid(target),
        status=ExecutionStatus.IN_PROGRESS,
        **fields,
    )


async def test_recovers_stale_and_times_out_and_expires_pending() -> None:
    dispatcher = FakeDispatcher()
    task = await _task(is_active=False)  # 실행 만들기와 섞이지 않게
    stale = await _running(
        task,
        started_at=NOW - timedelta(minutes=30),
        progress={"stage": "SENDING", "updated_at": (NOW - timedelta(minutes=11)).isoformat()},
    )
    twice = await _running(task, started_at=NOW - timedelta(minutes=30), attempt=2)
    fresh = await _running(
        task,
        started_at=NOW - timedelta(minutes=30),
        progress={"stage": "SENDING", "updated_at": (NOW - timedelta(minutes=9)).isoformat()},
    )
    long_run = await _running(
        task,
        started_at=NOW - timedelta(hours=2),
        progress={"stage": "APPLY_ROLES", "updated_at": NOW.isoformat()},
    )
    target = await _target(task)
    old_pending = await DiscordBotExecutionModel.create(
        bot_task=task,
        target=target,
        cohort_id=_cid(target),
    )
    await DiscordBotExecutionModel.filter(id=old_pending.id).update(
        created_at=NOW - timedelta(minutes=61)
    )

    result = await _scheduler(dispatcher).run_once(NOW)
    assert (result.retried, result.restarted_failed, result.timed_out, result.expired_pending) == (
        1,
        1,
        1,
        1,
    )
    retried = await DiscordBotExecutionModel.get(id=stale.id)
    assert (retried.status, retried.attempt) == (ExecutionStatus.IN_PROGRESS, 2)
    assert dispatcher.sent == [stale.id]  # 이어서 실행하도록 다시 보낸다
    failed = await DiscordBotExecutionModel.get(id=twice.id)
    assert (failed.status, failed.failure_reason) == (ExecutionStatus.FAILED, "BOT_RESTARTED")
    assert (await DiscordBotExecutionModel.get(id=fresh.id)).status == ExecutionStatus.IN_PROGRESS
    timed = await DiscordBotExecutionModel.get(id=long_run.id)
    assert (timed.status, timed.failure_reason) == (ExecutionStatus.FAILED, "TIMEOUT_NO_REPORT")
    expired = await DiscordBotExecutionModel.get(id=old_pending.id)
    assert (expired.status, expired.failure_reason) == (ExecutionStatus.FAILED, "EXPIRED_UNCLAIMED")


async def test_cleanup_deletes_finished_older_than_180_days() -> None:
    task = await _task(is_active=False)
    target = await _target(task)
    old_done = await DiscordBotExecutionModel.create(
        bot_task=task,
        target=target,
        cohort_id=_cid(target),
        status=ExecutionStatus.COMPLETED,
    )
    old_running = await DiscordBotExecutionModel.create(
        bot_task=task,
        target=target,
        cohort_id=_cid(target),
        status=ExecutionStatus.IN_PROGRESS,
    )
    recent = await DiscordBotExecutionModel.create(
        bot_task=task,
        target=target,
        cohort_id=_cid(target),
        status=ExecutionStatus.FAILED,
    )
    await DiscordBotExecutionModel.filter(id__in=[old_done.id, old_running.id]).update(
        created_at=NOW - timedelta(days=181)
    )
    assert await _scheduler(FakeDispatcher()).cleanup(NOW) == 1
    remaining = set(await DiscordBotExecutionModel.all().values_list("id", flat=True))
    assert remaining == {old_running.id, recent.id}
