"""봇 작업 실행 이력·수동 실행 요청·취소 (decisions G3·G9·G15, 계획 DB-7a).

원본 BotExecutionService를 옮겼다.

권한(G9): 기수 대상 실행은 그 기수의 `discord.task.read`(조회)·`.manage`(수동 실행·취소),
서버 대상 실행은 데이터 범위 전체만. 실행 요청은 커밋 후 워커(`discord.run_execution`)로 보내고,
보내지 못하면 FAILED `QUEUE_PUBLISH_FAILED`로 바꾼다. 실행기가 있는 작업 종류만 요청할 수 있다
(예약 메시지 DB-7b, 역할부여 DB-11).
"""

import logging
import uuid
from collections.abc import Collection
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Protocol

from app.contexts.access.application.permissions import PermissionChecker, PermissionTarget
from app.contexts.discord.application.message_templates import MessageContexts
from app.contexts.discord.domain.enums import (
    BotTaskExecutionBy,
    BotTaskType,
    DiscordGuildType,
    ExecutionFailureReason,
    ExecutionStatus,
)
from app.contexts.discord.domain.executions import (
    Execution,
    ExecutionFilter,
    ExecutionRepository,
)
from app.contexts.discord.domain.message_variables import CohortContext, render_message
from app.contexts.discord.domain.tasks import (
    BotTask,
    BotTaskRepository,
    TaskTarget,
    TaskTargetRepository,
)
from app.core.uow import UnitOfWork
from app.shared.errors import (
    BusinessRuleViolation,
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    ServiceUnavailableError,
)

logger = logging.getLogger(__name__)

READ = "discord.task.read"
MANAGE = "discord.task.manage"

Runnable = tuple[BotTaskType, DiscordGuildType]  # 실행기가 있는 (작업 종류, 대상 종류)
# 실행기가 있는 작업 종류 (워커 `app.workers.tasks.discord`의 runners와 같아야 한다)
RUNNABLE: frozenset[Runnable] = frozenset(
    {
        (BotTaskType.RESERVATION_MESSAGE, DiscordGuildType.COHORT),
        (BotTaskType.ROLE_AUTOMATION, DiscordGuildType.COHORT),  # DB-11a
        (BotTaskType.ROLE_AUTOMATION, DiscordGuildType.ALUMNI),  # DB-11b
    }
)


class ExecutionDispatcher(Protocol):
    """실행을 워커로 보낸다 (taskiq `discord.run_execution`)."""

    async def dispatch(self, execution_id: uuid.UUID) -> None: ...


@dataclass(frozen=True, slots=True)
class ExecutionView:
    execution: Execution
    task: BotTask | None  # 작업이 지워지면 실행도 함께 지워지므로 보통 있다


def _denied() -> PermissionDeniedError:
    return PermissionDeniedError("이 작업을 할 권한이 없습니다.", code="permission_denied")


def build_execution(
    task: BotTask,
    target: TaskTarget | None,
    *,
    context: CohortContext | None,
    at: datetime,
    now: datetime,
    **fields: Any,
) -> tuple[Execution, str | None]:
    """실행 이력을 만든다. 예약 메시지는 이때 본문을 치환해 저장하고(미리보기 = 실제 발송),
    보낼 수 없으면(값 없음·2000자 초과) 바로 FAILED로 만든다. (실행, 보낼 수 없는 이유)."""
    base: dict[str, Any] = {
        "bot_task_id": task.id,
        "target_id": target.id if target else None,
        "cohort_id": target.cohort_id if target else None,
        **fields,
    }
    if not task.is_message or context is None or target is None:
        return Execution.new(**base), None
    rendered = render_message(
        task.message_body or "",
        context=context,
        at=at,
        variables=task.message_variables,
        task_values=task.message_values,
        target_values=target.message_values,
    )
    error = rendered.error()
    # 담당자 변수로 들어간 사람만 알림 (G16): 보낼 때 allowed_mentions에 넣는다
    if rendered.mentions.users:
        base["result"] = {"mention_user_ids": rendered.mentions.users}
    if error is None:
        return Execution.new(**base, message_body=rendered.body), None
    reason = (
        ExecutionFailureReason.MESSAGE_VALUE_REQUIRED
        if rendered.missing
        else ExecutionFailureReason.MESSAGE_TOO_LONG
    )
    failed = Execution.new(
        **base,
        message_body=rendered.body,
        status=ExecutionStatus.FAILED,
        failure_reason=reason,
        error_message=error,
        finished_at=now,
    )
    return failed, error


class ExecutionPublisher:
    """실행을 워커로 보낸다 (API 수동 실행·즉시 발송·스케줄러 공용)."""

    def __init__(self, executions: ExecutionRepository, dispatcher: ExecutionDispatcher) -> None:
        self._executions = executions
        self._dispatcher = dispatcher

    async def redispatch(self, execution_id: uuid.UUID) -> None:
        """멈춘 실행을 다시 보낸다 (스케줄러, 진행 중 상태 그대로).

        실패하면 다음 주기에 또 멈춤으로 잡힌다."""
        try:
            await self._dispatcher.dispatch(execution_id)
        except Exception:
            logger.exception("멈춘 디스코드 실행 다시 보내기 실패 - execution=%s", execution_id)

    async def dispatch(self, execution: Execution, *, now: datetime) -> bool:
        """대기 중인 실행을 워커로 보낸다. 보내지 못하면 FAILED로 바꾸고 False.

        즉시 발송·정기 실행도 같이 쓴다."""
        if execution.status is not ExecutionStatus.PENDING:
            return True
        try:
            await self._dispatcher.dispatch(execution.id)
        except Exception:
            logger.exception("디스코드 실행 요청 발행 실패 - execution=%s", execution.id)
            await self._executions.transition(
                execution.id,
                from_status=ExecutionStatus.PENDING,
                status=ExecutionStatus.FAILED,
                failure_reason=ExecutionFailureReason.QUEUE_PUBLISH_FAILED,
                error_message="실행 요청을 워커로 보내지 못했습니다.",
                finished_at=now,
                updated_at=now,
            )
            return False
        return True


class ExecutionService:
    def __init__(
        self,
        *,
        executions: ExecutionRepository,
        tasks: BotTaskRepository,
        targets: TaskTargetRepository,
        contexts: MessageContexts,
        dispatcher: ExecutionDispatcher,
        permissions: PermissionChecker,
        runnable: Collection[Runnable],
        uow: UnitOfWork,
    ) -> None:
        self._executions = executions
        self._tasks = tasks
        self._targets = targets
        self._contexts = contexts
        self._publisher = ExecutionPublisher(executions, dispatcher)
        self._permissions = permissions
        self._runnable = frozenset(runnable)
        self._uow = uow

    # ------------------------------------------------------------------ 조회
    async def list_executions(
        self, user_id: uuid.UUID, where: ExecutionFilter, *, limit: int, offset: int
    ) -> tuple[list[ExecutionView], int]:
        scoped = await self._scoped(user_id, where)
        executions, total = await self._executions.search(scoped, limit=limit, offset=offset)
        return await self._views(executions), total

    async def count_by_status(
        self, user_id: uuid.UUID, where: ExecutionFilter
    ) -> dict[ExecutionStatus, int]:
        return await self._executions.count_by_status(await self._scoped(user_id, where))

    async def get_execution(self, user_id: uuid.UUID, execution_id: uuid.UUID) -> ExecutionView:
        execution = await self._get(execution_id)
        await self._require(user_id, execution, READ)
        return (await self._views([execution]))[0]

    # ------------------------------------------------------------------ 요청·취소
    async def request_cohort_execution(
        self,
        user_id: uuid.UUID,
        task_id: int,
        cohort_id: uuid.UUID,
        *,
        dry_run: bool,
        notify_nickname: bool,
        now: datetime,
    ) -> ExecutionView:
        task = await self._task(task_id)
        target = await self._targets.get(task_id, cohort_id)
        if task.is_guild_task or target is None or target.id is None:
            raise NotFoundError("기수에 지정되지 않은 작업입니다.", code="task_target_not_found")
        if not await self._permissions.has(user_id, MANAGE, PermissionTarget.cohort(cohort_id)):
            raise _denied()
        self._ensure_runnable(task, dry_run=dry_run, notify_nickname=notify_nickname)
        if await self._executions.has_running(task_id, target.id):
            raise ConflictError(
                "이미 대기 중이거나 실행 중인 작업입니다.", code="execution_in_progress"
            )
        context = await self._contexts.context(cohort_id) if task.is_message else None
        execution, error = build_execution(
            task,
            target,
            context=context,
            at=now,
            now=now,
            execution_by=BotTaskExecutionBy.USER,
            executed_by=user_id,
            dry_run=dry_run,
            notify_nickname=notify_nickname,
        )
        if error is not None:  # 수동 실행은 보낼 수 없는 본문이면 이력을 만들지 않고 알린다
            reason = execution.failure_reason
            raise BusinessRuleViolation(
                error, code=reason.value.lower() if reason else "invalid_message"
            )
        return await self._create_and_dispatch(execution, task, now=now)

    async def request_guild_execution(
        self,
        user_id: uuid.UUID,
        task_id: int,
        *,
        dry_run: bool,
        notify_nickname: bool,
        now: datetime,
    ) -> ExecutionView:
        task = await self._task(task_id)
        if not task.is_guild_task:
            raise BusinessRuleViolation(
                "기수 대상 작업은 기수를 골라 실행합니다.", code="invalid_bot_task"
            )
        if not await self._permissions.has(user_id, MANAGE, PermissionTarget.global_()):
            raise _denied()
        self._ensure_runnable(task, dry_run=dry_run, notify_nickname=notify_nickname)
        if await self._executions.has_running(task_id, None):
            raise ConflictError(
                "이미 대기 중이거나 실행 중인 작업입니다.", code="execution_in_progress"
            )
        execution, _ = build_execution(
            task,
            None,
            context=None,
            at=now,
            now=now,
            execution_by=BotTaskExecutionBy.USER,
            executed_by=user_id,
            dry_run=dry_run,
            notify_nickname=notify_nickname,
        )
        return await self._create_and_dispatch(execution, task, now=now)

    async def cancel(
        self, user_id: uuid.UUID, execution_id: uuid.UUID, *, now: datetime
    ) -> ExecutionView:
        execution = await self._get(execution_id)
        await self._require(user_id, execution, MANAGE)
        canceled = await self._executions.transition(
            execution.id,
            from_status=ExecutionStatus.PENDING,
            status=ExecutionStatus.CANCELED,
            error_message="운영진이 취소했습니다.",
            finished_at=now,
            updated_at=now,
        )
        if not canceled:
            raise ConflictError(
                "대기 중인 실행만 취소할 수 있습니다.", code="execution_not_cancelable"
            )
        return await self.get_execution(user_id, execution_id)

    async def ensure_sendable(
        self,
        task: BotTask,
        targets: list[TaskTarget],
        labels: dict[uuid.UUID, str],
        *,
        now: datetime,
    ) -> None:
        """즉시 발송: 대상 기수마다 지금 치환해 보낼 수 있는지 (보낼 수 없으면 등록하지 않는다)."""
        for target in targets:
            if not target.is_active:
                continue
            context = await self._contexts.context(target.cohort_id)
            _, error = build_execution(task, target, context=context, at=now, now=now)
            if error is not None:
                label = labels.get(target.cohort_id, "")
                raise BusinessRuleViolation(f"{label}: {error}", code="message_not_sendable")

    async def send_now(
        self, task: BotTask, targets: list[TaskTarget], *, user_id: uuid.UUID, now: datetime
    ) -> list[Execution]:
        """즉시 발송 (G14): 켜진 대상 기수마다 실행 이력(USER)을 만들어 보낸다.
        예정 시각을 등록 시각으로 두어 정기 실행과 겹치지 않는다(대상·예정 시각 UNIQUE)."""
        executions: list[Execution] = []
        for target in targets:
            if not target.is_active:
                continue
            context = await self._contexts.context(target.cohort_id)
            execution, _ = build_execution(
                task,
                target,
                context=context,
                at=now,
                now=now,
                execution_by=BotTaskExecutionBy.USER,
                executed_by=user_id,
                scheduled_at=now,
            )
            executions.append(execution)
        async with self._uow:
            for execution in executions:
                await self._executions.add(execution)
        for execution in executions:
            await self.dispatch(execution, now=now)
        logger.info("메시지 작업 즉시 발송 - task=%s executions=%s", task.id, len(executions))
        return [e for e in [await self._executions.get(x.id) for x in executions] if e is not None]

    async def dispatch(self, execution: Execution, *, now: datetime) -> bool:
        return await self._publisher.dispatch(execution, now=now)

    # ------------------------------------------------------------------ 내부
    async def _create_and_dispatch(
        self, execution: Execution, task: BotTask, *, now: datetime
    ) -> ExecutionView:
        async with self._uow:
            await self._executions.add(execution)
        if not await self.dispatch(execution, now=now):
            raise ServiceUnavailableError(
                "실행 요청을 워커로 보내지 못했습니다.", code="execution_queue_unavailable"
            )
        logger.info("디스코드 작업 수동 실행 요청 - task=%s execution=%s", task.id, execution.id)
        return ExecutionView(await self._get(execution.id), task)

    def _ensure_runnable(self, task: BotTask, *, dry_run: bool, notify_nickname: bool) -> None:
        if (task.task_type, task.target_type) not in self._runnable:
            raise BusinessRuleViolation(
                "아직 실행할 수 없는 작업 종류입니다.", code="task_type_not_supported"
            )
        if (dry_run or notify_nickname) and task.is_message:
            raise BusinessRuleViolation(
                "dry_run·notify_nickname은 역할부여 작업에서만 쓸 수 있습니다.",
                code="option_not_supported",
            )

    async def _task(self, task_id: int) -> BotTask:
        task = await self._tasks.get(task_id)
        if task is None:
            raise NotFoundError("봇 작업을 찾을 수 없습니다.", code="bot_task_not_found")
        return task

    async def _get(self, execution_id: uuid.UUID) -> Execution:
        execution = await self._executions.get(execution_id)
        if execution is None:
            raise NotFoundError("실행 이력을 찾을 수 없습니다.", code="execution_not_found")
        return execution

    async def _require(self, user_id: uuid.UUID, execution: Execution, code: str) -> None:
        target = (
            PermissionTarget.cohort(execution.cohort_id)
            if execution.cohort_id is not None
            else PermissionTarget.global_()
        )
        if not await self._permissions.has(user_id, code, target):
            raise _denied()

    async def _scoped(self, user_id: uuid.UUID, where: ExecutionFilter) -> ExecutionFilter:
        scope = await self._permissions.scope_of(user_id, READ)
        if scope.is_global:
            return where
        if scope.is_empty:
            raise _denied()
        return replace(
            where, visible_cohort_ids=scope.cohort_ids, visible_bootcamp_ids=scope.bootcamp_ids
        )

    async def _views(self, executions: list[Execution]) -> list[ExecutionView]:
        tasks = {
            t.id: t
            for t in await self._tasks.list_by_ids(list({e.bot_task_id for e in executions}))
        }
        return [ExecutionView(e, tasks.get(e.bot_task_id)) for e in executions]
