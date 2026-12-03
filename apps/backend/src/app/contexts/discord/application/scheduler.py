"""정기 실행 스케줄러 (decisions G3·G14·G15·G17, 계획 DB-8, 원본 BotSchedulerService).

`discord.schedule`(1분마다, Redis 잠금으로 하나만)이 부른다.
1. 실행 시각이 된 켜진 작업 × 켜진 대상 기수(서버 대상 작업은 대상 서버)마다
   실행 이력(PENDING, AUTO)을 만들어 워커로 보낸다. 예정 시각이 30분 안인 회차만 만들어,
   스케줄러가 멈췄다 다시 떠도 밀린 회차를 몰아서 만들지 않는다.
   (대상, 예정 시각) UNIQUE라 같은 회차를 두 번 만들지 않는다.
   역할부여는 역할부여 단계, 스케줄링 메시지는 고른 단계·발송 종료일 안일 때만. 역할부여 10시 회차는
   닉네임 안내 DM. 즉시 발송한 작업은 다시 만들지 않는다. 실행기가 있는 작업 종류만.
2. 메시지 작업의 끝난 대상 기수와 모든 대상이 끝난 작업을 끈다(역할부여는 끄지 않음).
3. 멈춘 실행: 진행 갱신이 10분 넘게 없으면 시도 1번째는 시도 횟수를 올려 다시 보내고(이어서 실행),
   2번째는 FAILED `BOT_RESTARTED`. 시작 후 2시간이 지나면 FAILED `TIMEOUT_NO_REPORT` (G17).
4. 대기 60분이 넘은 실행은 FAILED `EXPIRED_UNCLAIMED`.
"""

import logging
import uuid
from collections.abc import Collection, Iterator
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Protocol

from app.contexts.discord.application.bot_tasks import TaskCohort, TaskCohorts
from app.contexts.discord.application.executions import (
    ExecutionPublisher,
    Runnable,
    build_execution,
)
from app.contexts.discord.application.message_templates import MessageContexts
from app.contexts.discord.domain.enums import (
    MAX_EXECUTION_ATTEMPTS,
    BotTaskExecutionBy,
    BotTaskScheduleType,
    ExecutionFailureReason,
    ExecutionStatus,
)
from app.contexts.discord.domain.executions import EXPIRE_AFTER, Execution, ExecutionRepository
from app.contexts.discord.domain.schedule import cohort_stage, cron_times, role_phase
from app.contexts.discord.domain.tasks import (
    BotTask,
    BotTaskRepository,
    TargetStatus,
    TaskTarget,
    TaskTargetRepository,
    target_status,
)
from app.shared.time import KST, business_date

logger = logging.getLogger(__name__)

STALE_AFTER = timedelta(minutes=10)  # 진행 갱신이 이만큼 없으면 멈춘 실행 (G17)
RUN_LIMIT = timedelta(hours=2)  # 시작 후 이만큼 지나면 타임아웃 (G17)
PENDING_LIMIT = EXPIRE_AFTER * 2  # 대기 60분이 넘으면 만료 (원본)
NICKNAME_NOTIFICATION_HOUR = 10  # 역할부여 닉네임 안내 DM은 10시 회차 (원본)
RETENTION = timedelta(days=180)  # 끝난 실행 이력 보관 (원본)


class ExecutionRetry(Protocol):
    async def retry(self, execution_id: uuid.UUID, *, attempt: int, now: datetime) -> bool:
        """진행 중이고 시도 횟수가 attempt일 때만 시도 횟수를 올리고 진행 갱신 시각을 남긴다."""
        ...


@dataclass(slots=True)
class SchedulerResult:
    created: int = 0
    skipped_out_of_period: int = 0
    render_failed: int = 0
    deactivated_targets: int = 0
    deactivated_tasks: int = 0
    retried: int = 0
    restarted_failed: int = 0
    timed_out: int = 0
    expired_pending: int = 0
    publish_failed: list[str] = field(default_factory=list)

    @property
    def changed(self) -> bool:
        return any(
            (
                self.created,
                self.deactivated_targets,
                self.deactivated_tasks,
                self.retried,
                self.restarted_failed,
                self.timed_out,
                self.expired_pending,
            )
        )


class DiscordScheduler:
    def __init__(
        self,
        *,
        tasks: BotTaskRepository,
        targets: TaskTargetRepository,
        executions: ExecutionRepository,
        retry: ExecutionRetry,
        cohorts: TaskCohorts,
        contexts: MessageContexts,
        dispatcher: ExecutionPublisher,
        runnable: Collection[Runnable],
    ) -> None:
        self._tasks = tasks
        self._targets = targets
        self._executions = executions
        self._retry = retry
        self._cohorts = cohorts
        self._contexts = contexts
        self._dispatcher = dispatcher
        self._runnable = frozenset(runnable)

    async def run_once(self, now: datetime) -> SchedulerResult:
        result = SchedulerResult()
        tasks = await self._tasks.list_active()
        await self._schedule(tasks, now, result)
        await self._deactivate_finished(tasks, now, result)
        await self._recover(now, result)
        result.expired_pending = await self._executions.fail_pending_before(
            now - PENDING_LIMIT,
            reason=ExecutionFailureReason.EXPIRED_UNCLAIMED,
            message="만료: 워커가 실행을 가져가지 않았습니다.",
            now=now,
        )
        return result

    async def cleanup(self, now: datetime) -> int:
        """끝난 실행 이력 중 180일 지난 것 삭제."""
        return await self._executions.delete_finished_before(now - RETENTION)

    # ------------------------------------------------------------------ 실행 만들기
    async def _schedule(self, tasks: list[BotTask], now: datetime, result: SchedulerResult) -> None:
        runnable = [
            t
            for t in tasks
            if (t.task_type, t.target_type) in self._runnable and not t.send_immediately
        ]
        targets: dict[int, list[TaskTarget]] = {}
        for target in await self._targets.list_by_tasks([t.id for t in runnable if t.id]):
            if target.is_active:
                targets.setdefault(target.bot_task_id, []).append(target)
        cohorts = await self._cohorts.get_many(
            {t.cohort_id for items in targets.values() for t in items}
        )
        for task in runnable:
            due = list(_due_times(task, now))
            if not due:
                continue
            if task.is_guild_task:
                if task.guild_target_active:
                    for at in due:
                        await self._create(task, None, None, at, now, result)
                continue
            for target in targets.get(task.id or 0, []):
                cohort = cohorts.get(target.cohort_id)
                for at in due:
                    if cohort is None or not _in_period(task, cohort, at):
                        result.skipped_out_of_period += 1
                        continue
                    await self._create(task, target, cohort, at, now, result)

    async def _create(
        self,
        task: BotTask,
        target: TaskTarget | None,
        cohort: TaskCohort | None,
        at: datetime,
        now: datetime,
        result: SchedulerResult,
    ) -> None:
        context = (
            await self._contexts.context(target.cohort_id)
            if task.is_message and target is not None
            else None
        )
        execution, error = build_execution(
            task,
            target,
            context=context,
            at=at,
            now=now,
            execution_by=BotTaskExecutionBy.AUTO,
            scheduled_at=at,
            notify_nickname=not task.is_message
            and at.astimezone(KST).hour == NICKNAME_NOTIFICATION_HOUR,
        )
        if not await self._executions.add_new(execution):
            return  # 이전 주기에 이미 만든 회차
        result.created += 1
        if error is not None:
            result.render_failed += 1  # 보낼 수 없는 본문 — 보내지 않고 FAILED로 남김
            return
        if not await self._dispatcher.dispatch(execution, now=now):
            result.publish_failed.append(str(execution.id))

    # ------------------------------------------------------------------ 자동 끄기
    async def _deactivate_finished(
        self, tasks: list[BotTask], now: datetime, result: SchedulerResult
    ) -> None:
        messages = {t.id: t for t in tasks if t.is_message and t.id is not None}
        targets = await self._targets.list_by_tasks(list(messages))
        cohorts = await self._cohorts.get_many({t.cohort_id for t in targets})
        latest = await self._targets.latest_executions(
            [
                t
                for t in targets
                if messages[t.bot_task_id].schedule_type is BotTaskScheduleType.ONCE
            ]
        )
        ended_targets: list[int] = []
        statuses: dict[int, list[TargetStatus]] = {}
        for target in targets:
            task, cohort = messages[target.bot_task_id], cohorts.get(target.cohort_id)
            if cohort is None or target.id is None:
                continue
            last = latest.get(target.id)
            status = target_status(
                task, cohort.schedule, now=now, last_execution_status=last.status if last else None
            )
            statuses.setdefault(target.bot_task_id, []).append(status)
            if status is TargetStatus.ENDED and target.is_active:
                ended_targets.append(target.id)
        ended_tasks = [
            task_id
            for task_id, items in statuses.items()
            if all(s is TargetStatus.ENDED for s in items)
        ]
        await self._targets.deactivate(ended_targets)
        await self._tasks.deactivate(ended_tasks)
        result.deactivated_targets, result.deactivated_tasks = len(ended_targets), len(ended_tasks)

    # ------------------------------------------------------------------ 멈춘 실행
    async def _recover(self, now: datetime, result: SchedulerResult) -> None:
        for execution in await self._executions.list_in_progress():
            started = execution.started_at or execution.created_at or now
            if now - started >= RUN_LIMIT:
                if await self._fail(
                    execution,
                    ExecutionFailureReason.TIMEOUT_NO_REPORT,
                    "타임아웃: 시작 후 2시간이 지나도 끝나지 않았습니다.",
                    now,
                ):
                    result.timed_out += 1
                continue
            if now - _last_seen(execution, started) < STALE_AFTER:
                continue
            if execution.attempt >= MAX_EXECUTION_ATTEMPTS:
                if await self._fail(
                    execution,
                    ExecutionFailureReason.BOT_RESTARTED,
                    f"실행이 멈춰 {execution.attempt}번 시도 후 중단했습니다.",
                    now,
                ):
                    result.restarted_failed += 1
                continue
            if await self._retry.retry(execution.id, attempt=execution.attempt, now=now):
                result.retried += 1
                logger.info(
                    "멈춘 디스코드 실행을 다시 보냅니다 - %s attempt=%s",
                    execution.id,
                    execution.attempt + 1,
                )
                await self._dispatcher.redispatch(execution.id)

    async def _fail(
        self, execution: Execution, reason: ExecutionFailureReason, message: str, now: datetime
    ) -> bool:
        return await self._executions.transition(
            execution.id,
            from_status=ExecutionStatus.IN_PROGRESS,
            status=ExecutionStatus.FAILED,
            failure_reason=reason,
            error_message=message,
            finished_at=now,
            updated_at=now,
        )


def _due_times(task: BotTask, now: datetime) -> Iterator[datetime]:
    """예정 시각이 (now - 30분, now] 안인 회차."""
    window_start = now - EXPIRE_AFTER
    if task.schedule_type is BotTaskScheduleType.ONCE:
        at = task.once_scheduled_at
        if at is not None and window_start < at <= now:
            yield at
        return
    if not task.cron_expression:
        return
    for at in cron_times(task.cron_expression, window_start):
        if at > now:
            return
        yield at


def _in_period(task: BotTask, cohort: TaskCohort, at: datetime) -> bool:
    """역할부여는 역할부여 단계, 스케줄링 메시지는 고른 단계·발송 종료일 안일 때만."""
    day = business_date(at)
    if not task.is_message:
        return role_phase(cohort.schedule, day) is not None
    if task.schedule_type is BotTaskScheduleType.CRON:
        if task.send_until is not None and day > task.send_until:
            return False
        return cohort_stage(cohort.schedule, day) in (task.send_stages or [])
    return True


def _last_seen(execution: Execution, started: datetime) -> datetime:
    updated = (execution.progress or {}).get("updated_at")
    if isinstance(updated, str):
        try:
            return datetime.fromisoformat(updated)
        except ValueError:
            return started
    return started
