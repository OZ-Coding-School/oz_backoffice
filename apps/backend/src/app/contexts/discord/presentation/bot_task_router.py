"""기수 대상 봇 작업 정의·대상 기수 API (decisions G9·G12·G14, 계획 DB-6a).

GET    /admin/discord/bot-tasks                                  목록 (종류·대상 종류·사용 여부)
POST   /admin/discord/bot-tasks                                  등록 (대상 기수와 함께)
GET    /admin/discord/bot-tasks/{task_id}                        상세 (대상 기수 상태·다음 실행)
PATCH  /admin/discord/bot-tasks/{task_id}                        보낸 칸만 수정
DELETE /admin/discord/bot-tasks/{task_id}                        삭제 (대상·실행 이력 함께)
GET    /admin/discord/bot-tasks/{task_id}/next-runs              다음 실행 5개
PUT    /admin/discord/bot-tasks/{task_id}/cohorts/{cohort_id}    대상 기수 추가·on/off·값·채널
DELETE /admin/discord/bot-tasks/{task_id}/cohorts/{cohort_id}    대상 기수 해제
GET    /admin/discord/cohorts/{cohort_id}/bot-tasks              기수에 지정된 작업
PATCH  /admin/discord/bot-tasks/{task_id}/guild-target           서버 대상 작업의 대상 서버

작업 종류·대상 기수 범위별 권한은 서비스가 본다(G9). 즉시 발송은 DB-7(G14).
"""

import uuid
from datetime import date, datetime
from typing import Annotated, Any, Self, cast

from fastapi import APIRouter, Depends, Query, Request, Response, status
from pydantic import BaseModel, Field, model_validator

from app.contexts.access.application.permissions import PermissionChecker
from app.contexts.access.presentation.dependencies import (
    get_permission_checker,
    require_permission,
)
from app.contexts.audit.application.recorder import AuditRecorder
from app.contexts.discord.application.bot_tasks import (
    UNSET,
    BotTaskService,
    GuildTargetInput,
    GuildTargetView,
    StatusCounts,
    TargetInput,
    TargetUpsert,
    TargetView,
    TaskCohort,
    TaskCohorts,
    TaskCreate,
    TaskDetail,
)
from app.contexts.discord.application.executions import ExecutionService
from app.contexts.discord.application.guild_resources import GuildResourceService
from app.contexts.discord.application.message_templates import MessageTemplateService
from app.contexts.discord.domain.enums import (
    BotTaskScheduleType,
    BotTaskType,
    CohortStage,
    DiscordGuildType,
    ExecutionStatus,
)
from app.contexts.discord.domain.tasks import BotTask, TargetStatus
from app.contexts.discord.infrastructure.repositories import TortoiseConnectedGuildRepository
from app.contexts.discord.infrastructure.tasks import (
    TortoiseBotTaskRepository,
    TortoiseTaskTargetRepository,
)
from app.contexts.discord.presentation.execution_router import get_execution_service
from app.contexts.discord.presentation.guild_resource_router import get_resource_service
from app.contexts.discord.presentation.message_template_router import (
    DiscordMessageVariable,
    get_template_service,
)
from app.contexts.identity.domain.entities import User
from app.core.clock import Clock
from app.core.dependencies import get_clock
from app.core.pagination import Page
from app.core.uow import UnitOfWork

router = APIRouter(prefix="/admin/discord", tags=["admin-discord"])

Reader = Annotated[User, Depends(require_permission("discord.task.read", any_scope=True))]
Manager = Annotated[User, Depends(require_permission("discord.task.manage", any_scope=True))]
ChannelName = Annotated[str, Field(min_length=1, max_length=50)]
Snowflake = Annotated[str, Field(pattern=r"^\d{1,32}$")]
VariableValues = dict[str, Annotated[str, Field(max_length=500)]]


def get_bot_task_service(
    request: Request,
    checker: Annotated[PermissionChecker, Depends(get_permission_checker)],
    templates: Annotated[MessageTemplateService, Depends(get_template_service)],
    resources: Annotated[GuildResourceService, Depends(get_resource_service)],
    executions: Annotated[ExecutionService, Depends(get_execution_service)],
) -> BotTaskService:
    return BotTaskService(
        tasks=TortoiseBotTaskRepository(),
        targets=TortoiseTaskTargetRepository(),
        cohorts=cast("TaskCohorts", request.app.state.discord_task_cohorts),
        templates=templates,
        channels=resources,
        guilds=TortoiseConnectedGuildRepository(),
        permissions=checker,
        audit=cast("AuditRecorder", request.app.state.audit_recorder),
        uow=UnitOfWork(),
        executions=executions,
    )


ServiceDep = Annotated[BotTaskService, Depends(get_bot_task_service)]
ClockDep = Annotated[Clock, Depends(get_clock)]


# ------------------------------------------------------------------ 요청
class DiscordTaskTargetInput(BaseModel):
    """등록 때 함께 지정하는 대상 기수."""

    cohort_id: uuid.UUID
    is_active: bool = True
    values: VariableValues | None = Field(default=None, description="메시지: 대상 기수별 변수 값")
    channel_id: Snowflake | None = Field(
        default=None, description="메시지: 보낼 채널 / 역할부여: 결과 채널 (직접 선택)"
    )
    result_disabled: bool = Field(default=False, description="역할부여: 결과를 채널에 남기지 않음")


class DiscordGuildTargetInput(BaseModel):
    """서버 대상 작업의 대상 서버 (작업 대상 종류로 연결된 서버)."""

    guild_id: Snowflake = Field(description="대상 디스코드 서버 ID")
    is_active: bool = True
    channel_id: Snowflake | None = Field(default=None, description="결과 채널 직접 선택")
    result_disabled: bool = Field(default=False, description="결과를 채널에 남기지 않음")


class DiscordGuildTargetUpdateRequest(BaseModel):
    """보낸 칸만 고친다. channel_id null이면 작업의 채널 이름으로 되돌린다."""

    is_active: bool | None = None
    channel_id: Snowflake | None = None
    result_disabled: bool | None = None

    @model_validator(mode="after")
    def _required_not_null(self) -> Self:
        for name in ("is_active", "result_disabled"):
            if name in self.model_fields_set and getattr(self, name) is None:
                raise ValueError(f"{name}은(는) null일 수 없습니다.")
        return self


class DiscordBotTaskCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=300)
    task_type: BotTaskType
    schedule_type: BotTaskScheduleType
    cron_expression: str | None = Field(default=None, max_length=100, description="Asia/Seoul")
    once_scheduled_at: datetime | None = Field(default=None, description="1회 실행 시각 (이후)")
    result_channel_name: ChannelName | None = Field(default=None, description="결과를 남길 채널")
    message_body: str | None = Field(
        default=None, min_length=1, max_length=2000, description="메시지 본문 ({변수}, G12)"
    )
    target_channel_name: ChannelName | None = Field(
        default=None, description="메시지: 기본 채널 이름 (없으면 보낼 때 만든다)"
    )
    template_id: uuid.UUID | None = Field(
        default=None, description="메시지: 쓸 템플릿 (본문·변수 선언·범위 복사)"
    )
    message_values: VariableValues | None = Field(default=None, description="작업 공통 변수 값")
    send_stages: list[CohortStage] | None = Field(
        default=None, description="스케줄링 메시지: 이 단계인 기수에만"
    )
    send_until: date | None = Field(default=None, description="스케줄링 메시지: 발송 종료일")
    is_active: bool = True
    send_immediately: bool = Field(
        default=False,
        description="메시지(ONCE): 등록과 함께 켜진 대상 기수마다 보낸다 (실행 시각 생략, G14)",
    )
    targets: list[DiscordTaskTargetInput] = Field(default_factory=list, max_length=200)
    target_type: DiscordGuildType = Field(
        default=DiscordGuildType.COHORT,
        description="COHORT(대상 기수) / ALUMNI(대상 서버, 역할부여만). 만든 뒤 바꿀 수 없다",
    )
    guild_target: DiscordGuildTargetInput | None = Field(
        default=None, description="서버 대상 작업의 대상 서버"
    )


class DiscordBotTaskUpdateRequest(BaseModel):
    """보낸 칸만 고친다(종류·템플릿·변수 선언은 그대로). null이면 그 설정을 지운다."""

    name: str | None = Field(default=None, min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=300)
    schedule_type: BotTaskScheduleType | None = None
    cron_expression: str | None = Field(default=None, max_length=100)
    once_scheduled_at: datetime | None = None
    result_channel_name: ChannelName | None = None
    message_body: str | None = Field(default=None, min_length=1, max_length=2000)
    target_channel_name: ChannelName | None = None
    message_values: VariableValues | None = None
    send_stages: list[CohortStage] | None = None
    send_until: date | None = None
    is_active: bool | None = None

    @model_validator(mode="after")
    def _required_not_null(self) -> Self:
        for name in ("name", "schedule_type", "is_active"):
            if name in self.model_fields_set and getattr(self, name) is None:
                raise ValueError(f"{name}은(는) null일 수 없습니다.")
        return self


class DiscordTaskTargetUpsertRequest(BaseModel):
    """보내지 않은 values·channel_id·result_disabled는 그대로 둔다(channel_id null = 기본 채널)."""

    is_active: bool = True
    values: VariableValues | None = None
    channel_id: Snowflake | None = None
    result_disabled: bool | None = None


# ------------------------------------------------------------------ 응답
class DiscordTaskCohort(BaseModel):
    id: uuid.UUID
    bootcamp_id: uuid.UUID
    bootcamp_name: str
    cohort_number: int


class DiscordLastExecution(BaseModel):
    id: uuid.UUID
    status: ExecutionStatus
    scheduled_at: datetime | None
    finished_at: datetime | None
    created_at: datetime


class DiscordTaskTargetResponse(BaseModel):
    id: int
    bot_task_id: int
    cohort: DiscordTaskCohort
    is_active: bool
    message_values: dict[str, str] | None
    target_channel_id: str | None
    result_disabled: bool
    status: TargetStatus = Field(description="이 기수의 작업 상태 (대기·진행 중·종료)")
    next_send_at: datetime | None = Field(description="다음 실행(발송) 예정 시각")
    last_execution: DiscordLastExecution | None
    created_at: datetime | None
    updated_at: datetime | None


class DiscordBotTaskResponse(BaseModel):
    id: int
    name: str
    description: str | None
    task_type: BotTaskType
    target_type: DiscordGuildType
    schedule_type: BotTaskScheduleType
    cron_expression: str | None
    once_scheduled_at: datetime | None
    result_channel_name: str | None
    message_body: str | None
    target_channel_name: str | None
    template_id: uuid.UUID | None = Field(description="등록할 때 쓴 템플릿 (지워졌으면 null)")
    template_bootcamp_id: uuid.UUID | None
    template_cohort_id: uuid.UUID | None
    message_variables: list[DiscordMessageVariable]
    message_values: dict[str, str] | None
    send_stages: list[CohortStage] | None
    send_until: date | None
    is_active: bool
    created_at: datetime | None
    updated_at: datetime | None


class DiscordGuildTargetSummary(BaseModel):
    guild_id: str = Field(description="대상 디스코드 서버 ID")
    guild_type: DiscordGuildType
    is_active: bool


class DiscordGuildTargetResponse(DiscordGuildTargetSummary):
    target_channel_id: str | None = Field(
        description="직접 고른 결과 채널 (null이면 작업의 채널 이름)"
    )
    result_disabled: bool
    next_send_at: datetime | None = Field(description="다음 실행 예정 시각 (꺼져 있으면 null)")
    last_execution: DiscordLastExecution | None


class DiscordTargetStatusCounts(BaseModel):
    waiting: int
    in_progress: int
    ended: int


class DiscordBotTaskListItem(DiscordBotTaskResponse):
    target_count: int
    active_target_count: int
    target_status_counts: DiscordTargetStatusCounts
    guild_target: DiscordGuildTargetSummary | None = Field(description="서버 대상 작업의 대상 서버")
    next_run_at: datetime | None = Field(
        description="일정 기준 다음 실행. 꺼졌거나 켜진 대상이 없거나 1회가 지났으면 null (G28)"
    )


class DiscordBotTaskKindCounts(BaseModel):
    ROLE_AUTOMATION: int = Field(description="역할부여(기수 대상)")
    RESERVATION_MESSAGE: int = Field(description="예약 메시지")
    ALUMNI: int = Field(description="수료생 서버 대상")


class DiscordBotTaskPage(Page[DiscordBotTaskListItem]):
    counts: DiscordBotTaskKindCounts = Field(
        description="종류·대상 필터만 빼고 같은 조건의 탭별 건수 (G28)"
    )


class DiscordImmediateExecution(BaseModel):
    id: uuid.UUID
    cohort_id: uuid.UUID | None
    status: ExecutionStatus
    failure_reason: str | None = Field(description="보낼 수 없어 바로 실패한 경우의 사유 코드")


class DiscordBotTaskDetailResponse(DiscordBotTaskResponse):
    targets: list[DiscordTaskTargetResponse] = Field(
        description="대상 기수 (서버 대상이면 빈 목록)"
    )
    guild_target: DiscordGuildTargetResponse | None = Field(
        description="대상 서버 (기수 대상이면 null)"
    )
    executions: list[DiscordImmediateExecution] = Field(
        default_factory=list, description="즉시 발송으로 만든 실행 (등록 응답에만)"
    )


class DiscordNextRunsResponse(BaseModel):
    items: list[datetime]


class DiscordCohortTaskItem(BaseModel):
    target_id: int
    is_active: bool
    task: DiscordBotTaskResponse


class DiscordCohortTaskListResponse(BaseModel):
    items: list[DiscordCohortTaskItem]


def _task_fields(task: BotTask) -> dict[str, Any]:
    return {
        "id": task.id,
        "name": task.name,
        "description": task.description,
        "task_type": task.task_type,
        "target_type": task.target_type,
        "schedule_type": task.schedule_type,
        "cron_expression": task.cron_expression,
        "once_scheduled_at": task.once_scheduled_at,
        "result_channel_name": task.result_channel_name,
        "message_body": task.message_body,
        "target_channel_name": task.target_channel_name,
        "template_id": task.template_id,
        "template_bootcamp_id": task.template_bootcamp_id,
        "template_cohort_id": task.template_cohort_id,
        "message_variables": [
            DiscordMessageVariable(
                name=v.name,
                type=v.type,
                input=v.input,
                default=v.default,
                options=list(v.options),
                description=v.description,
            )
            for v in task.message_variables
        ],
        "message_values": task.message_values,
        "send_stages": task.send_stages,
        "send_until": task.send_until,
        "is_active": task.is_active,
        "created_at": task.created_at,
        "updated_at": task.updated_at,
    }


def _cohort(c: TaskCohort) -> DiscordTaskCohort:
    return DiscordTaskCohort(
        id=c.id,
        bootcamp_id=c.bootcamp_id,
        bootcamp_name=c.bootcamp_name,
        cohort_number=c.cohort_number,
    )


def _target(view: TargetView) -> DiscordTaskTargetResponse:
    t, last = view.target, view.last_execution
    return DiscordTaskTargetResponse(
        id=t.id or 0,
        bot_task_id=t.bot_task_id,
        cohort=_cohort(view.cohort),
        is_active=t.is_active,
        message_values=t.message_values,
        target_channel_id=t.target_channel_id,
        result_disabled=t.result_disabled,
        status=view.status,
        next_send_at=view.next_send_at,
        last_execution=DiscordLastExecution(
            id=last.id,
            status=last.status,
            scheduled_at=last.scheduled_at,
            finished_at=last.finished_at,
            created_at=last.created_at,
        )
        if last
        else None,
        created_at=t.created_at,
        updated_at=t.updated_at,
    )


def _last(last: Any) -> DiscordLastExecution | None:
    if last is None:
        return None
    return DiscordLastExecution(
        id=last.id,
        status=last.status,
        scheduled_at=last.scheduled_at,
        finished_at=last.finished_at,
        created_at=last.created_at,
    )


def _guild_target(view: GuildTargetView | None) -> DiscordGuildTargetResponse | None:
    if view is None:
        return None
    return DiscordGuildTargetResponse(
        guild_id=view.guild_id,
        guild_type=view.guild_type,
        is_active=view.is_active,
        target_channel_id=view.target_channel_id,
        result_disabled=view.result_disabled,
        next_send_at=view.next_send_at,
        last_execution=_last(view.last_execution),
    )


def _detail(detail: TaskDetail) -> DiscordBotTaskDetailResponse:
    return DiscordBotTaskDetailResponse(
        **_task_fields(detail.task),
        targets=[_target(v) for v in detail.targets],
        guild_target=_guild_target(detail.guild_target),
        executions=[
            DiscordImmediateExecution(
                id=e.id,
                cohort_id=e.cohort_id,
                status=e.status,
                failure_reason=e.failure_reason.value if e.failure_reason else None,
            )
            for e in detail.executions
        ],
    )


def _counts(c: StatusCounts) -> DiscordTargetStatusCounts:
    return DiscordTargetStatusCounts(waiting=c.waiting, in_progress=c.in_progress, ended=c.ended)


# ------------------------------------------------------------------ 라우트
@router.get("/bot-tasks", response_model=DiscordBotTaskPage)
async def list_tasks(
    user: Reader,
    service: ServiceDep,
    clock: ClockDep,
    task_type: BotTaskType | None = None,
    target_type: DiscordGuildType | None = None,
    is_active: bool | None = None,
    q: Annotated[str | None, Query(max_length=50, description="이름 부분 일치 (G28)")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> DiscordBotTaskPage:
    """최근 등록 순. 역할부여 작업 + 범위 안 대상 기수가 있는 메시지 작업(전체 범위면 모두).
    `counts`는 종류·대상 필터만 뺀 탭별 건수."""
    listed = await service.list_tasks(
        user.id,
        task_type=task_type,
        target_type=target_type,
        is_active=is_active,
        query=q,
        now=clock.now(),
        limit=limit,
        offset=offset,
    )
    return DiscordBotTaskPage(
        items=[
            DiscordBotTaskListItem(
                **_task_fields(s.task),
                target_count=s.target_count,
                active_target_count=s.active_target_count,
                target_status_counts=_counts(s.status_counts),
                guild_target=DiscordGuildTargetSummary(
                    guild_id=s.guild.discord_guild_id,
                    guild_type=s.guild.guild_type,
                    is_active=s.task.guild_target_active,
                )
                if s.guild
                else None,
                next_run_at=s.next_run_at,
            )
            for s in listed.items
        ],
        total=listed.total,
        limit=limit,
        offset=offset,
        counts=DiscordBotTaskKindCounts(**listed.counts),
    )


@router.post(
    "/bot-tasks", response_model=DiscordBotTaskDetailResponse, status_code=status.HTTP_201_CREATED
)
async def create_task(
    user: Manager, service: ServiceDep, clock: ClockDep, body: DiscordBotTaskCreateRequest
) -> DiscordBotTaskDetailResponse:
    request = TaskCreate(
        name=body.name.strip(),
        task_type=body.task_type,
        schedule_type=body.schedule_type,
        description=body.description,
        cron_expression=body.cron_expression,
        once_scheduled_at=body.once_scheduled_at,
        result_channel_name=body.result_channel_name,
        message_body=body.message_body,
        target_channel_name=body.target_channel_name,
        template_id=body.template_id,
        message_values=body.message_values,
        send_stages=body.send_stages,
        send_until=body.send_until,
        is_active=body.is_active,
        send_immediately=body.send_immediately,
        target_type=body.target_type,
        guild_target=GuildTargetInput(
            guild_id=body.guild_target.guild_id,
            is_active=body.guild_target.is_active,
            channel_id=body.guild_target.channel_id,
            result_disabled=body.guild_target.result_disabled,
        )
        if body.guild_target
        else None,
        targets=[
            TargetInput(
                cohort_id=t.cohort_id,
                is_active=t.is_active,
                values=t.values,
                channel_id=t.channel_id,
                result_disabled=t.result_disabled,
            )
            for t in body.targets
        ],
    )
    return _detail(await service.create_task(user.id, request, now=clock.now()))


@router.get("/bot-tasks/{task_id}", response_model=DiscordBotTaskDetailResponse)
async def get_task(
    user: Reader, service: ServiceDep, clock: ClockDep, task_id: int
) -> DiscordBotTaskDetailResponse:
    return _detail(await service.get_task(user.id, task_id, now=clock.now()))


@router.patch("/bot-tasks/{task_id}", response_model=DiscordBotTaskDetailResponse)
async def update_task(
    user: Manager,
    service: ServiceDep,
    clock: ClockDep,
    task_id: int,
    body: DiscordBotTaskUpdateRequest,
) -> DiscordBotTaskDetailResponse:
    changes = body.model_dump(exclude_unset=True)
    return _detail(await service.update_task(user.id, task_id, changes, now=clock.now()))


@router.delete("/bot-tasks/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_task(user: Manager, service: ServiceDep, task_id: int) -> Response:
    await service.delete_task(user.id, task_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/bot-tasks/{task_id}/next-runs", response_model=DiscordNextRunsResponse)
async def next_runs(
    user: Reader, service: ServiceDep, clock: ClockDep, task_id: int
) -> DiscordNextRunsResponse:
    """기수 일정과 관계없는 다음 실행 5개 (cron 해석 확인용, 1회 작업은 하나)."""
    return DiscordNextRunsResponse(items=await service.next_runs(user.id, task_id, now=clock.now()))


@router.put("/bot-tasks/{task_id}/cohorts/{cohort_id}", response_model=DiscordTaskTargetResponse)
async def upsert_target(
    user: Manager,
    service: ServiceDep,
    clock: ClockDep,
    task_id: int,
    cohort_id: uuid.UUID,
    body: DiscordTaskTargetUpsertRequest,
) -> DiscordTaskTargetResponse:
    """대상 기수 추가·on/off·대상 기수별 값·채널 (메시지는 템플릿 범위 안만)."""
    sent = body.model_fields_set
    request = TargetUpsert(
        is_active=body.is_active,
        values=body.values if "values" in sent else UNSET,
        channel_id=body.channel_id if "channel_id" in sent else UNSET,
        result_disabled=body.result_disabled,
    )
    view = await service.upsert_target(user.id, task_id, cohort_id, request, now=clock.now())
    return _target(view)


@router.delete("/bot-tasks/{task_id}/cohorts/{cohort_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_target(
    user: Manager, service: ServiceDep, task_id: int, cohort_id: uuid.UUID
) -> Response:
    await service.delete_target(user.id, task_id, cohort_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/cohorts/{cohort_id}/bot-tasks", response_model=DiscordCohortTaskListResponse)
async def list_cohort_tasks(
    user: Reader, service: ServiceDep, cohort_id: uuid.UUID
) -> DiscordCohortTaskListResponse:
    items = await service.list_cohort_tasks(user.id, cohort_id)
    return DiscordCohortTaskListResponse(
        items=[
            DiscordCohortTaskItem(
                target_id=i.target.id or 0,
                is_active=i.target.is_active,
                task=DiscordBotTaskResponse(**_task_fields(i.task)),
            )
            for i in items
        ]
    )


@router.patch("/bot-tasks/{task_id}/guild-target", response_model=DiscordBotTaskDetailResponse)
async def update_guild_target(
    user: Manager,
    service: ServiceDep,
    clock: ClockDep,
    task_id: int,
    body: DiscordGuildTargetUpdateRequest,
) -> DiscordBotTaskDetailResponse:
    """서버 대상 작업의 대상 서버 켜기·끄기와 결과 채널 (데이터 범위 전체만)."""
    changes = body.model_dump(exclude_unset=True)
    return _detail(await service.update_guild_target(user.id, task_id, changes, now=clock.now()))
