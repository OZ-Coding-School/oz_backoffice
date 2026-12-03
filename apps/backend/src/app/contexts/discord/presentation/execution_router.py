"""봇 작업 실행 이력·수동 실행·취소 API (decisions G3·G9·G15, 계획 DB-7a).

POST /admin/discord/bot-tasks/{task_id}/cohorts/{cohort_id}/executions  기수 대상 수동 실행 (202)
POST /admin/discord/bot-tasks/{task_id}/executions                      서버 대상 수동 실행 (202)
GET  /admin/discord/executions                                          실행 이력 (최근 순)
GET  /admin/discord/executions/status-counts                            상태별 건수
GET  /admin/discord/executions/{execution_id}                           상세
POST /admin/discord/executions/{execution_id}/cancel                    대기 중인 실행 취소

진행 상태는 상세를 다시 불러 확인한다. 범위별 권한은 서비스가 본다(G9).
"""

import uuid
from datetime import date, datetime, time, timedelta
from typing import Annotated, Any, cast

from fastapi import APIRouter, Depends, Query, Request, status
from pydantic import BaseModel, Field

from app.contexts.access.application.permissions import PermissionChecker
from app.contexts.access.presentation.dependencies import (
    get_permission_checker,
    get_user_queries,
    require_permission,
)
from app.contexts.discord.application.bot_tasks import TaskCohorts
from app.contexts.discord.application.executions import (
    ExecutionDispatcher,
    ExecutionService,
    ExecutionView,
    Runnable,
)
from app.contexts.discord.application.message_templates import MessageContexts
from app.contexts.discord.domain.enums import (
    BotTaskExecutionBy,
    BotTaskType,
    DiscordGuildType,
    ExecutionFailureReason,
    ExecutionStatus,
)
from app.contexts.discord.domain.executions import (
    ExecutionFilter,
    FailureCategory,
    failure_category,
    reasons_of,
    without_members,
)
from app.contexts.discord.infrastructure.executions import TortoiseExecutionRepository
from app.contexts.discord.infrastructure.repositories import TortoiseConnectedGuildRepository
from app.contexts.discord.infrastructure.tasks import (
    TortoiseBotTaskRepository,
    TortoiseTaskTargetRepository,
)
from app.contexts.identity.application.auth_service import UserQueries
from app.contexts.identity.domain.entities import User
from app.core.clock import Clock
from app.core.dependencies import get_clock
from app.core.pagination import Page
from app.core.uow import UnitOfWork
from app.shared.time import KST

router = APIRouter(prefix="/admin/discord", tags=["admin-discord"])

Reader = Annotated[User, Depends(require_permission("discord.task.read", any_scope=True))]
Manager = Annotated[User, Depends(require_permission("discord.task.manage", any_scope=True))]
ClockDep = Annotated[Clock, Depends(get_clock)]


def get_execution_service(
    request: Request, checker: Annotated[PermissionChecker, Depends(get_permission_checker)]
) -> ExecutionService:
    state = request.app.state
    return ExecutionService(
        executions=TortoiseExecutionRepository(),
        tasks=TortoiseBotTaskRepository(),
        targets=TortoiseTaskTargetRepository(),
        contexts=cast("MessageContexts", state.discord_message_contexts),
        dispatcher=cast("ExecutionDispatcher", state.discord_execution_dispatcher),
        permissions=checker,
        runnable=cast("frozenset[Runnable]", state.discord_runnable),
        uow=UnitOfWork(),
    )


ServiceDep = Annotated[ExecutionService, Depends(get_execution_service)]
UsersDep = Annotated[UserQueries, Depends(get_user_queries)]


class DiscordExecutionRequest(BaseModel):
    dry_run: bool = Field(default=False, description="역할부여: 쓰지 않고 매칭 결과만")
    notify_nickname: bool = Field(default=False, description="역할부여: 닉네임 안내 DM 보내기")


class DiscordExecutionTask(BaseModel):
    id: int
    name: str
    task_type: BotTaskType
    target_type: DiscordGuildType


class DiscordExecutionCohort(BaseModel):
    id: uuid.UUID
    bootcamp_id: uuid.UUID
    bootcamp_name: str
    cohort_number: int


class DiscordExecutionUser(BaseModel):
    id: uuid.UUID
    name: str


class DiscordExecutionResponse(BaseModel):
    id: uuid.UUID
    task: DiscordExecutionTask | None
    target_id: int | None = Field(description="기수 대상 실행이면 대상 ID")
    cohort: DiscordExecutionCohort | None = Field(description="기수 대상 실행이면 기수")
    guild_id: str | None = Field(description="서버 대상 실행이면 디스코드 서버 ID")
    execution_by: BotTaskExecutionBy
    executed_by: DiscordExecutionUser | None = Field(description="수동 실행 요청자")
    status: ExecutionStatus
    failure_reason: ExecutionFailureReason | None
    failure_category: FailureCategory | None = Field(description="실패 사유 분류 (코드에서 계산)")
    attempt: int = Field(description="시도 횟수 (2 이상이면 멈춘 뒤 다시 실행)")
    progress: dict[str, Any] | None = Field(
        description="진행 단계 {stage, done, total, updated_at}"
    )
    scheduled_at: datetime | None
    dry_run: bool
    notify_nickname: bool
    message_body: str | None = Field(description="예약 메시지: 변수를 채워 보낸(보낼) 본문")
    result: dict[str, Any] | None
    error_message: str | None
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime | None


class DiscordExecutionStatusCounts(BaseModel):
    total: int
    pending: int
    in_progress: int
    completed: int
    failed: int
    canceled: int


async def _responses(
    views: list[ExecutionView],
    request: Request,
    users: UserQueries,
    *,
    include_members: bool,
) -> list[DiscordExecutionResponse]:
    cohorts = await cast("TaskCohorts", request.app.state.discord_task_cohorts).get_many(
        {v.execution.cohort_id for v in views if v.execution.cohort_id}
    )
    guild_ids = {v.task.guild_id for v in views if v.task and v.task.guild_id}
    guilds = {
        g.id: g for g in await TortoiseConnectedGuildRepository().list_by_ids(list(guild_ids))
    }
    names = await users.get_many(
        [v.execution.executed_by for v in views if v.execution.executed_by]
    )
    items: list[DiscordExecutionResponse] = []
    for view in views:
        e, task = view.execution, view.task
        cohort = cohorts.get(e.cohort_id) if e.cohort_id else None
        guild = (
            guilds.get(task.guild_id) if task and task.guild_id and e.target_id is None else None
        )
        user = names.get(e.executed_by) if e.executed_by else None
        items.append(
            DiscordExecutionResponse(
                id=e.id,
                task=DiscordExecutionTask(
                    id=task.id or 0,
                    name=task.name,
                    task_type=task.task_type,
                    target_type=task.target_type,
                )
                if task
                else None,
                target_id=e.target_id,
                cohort=DiscordExecutionCohort(
                    id=cohort.id,
                    bootcamp_id=cohort.bootcamp_id,
                    bootcamp_name=cohort.bootcamp_name,
                    cohort_number=cohort.cohort_number,
                )
                if cohort
                else None,
                guild_id=guild.discord_guild_id if guild else None,
                execution_by=e.execution_by,
                executed_by=DiscordExecutionUser(id=user.id, name=user.name) if user else None,
                status=e.status,
                failure_reason=e.failure_reason,
                failure_category=failure_category(e.failure_reason),
                attempt=e.attempt,
                progress=e.progress,
                scheduled_at=e.scheduled_at,
                dry_run=e.dry_run,
                notify_nickname=e.notify_nickname,
                message_body=e.message_body,
                result=e.result if include_members else without_members(e.result),
                error_message=e.error_message,
                started_at=e.started_at,
                finished_at=e.finished_at,
                created_at=e.created_at,
            )
        )
    return items


def _filter(
    task_type: BotTaskType | None,
    target_type: DiscordGuildType | None,
    bot_task_id: int | None,
    cohort_id: uuid.UUID | None,
    status_: ExecutionStatus | None,
    failure_reason: ExecutionFailureReason | None,
    failure_category_: FailureCategory | None,
    execution_by: BotTaskExecutionBy | None,
    created_from: date | None,
    created_to: date | None,
) -> ExecutionFilter:
    reasons: tuple[ExecutionFailureReason, ...] | None = None
    if failure_reason is not None:
        reasons = (failure_reason,)
    if failure_category_ is not None:
        in_category = tuple(reasons_of(failure_category_))
        reasons = tuple(r for r in (reasons or in_category) if r in in_category)
    return ExecutionFilter(
        task_type=task_type,
        target_type=target_type,
        bot_task_id=bot_task_id,
        cohort_id=cohort_id,
        status=status_,
        failure_reasons=reasons,
        execution_by=execution_by,
        created_from=datetime.combine(created_from, time(), KST) if created_from else None,
        created_before=datetime.combine(created_to + timedelta(days=1), time(), KST)
        if created_to
        else None,
    )


FilterArgs = dict[str, Any]


def filter_args(
    task_type: BotTaskType | None = None,
    target_type: DiscordGuildType | None = None,
    bot_task_id: int | None = None,
    cohort_id: uuid.UUID | None = None,
    failure_reason: Annotated[
        ExecutionFailureReason | None, Query(description="실패 사유 코드 (FAILED만 해당)")
    ] = None,
    failure_category: Annotated[
        FailureCategory | None, Query(description="실패 사유 분류 (FAILED만 해당)")
    ] = None,
    execution_by: BotTaskExecutionBy | None = None,
    created_from: Annotated[date | None, Query(description="생성일 시작 (서울, 포함)")] = None,
    created_to: Annotated[date | None, Query(description="생성일 끝 (서울, 포함)")] = None,
) -> FilterArgs:
    return {
        "task_type": task_type,
        "target_type": target_type,
        "bot_task_id": bot_task_id,
        "cohort_id": cohort_id,
        "failure_reason": failure_reason,
        "failure_category_": failure_category,
        "execution_by": execution_by,
        "created_from": created_from,
        "created_to": created_to,
    }


FilterDep = Annotated[FilterArgs, Depends(filter_args)]


@router.post(
    "/bot-tasks/{task_id}/cohorts/{cohort_id}/executions",
    response_model=DiscordExecutionResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def request_cohort_execution(
    request: Request,
    user: Manager,
    service: ServiceDep,
    clock: ClockDep,
    users: UsersDep,
    task_id: int,
    cohort_id: uuid.UUID,
    body: DiscordExecutionRequest,
) -> DiscordExecutionResponse:
    """수동 실행 요청 → 워커로 보내고 202. 진행은 상세를 다시 불러 확인한다."""
    view = await service.request_cohort_execution(
        user.id,
        task_id,
        cohort_id,
        dry_run=body.dry_run,
        notify_nickname=body.notify_nickname,
        now=clock.now(),
    )
    return (await _responses([view], request, users, include_members=True))[0]


@router.post(
    "/bot-tasks/{task_id}/executions",
    response_model=DiscordExecutionResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def request_guild_execution(
    request: Request,
    user: Manager,
    service: ServiceDep,
    clock: ClockDep,
    users: UsersDep,
    task_id: int,
    body: DiscordExecutionRequest,
) -> DiscordExecutionResponse:
    """서버 대상 작업 수동 실행 (데이터 범위 전체만)."""
    view = await service.request_guild_execution(
        user.id,
        task_id,
        dry_run=body.dry_run,
        notify_nickname=body.notify_nickname,
        now=clock.now(),
    )
    return (await _responses([view], request, users, include_members=True))[0]


@router.get("/executions", response_model=Page[DiscordExecutionResponse])
async def list_executions(
    request: Request,
    user: Reader,
    service: ServiceDep,
    users: UsersDep,
    filters: FilterDep,
    status_: Annotated[ExecutionStatus | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[DiscordExecutionResponse]:
    """최근 순. 목록에서는 역할부여 실패 멤버 목록(result.members)을 뺀다."""
    where = _filter(status_=status_, **filters)
    views, total = await service.list_executions(user.id, where, limit=limit, offset=offset)
    items = await _responses(views, request, users, include_members=False)
    return Page(items=items, total=total, limit=limit, offset=offset)


@router.get("/executions/status-counts", response_model=DiscordExecutionStatusCounts)
async def count_executions(
    user: Reader, service: ServiceDep, filters: FilterDep
) -> DiscordExecutionStatusCounts:
    """상태별 건수 (목록과 같은 필터, 상태 제외)."""
    counts = await service.count_by_status(user.id, _filter(status_=None, **filters))
    return DiscordExecutionStatusCounts(
        total=sum(counts.values()),
        pending=counts.get(ExecutionStatus.PENDING, 0),
        in_progress=counts.get(ExecutionStatus.IN_PROGRESS, 0),
        completed=counts.get(ExecutionStatus.COMPLETED, 0),
        failed=counts.get(ExecutionStatus.FAILED, 0),
        canceled=counts.get(ExecutionStatus.CANCELED, 0),
    )


@router.get("/executions/{execution_id}", response_model=DiscordExecutionResponse)
async def get_execution(
    request: Request, user: Reader, service: ServiceDep, users: UsersDep, execution_id: uuid.UUID
) -> DiscordExecutionResponse:
    view = await service.get_execution(user.id, execution_id)
    return (await _responses([view], request, users, include_members=True))[0]


@router.post("/executions/{execution_id}/cancel", response_model=DiscordExecutionResponse)
async def cancel_execution(
    request: Request,
    user: Manager,
    service: ServiceDep,
    clock: ClockDep,
    users: UsersDep,
    execution_id: uuid.UUID,
) -> DiscordExecutionResponse:
    """대기 중인 실행만 취소한다 (409 `execution_not_cancelable`)."""
    view = await service.cancel(user.id, execution_id, now=clock.now())
    return (await _responses([view], request, users, include_members=True))[0]
