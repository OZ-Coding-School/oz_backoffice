"""기수 대상 봇 작업 정의·대상 기수 (decisions G9·G12·G14, 계획 DB-6a, 원본 BotTaskService).

권한(G9):
- 역할부여 작업: 조회는 `discord.task.read`(어느 범위든), 등록·수정·삭제는 데이터 범위 전체만.
- 메시지 작업: 조회는 범위 안 대상 기수가 하나라도 있으면, 등록·수정·삭제는 대상 기수 전부가
  범위 안일 때(대상이 없으면 전체만).
- 대상 기수 추가·on/off·값·채널·해제는 그 기수의 `discord.task.manage`.
- 서버 대상 작업(수료생 서버 역할부여, DB-6b): 조회·관리 모두 데이터 범위 전체만. 대상 서버는
  작업 대상 종류로 연결된 서버여야 한다(수료생·취업지원 서버는 한 종류 ALUMNI, G25).
메시지 작업은 등록할 때 템플릿의 본문·변수 선언·범위를 복사하고, 템플릿 범위 밖 기수는 대상으로
지정할 수 없다(409). 대기·진행 중 실행이 있으면 작업·대상을 지울 수 없다(409).
"""

import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from typing import Any, Protocol

from app.contexts.access.application.permissions import PermissionChecker, PermissionTarget
from app.contexts.audit.application.recorder import AuditRecorder
from app.contexts.discord.application.executions import ExecutionService
from app.contexts.discord.application.message_templates import MessageTemplateService
from app.contexts.discord.domain.enums import (
    BotTaskScheduleType,
    BotTaskType,
    CohortStage,
    DiscordGuildType,
)
from app.contexts.discord.domain.executions import Execution
from app.contexts.discord.domain.guilds import ConnectedGuild, ConnectedGuildRepository
from app.contexts.discord.domain.message_variables import VariableInput
from app.contexts.discord.domain.schedule import CohortSchedule
from app.contexts.discord.domain.tasks import (
    BotTask,
    BotTaskRepository,
    LastExecution,
    TargetStatus,
    TaskFilter,
    TaskTarget,
    TaskTargetRepository,
    list_next_run,
    message_errors,
    missing_values,
    next_runs,
    next_send_at,
    target_status,
    task_errors,
    value_errors,
)
from app.core.uow import UnitOfWork
from app.shared.errors import (
    BusinessRuleViolation,
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
)

READ = "discord.task.read"
MANAGE = "discord.task.manage"


@dataclass(frozen=True, slots=True)
class TaskCohort:
    id: uuid.UUID
    bootcamp_id: uuid.UUID
    bootcamp_name: str
    bootcamp_code: str
    cohort_number: int
    schedule: CohortSchedule
    discord_guild_id: str | None
    crm_base_id: str | None = None  # 과정 CRM 모집 Base (베이스캠프 역할부여, G6)

    @property
    def label(self) -> str:
        return f"{self.bootcamp_code} {self.cohort_number}기"


class TaskCohorts(Protocol):
    """기수 정보 (composition이 학사로 구현)."""

    async def get_many(self, cohort_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, TaskCohort]: ...


class TextChannels(Protocol):
    """서버의 텍스트·공지 채널 ID (`GuildResourceService.text_channel_ids`)."""

    async def text_channel_ids(self, guild_id: str) -> set[str]: ...


@dataclass(frozen=True, slots=True)
class TargetInput:
    cohort_id: uuid.UUID
    is_active: bool = True
    values: Mapping[str, str] | None = None  # 메시지: 대상 기수별 변수 값
    channel_id: str | None = None  # 메시지: 보낼 채널 / 역할부여: 결과 채널
    result_disabled: bool = False  # 역할부여: 결과를 남기지 않음


@dataclass(frozen=True, slots=True)
class GuildTargetInput:
    guild_id: str  # 디스코드 서버 ID (작업 대상 종류로 연결된 서버)
    is_active: bool = True
    channel_id: str | None = None  # 결과 채널 직접 선택
    result_disabled: bool = False


@dataclass(frozen=True, slots=True)
class TaskCreate:
    name: str
    task_type: BotTaskType
    schedule_type: BotTaskScheduleType
    description: str | None = None
    cron_expression: str | None = None
    once_scheduled_at: datetime | None = None
    result_channel_name: str | None = None
    message_body: str | None = None
    target_channel_name: str | None = None
    template_id: uuid.UUID | None = None
    message_values: Mapping[str, str] | None = None
    send_stages: Sequence[CohortStage] | None = None
    send_until: date | None = None
    is_active: bool = True
    send_immediately: bool = False  # 메시지(ONCE): 등록과 함께 대상 기수마다 보낸다 (G14)
    targets: Sequence[TargetInput] = ()
    target_type: DiscordGuildType = DiscordGuildType.COHORT
    guild_target: GuildTargetInput | None = None


UNSET: Any = object()  # 보내지 않은 값


@dataclass(frozen=True, slots=True)
class TargetUpsert:
    """보내지 않은(UNSET) 값·채널·결과 설정은 그대로 둔다. channel_id None = 기본 채널로."""

    is_active: bool = True
    values: Mapping[str, str] | None = UNSET
    channel_id: str | None = UNSET
    result_disabled: bool | None = None


@dataclass(frozen=True, slots=True)
class TargetView:
    target: TaskTarget
    cohort: TaskCohort
    status: TargetStatus
    next_send_at: datetime | None
    last_execution: LastExecution | None


@dataclass(frozen=True, slots=True)
class GuildTargetView:
    guild_id: str  # 디스코드 서버 ID
    guild_type: DiscordGuildType
    is_active: bool
    target_channel_id: str | None
    result_disabled: bool
    next_send_at: datetime | None  # 작업·대상 서버가 켜져 있을 때
    last_execution: LastExecution | None


@dataclass(frozen=True, slots=True)
class TaskDetail:
    task: BotTask
    targets: list[TargetView]
    guild_target: GuildTargetView | None = None
    executions: list[Execution] = field(default_factory=list)  # 즉시 발송으로 만든 실행


@dataclass(slots=True)
class StatusCounts:
    waiting: int = 0
    in_progress: int = 0
    ended: int = 0


@dataclass(frozen=True, slots=True)
class TaskSummary:
    task: BotTask
    target_count: int
    active_target_count: int
    status_counts: StatusCounts = field(default_factory=StatusCounts)
    guild: ConnectedGuild | None = None  # 서버 대상 작업의 대상 서버
    next_run_at: datetime | None = (
        None  # 일정 기준 다음 실행, 꺼졌거나 켜진 대상이 없으면 None (G28)
    )


@dataclass(frozen=True, slots=True)
class TaskList:
    items: list[TaskSummary]
    total: int
    counts: dict[str, int]  # 종류·대상 필터만 뺀 탭별 건수 (G28)


@dataclass(frozen=True, slots=True)
class CohortTask:
    target: TaskTarget
    task: BotTask


def _invalid(errors: Sequence[str]) -> BusinessRuleViolation:
    return BusinessRuleViolation(
        "작업 설정이 올바르지 않습니다: " + " / ".join(errors), code="invalid_bot_task"
    )


def _denied(message: str = "이 작업을 할 권한이 없습니다.") -> PermissionDeniedError:
    return PermissionDeniedError(message, code="permission_denied")


def _running() -> ConflictError:
    return ConflictError(
        "대기·진행 중인 실행이 있어 삭제할 수 없습니다. 실행이 끝나거나 취소한 뒤 다시 시도하세요.",
        code="bot_task_execution_running",
    )


class BotTaskService:
    def __init__(
        self,
        *,
        tasks: BotTaskRepository,
        targets: TaskTargetRepository,
        cohorts: TaskCohorts,
        templates: MessageTemplateService,
        channels: TextChannels,
        guilds: ConnectedGuildRepository,
        permissions: PermissionChecker,
        audit: AuditRecorder,
        uow: UnitOfWork,
        executions: ExecutionService | None = None,
    ) -> None:
        self._executions = executions
        self._tasks = tasks
        self._targets = targets
        self._cohorts = cohorts
        self._templates = templates
        self._channels = channels
        self._guilds = guilds
        self._permissions = permissions
        self._audit = audit
        self._uow = uow

    # ------------------------------------------------------------------ 조회
    async def list_tasks(
        self,
        user_id: uuid.UUID,
        *,
        task_type: BotTaskType | None = None,
        target_type: DiscordGuildType | None = None,
        is_active: bool | None = None,
        query: str | None = None,
        now: datetime,
        limit: int,
        offset: int,
    ) -> TaskList:
        scope = await self._permissions.scope_of(user_id, READ)
        where = TaskFilter(
            task_type=task_type,
            target_type=target_type,
            is_active=is_active,
            visible_cohort_ids=None if scope.is_global else scope.cohort_ids,
            visible_bootcamp_ids=scope.bootcamp_ids,
            include_guild_tasks=scope.is_global,
            query=query.strip() if query and query.strip() else None,
        )
        tasks, total = await self._tasks.search(where, limit=limit, offset=offset)
        kind_counts = await self._tasks.count_by_kind(where)
        by_id = {t.id: t for t in tasks if t.id is not None}
        targets = await self._targets.list_by_tasks(list(by_id))
        cohorts = await self._cohorts.get_many({t.cohort_id for t in targets})
        latest = await self._targets.latest_executions(targets)
        counts: dict[int, StatusCounts] = {}
        totals: dict[int, tuple[int, int]] = {}
        for target in targets:
            task, cohort = by_id[target.bot_task_id], cohorts.get(target.cohort_id)
            count, active = totals.get(target.bot_task_id, (0, 0))
            totals[target.bot_task_id] = (count + 1, active + int(target.is_active))
            if cohort is None or target.id is None:
                continue
            last = latest.get(target.id)
            status = target_status(
                task, cohort.schedule, now=now, last_execution_status=last.status if last else None
            )
            item = counts.setdefault(target.bot_task_id, StatusCounts())
            name = status.value.lower()
            setattr(item, name, getattr(item, name) + 1)
        guilds = {
            g.id: g
            for g in await self._guilds.list_by_ids([t.guild_id for t in tasks if t.guild_id])
        }
        items = [
            TaskSummary(
                task=t,
                target_count=totals.get(t.id or 0, (0, 0))[0],
                active_target_count=totals.get(t.id or 0, (0, 0))[1],
                status_counts=counts.get(t.id or 0, StatusCounts()),
                guild=guilds.get(t.guild_id) if t.guild_id else None,
                next_run_at=list_next_run(
                    t, active_target_count=totals.get(t.id or 0, (0, 0))[1], now=now
                ),
            )
            for t in tasks
        ]
        return TaskList(items=items, total=total, counts=kind_counts)

    async def get_task(self, user_id: uuid.UUID, task_id: int, *, now: datetime) -> TaskDetail:
        task, targets = await self._load(task_id)
        await self._require(user_id, task, targets, manage=False)
        return await self._detail(task, targets, now=now)

    async def next_runs(self, user_id: uuid.UUID, task_id: int, *, now: datetime) -> list[datetime]:
        task, targets = await self._load(task_id)
        await self._require(user_id, task, targets, manage=False)
        return next_runs(task, now=now)

    async def list_cohort_tasks(self, user_id: uuid.UUID, cohort_id: uuid.UUID) -> list[CohortTask]:
        await self._cohort(cohort_id)
        if not await self._permissions.has(user_id, READ, PermissionTarget.cohort(cohort_id)):
            raise _denied()
        targets = await self._targets.list_by_cohort(cohort_id)
        tasks = {t.id: t for t in await self._tasks.list_by_ids([t.bot_task_id for t in targets])}
        return [
            CohortTask(target=t, task=task)
            for t in targets
            if (task := tasks.get(t.bot_task_id)) is not None
        ]

    # ------------------------------------------------------------------ 등록·수정·삭제
    async def create_task(
        self, user_id: uuid.UUID, request: TaskCreate, *, now: datetime
    ) -> TaskDetail:
        if len({t.cohort_id for t in request.targets}) != len(request.targets):
            raise _invalid(["같은 기수가 대상에 두 번 있습니다."])
        cohorts = await self._cohorts.get_many([t.cohort_id for t in request.targets])
        if len(cohorts) != len(request.targets):
            raise NotFoundError("기수를 찾을 수 없습니다.", code="cohort_not_found")
        if request.target_type is not DiscordGuildType.COHORT:
            return await self._create_guild_task(user_id, request, now=now)
        if request.guild_target is not None:
            raise _invalid(["기수 대상 작업에는 대상 서버를 지정할 수 없습니다."])
        task = BotTask(
            name=request.name,
            description=request.description,
            task_type=request.task_type,
            schedule_type=request.schedule_type,
            cron_expression=request.cron_expression,
            once_scheduled_at=request.once_scheduled_at,
            result_channel_name=request.result_channel_name,
            message_body=request.message_body,
            target_channel_name=request.target_channel_name,
            message_values=dict(request.message_values) if request.message_values else None,
            send_stages=list(request.send_stages) if request.send_stages else None,
            send_until=request.send_until,
            is_active=request.is_active,
            send_immediately=request.send_immediately,
        )
        if request.send_immediately:
            errors = []
            if not task.is_message or task.schedule_type is not BotTaskScheduleType.ONCE:
                errors.append("즉시 발송은 1회(ONCE) 예약 메시지만 할 수 있습니다.")
            if not request.targets:
                errors.append("즉시 발송은 대상 기수가 하나 이상 있어야 합니다.")
            if errors:
                raise _invalid(errors)
            task.once_scheduled_at = now  # 등록 시각에 보낸다
        await self._require_manage(user_id, task, list(cohorts))
        if request.template_id is not None:
            if not task.is_message:
                raise _invalid(["역할부여 작업에는 메시지 설정을 지정할 수 없습니다."])
            template = await self._templates.get_template(user_id, request.template_id)
            task.template_id = template.id
            task.template_bootcamp_id = template.bootcamp_id
            task.template_cohort_id = template.cohort_id
            task.message_variables = list(template.variables)
            task.message_body = request.message_body or template.body
        self._check_task(task)
        targets = [
            TaskTarget(
                bot_task_id=0,
                cohort_id=t.cohort_id,
                is_active=t.is_active,
                message_values=dict(t.values) if t.values else None,
                target_channel_id=t.channel_id,
                result_disabled=t.result_disabled,
            )
            for t in request.targets
        ]
        for target in targets:
            await self._check_target(task, target, cohorts[target.cohort_id])
        if task.send_immediately:
            if self._executions is None:
                raise RuntimeError("즉시 발송에는 실행 서비스가 필요합니다.")
            labels = {cid: c.label for cid, c in cohorts.items()}
            await self._executions.ensure_sendable(task, targets, labels, now=now)
        else:
            _ensure_once_in_future(task, now)
        async with self._uow:
            await self._tasks.add(task)
            for target in targets:
                target.bot_task_id = _id(task)
            await self._targets.add_many(targets)
            await self._record(user_id, "discord.task.create", task)
        executions: list[Execution] = []
        if task.send_immediately and self._executions is not None:
            executions = await self._executions.send_now(task, targets, user_id=user_id, now=now)
        detail = await self._detail(task, targets, now=now)
        return replace(detail, executions=executions)

    async def update_task(
        self, user_id: uuid.UUID, task_id: int, changes: Mapping[str, Any], *, now: datetime
    ) -> TaskDetail:
        """보낸 칸만 바꾼다(종류·템플릿·변수 선언은 그대로). null이면 그 설정을 지운다."""
        task, targets = await self._load(task_id)
        cohorts = await self._cohorts.get_many([t.cohort_id for t in targets])
        await self._require_manage(user_id, task, list(cohorts))
        updated = replace(task, **dict(changes))
        if updated.send_stages is not None:
            updated.send_stages = [CohortStage(s) for s in updated.send_stages]
        self._check_task(updated)
        if {"once_scheduled_at", "schedule_type"} & changes.keys():
            _ensure_once_in_future(updated, now)
        async with self._uow:
            await self._tasks.save(updated)
            await self._record(user_id, "discord.task.update", updated)
        return await self._detail(updated, targets, now=now)

    async def delete_task(self, user_id: uuid.UUID, task_id: int) -> None:
        """대상·실행 이력도 함께 지운다(원본 규칙). 대기·진행 중 실행이 있으면 409."""
        task, targets = await self._load(task_id)
        cohorts = await self._cohorts.get_many([t.cohort_id for t in targets])
        await self._require_manage(user_id, task, list(cohorts))
        if task.id is not None and await self._tasks.has_running_executions(task.id):
            raise _running()
        async with self._uow:
            await self._tasks.delete(task)
            await self._record(user_id, "discord.task.delete", task)

    # ------------------------------------------------------------------ 서버 대상 작업
    async def _create_guild_task(
        self, user_id: uuid.UUID, request: TaskCreate, *, now: datetime
    ) -> TaskDetail:
        """작업과 대상 서버를 한 번에 만든다 (원본 guild_bot_tasks는 작업 행의 칸, G10)."""
        errors: list[str] = []
        if request.task_type is not BotTaskType.ROLE_AUTOMATION:
            errors.append("서버 대상 작업은 역할부여 작업만 만들 수 있습니다.")
        if request.targets:
            errors.append("서버 대상 작업에는 대상 기수를 지정할 수 없습니다.")
        target = request.guild_target
        if target is None:
            errors.append("서버 대상 작업은 대상 서버가 필요합니다.")
        elif target.result_disabled and target.channel_id is not None:
            errors.append("결과를 남기지 않는 서버에는 결과 채널을 지정할 수 없습니다.")
        if errors or target is None:
            raise _invalid(errors)
        if not await self._permissions.has(user_id, MANAGE, PermissionTarget.global_()):
            raise _denied()
        guild = await self._guilds.get(target.guild_id)
        if guild is None:
            raise NotFoundError(
                "연결되지 않은 서버입니다. 서버 연결을 먼저 하세요.", code="guild_not_connected"
            )
        task = BotTask(
            name=request.name,
            description=request.description,
            task_type=request.task_type,
            target_type=request.target_type,
            schedule_type=request.schedule_type,
            cron_expression=request.cron_expression,
            once_scheduled_at=request.once_scheduled_at,
            result_channel_name=request.result_channel_name,
            is_active=request.is_active,
            guild_id=guild.id,
            guild_target_active=target.is_active,
            guild_target_channel_id=target.channel_id,
            guild_result_disabled=target.result_disabled,
        )
        self._check_task(task)
        if target.channel_id is not None:
            await self._ensure_guild_channel(guild.discord_guild_id, target.channel_id)
        _ensure_once_in_future(task, now)
        async with self._uow:
            await self._tasks.add(task)
            await self._record(user_id, "discord.task.create", task)
        return await self._detail(task, [], now=now)

    async def update_guild_target(
        self, user_id: uuid.UUID, task_id: int, changes: Mapping[str, Any], *, now: datetime
    ) -> TaskDetail:
        """대상 서버 켜기·끄기와 결과 채널 (보낸 칸만, channel_id null = 작업의 채널 이름)."""
        task, _ = await self._load(task_id)
        if not task.is_guild_task or task.guild_id is None:
            raise _invalid(["기수 대상 작업에는 대상 서버가 없습니다."])
        if not await self._permissions.has(user_id, MANAGE, PermissionTarget.global_()):
            raise _denied()
        if "is_active" in changes:
            task.guild_target_active = bool(changes["is_active"])
        if "channel_id" in changes:
            channel_id = changes["channel_id"]
            if channel_id is not None:
                guild = (await self._guilds.list_by_ids([task.guild_id]))[0]
                await self._ensure_guild_channel(guild.discord_guild_id, channel_id)
            task.guild_target_channel_id = channel_id
        if changes.get("result_disabled") is not None:
            task.guild_result_disabled = bool(changes["result_disabled"])
            if task.guild_result_disabled:
                task.guild_target_channel_id = None
        if task.guild_result_disabled and task.guild_target_channel_id is not None:
            raise _invalid(["결과를 남기지 않는 서버에는 결과 채널을 지정할 수 없습니다."])
        async with self._uow:
            await self._tasks.save(task)
            await self._record(user_id, "discord.task.guild_target_update", task)
        return await self._detail(task, [], now=now)

    async def _ensure_guild_channel(self, guild_id: str, channel_id: str) -> None:
        if channel_id not in await self._channels.text_channel_ids(guild_id):
            raise BusinessRuleViolation(
                "고른 채널이 대상 서버의 텍스트 채널이 아닙니다.", code="invalid_target_channel"
            )

    # ------------------------------------------------------------------ 대상 기수
    async def upsert_target(
        self,
        user_id: uuid.UUID,
        task_id: int,
        cohort_id: uuid.UUID,
        request: TargetUpsert,
        *,
        now: datetime,
    ) -> TargetView:
        task, _ = await self._load(task_id)
        _ensure_cohort_task(task)
        cohort = await self._cohort(cohort_id)
        if not await self._permissions.has(user_id, MANAGE, PermissionTarget.cohort(cohort_id)):
            raise _denied()
        existing = await self._targets.get(_id(task), cohort_id)
        target = existing or TaskTarget(bot_task_id=_id(task), cohort_id=cohort_id)
        target.is_active = request.is_active
        if request.values is not UNSET:
            target.message_values = dict(request.values) if request.values else None
        if request.channel_id is not UNSET:
            target.target_channel_id = request.channel_id
        if request.result_disabled is not None:
            target.result_disabled = request.result_disabled
            if request.result_disabled:
                target.target_channel_id = None
        if not task.is_message and request.values not in (UNSET, None):
            raise _invalid(["역할부여 작업에는 메시지 설정을 지정할 수 없습니다."])
        await self._check_target(
            task, target, cohort, check_channel=request.channel_id is not UNSET
        )
        async with self._uow:
            if existing is None:
                await self._targets.add_many([target])
            else:
                await self._targets.save(target)
            await self._record(user_id, "discord.task.target_upsert", task, cohort_id=cohort_id)
        return (await self._target_views(task, [target], now=now))[0]

    async def delete_target(self, user_id: uuid.UUID, task_id: int, cohort_id: uuid.UUID) -> None:
        task, _ = await self._load(task_id)
        _ensure_cohort_task(task)
        if not await self._permissions.has(user_id, MANAGE, PermissionTarget.cohort(cohort_id)):
            raise _denied()
        target = await self._targets.get(_id(task), cohort_id)
        if target is None or target.id is None:
            raise NotFoundError("기수에 지정되지 않은 작업입니다.", code="task_target_not_found")
        if await self._targets.has_running_executions(target.id):
            raise _running()
        async with self._uow:
            await self._targets.delete(target)
            await self._record(user_id, "discord.task.target_delete", task, cohort_id=cohort_id)

    # ------------------------------------------------------------------ 내부
    async def _load(self, task_id: int) -> tuple[BotTask, list[TaskTarget]]:
        task = await self._tasks.get(task_id)
        if task is None:
            raise NotFoundError("봇 작업을 찾을 수 없습니다.", code="bot_task_not_found")
        return task, await self._targets.list_by_task(task_id)

    async def _cohort(self, cohort_id: uuid.UUID) -> TaskCohort:
        found = await self._cohorts.get_many([cohort_id])
        if cohort_id not in found:
            raise NotFoundError("기수를 찾을 수 없습니다.", code="cohort_not_found")
        return found[cohort_id]

    async def _require(
        self, user_id: uuid.UUID, task: BotTask, targets: Sequence[TaskTarget], *, manage: bool
    ) -> None:
        if manage:
            await self._require_manage(user_id, task, [t.cohort_id for t in targets])
            return
        has = self._permissions.has
        if task.target_type is not DiscordGuildType.COHORT:
            if not await has(user_id, READ, PermissionTarget.global_()):
                raise _denied()
            return
        if not task.is_message:
            if not await has(user_id, READ, PermissionTarget.any_scope()):
                raise _denied()
            return
        if await has(user_id, READ, PermissionTarget.global_()):
            return
        for target in targets:
            if await has(user_id, READ, PermissionTarget.cohort(target.cohort_id)):
                return
        raise _denied()

    async def _require_manage(
        self, user_id: uuid.UUID, task: BotTask, cohort_ids: Sequence[uuid.UUID]
    ) -> None:
        """역할부여·서버 대상 작업 정의는 전체만, 메시지 작업은 대상 기수 전부(없으면 전체)."""
        has = self._permissions.has
        if not task.is_message or task.target_type is not DiscordGuildType.COHORT or not cohort_ids:
            if not await has(user_id, MANAGE, PermissionTarget.global_()):
                raise _denied()
            return
        for cohort_id in cohort_ids:
            if not await has(user_id, MANAGE, PermissionTarget.cohort(cohort_id)):
                raise _denied("권한 범위 밖의 기수가 대상에 있습니다.")

    def _check_task(self, task: BotTask) -> None:
        errors = [*task_errors(task), *message_errors(task)]
        if errors:
            raise _invalid(errors)
        missing = missing_values(task.message_variables, task.message_values, VariableInput.TASK)
        if task.is_message and missing:
            raise BusinessRuleViolation(
                f"작업 공통 변수 값을 입력하세요: {', '.join(missing)}",
                code="message_value_required",
            )

    async def _check_target(
        self, task: BotTask, target: TaskTarget, cohort: TaskCohort, *, check_channel: bool = True
    ) -> None:
        if task.is_message:
            if target.result_disabled:
                raise _invalid(["결과 채널 설정은 역할부여 작업에만 지정할 수 있습니다."])
            errors = value_errors(
                task.message_variables, target.message_values, VariableInput.COHORT
            )
            if errors:
                raise _invalid(errors)
            _ensure_in_template_scope(task, cohort)
            missing = missing_values(
                task.message_variables, target.message_values, VariableInput.COHORT
            )
            if missing:
                raise BusinessRuleViolation(
                    f"{cohort.label}의 대상 기수별 변수 값을 입력하세요: {', '.join(missing)}",
                    code="message_value_required",
                )
        elif target.message_values:
            raise _invalid(["역할부여 작업의 대상 기수에는 변수 값을 지정할 수 없습니다."])
        if target.result_disabled and target.target_channel_id is not None:
            raise _invalid(["결과를 남기지 않는 기수에는 결과 채널을 지정할 수 없습니다."])
        if check_channel and target.target_channel_id is not None:
            await self._ensure_text_channel(cohort, target.target_channel_id)

    async def _ensure_text_channel(self, cohort: TaskCohort, channel_id: str) -> None:
        if cohort.discord_guild_id is None:
            raise BusinessRuleViolation(
                f"{cohort.label}에 연결된 디스코드 서버가 없어 채널을 고를 수 없습니다.",
                code="invalid_target_channel",
            )
        if channel_id not in await self._channels.text_channel_ids(cohort.discord_guild_id):
            raise BusinessRuleViolation(
                f"고른 채널이 {cohort.label} 서버의 텍스트 채널이 아닙니다.",
                code="invalid_target_channel",
            )

    async def _detail(
        self, task: BotTask, targets: Sequence[TaskTarget], *, now: datetime
    ) -> TaskDetail:
        guild_target = None
        if task.guild_id is not None and task.id is not None:
            guild = (await self._guilds.list_by_ids([task.guild_id]))[0]
            last = (await self._tasks.latest_guild_executions([task.id])).get(task.id)
            runs = next_runs(task, now=now, count=1)
            guild_target = GuildTargetView(
                guild_id=guild.discord_guild_id,
                guild_type=guild.guild_type,
                is_active=task.guild_target_active,
                target_channel_id=task.guild_target_channel_id,
                result_disabled=task.guild_result_disabled,
                next_send_at=runs[0]
                if runs and task.is_active and task.guild_target_active
                else None,
                last_execution=last,
            )
        return TaskDetail(
            task=task,
            targets=await self._target_views(task, targets, now=now),
            guild_target=guild_target,
        )

    async def _target_views(
        self, task: BotTask, targets: Sequence[TaskTarget], *, now: datetime
    ) -> list[TargetView]:
        cohorts = await self._cohorts.get_many({t.cohort_id for t in targets})
        latest = await self._targets.latest_executions(list(targets))
        views: list[TargetView] = []
        for target in targets:
            cohort = cohorts.get(target.cohort_id)
            if cohort is None:
                continue
            last = latest.get(target.id) if target.id is not None else None
            status = target_status(
                task, cohort.schedule, now=now, last_execution_status=last.status if last else None
            )
            upcoming = (
                next_send_at(task, cohort.schedule, now=now)
                if status is not TargetStatus.ENDED
                else None
            )
            views.append(TargetView(target, cohort, status, upcoming, last))
        return views

    async def _record(
        self, actor_id: uuid.UUID, action: str, task: BotTask, *, cohort_id: uuid.UUID | None = None
    ) -> None:
        after: dict[str, Any] = {
            "task_id": task.id,
            "name": task.name,
            "task_type": task.task_type.value,
            "schedule_type": task.schedule_type.value,
            "cron_expression": task.cron_expression,
            "once_scheduled_at": task.once_scheduled_at.isoformat()
            if task.once_scheduled_at
            else None,
            "is_active": task.is_active,
        }
        if cohort_id is not None:
            after["cohort_id"] = str(cohort_id)
        await self._audit.record(
            actor_user_id=actor_id,
            action=action,
            target_type="discord_bot_task",
            target_id=None,
            after=after,
        )


def _id(task: BotTask) -> int:
    if task.id is None:  # 저장한 작업만 온다
        raise RuntimeError("저장하지 않은 작업입니다.")
    return task.id


def _ensure_cohort_task(task: BotTask) -> None:
    if task.target_type is not DiscordGuildType.COHORT:
        raise _invalid(["서버 대상 작업에는 기수를 지정할 수 없습니다."])


def _ensure_once_in_future(task: BotTask, now: datetime) -> None:
    once = task.once_scheduled_at
    if task.schedule_type is BotTaskScheduleType.ONCE and once is not None and once <= now:
        raise BusinessRuleViolation(
            "1회 실행 시각은 현재 이후여야 합니다.", code="once_scheduled_in_past"
        )


def _ensure_in_template_scope(task: BotTask, cohort: TaskCohort) -> None:
    """복사한 템플릿 범위 밖 기수는 대상으로 지정할 수 없다 (직접 입력·전체 템플릿은 제한 없음)."""
    outside = (task.template_cohort_id is not None and cohort.id != task.template_cohort_id) or (
        task.template_bootcamp_id is not None and cohort.bootcamp_id != task.template_bootcamp_id
    )
    if outside:
        raise ConflictError(
            f"템플릿 범위 밖의 기수는 대상으로 지정할 수 없습니다: {cohort.label}",
            code="target_out_of_template_scope",
        )
