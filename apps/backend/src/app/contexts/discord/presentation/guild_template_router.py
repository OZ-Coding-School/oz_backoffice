"""기수 서버 템플릿 API (decisions G9·G18, 계획 DB-9a).

GET    /admin/discord/guild-templates                     목록 (공통 → 과정, 이름순)
POST   /admin/discord/guild-templates                     추가 (과정은 만든 뒤 바꿀 수 없음)
GET    /admin/discord/guild-templates/{template_id}       상세
PUT    /admin/discord/guild-templates/{template_id}       이름·설명·구성 통째로
DELETE /admin/discord/guild-templates/{template_id}       삭제 (적용 이력은 남음)
GET    /admin/discord/cohorts/{cohort_id}/guild-templates 기수에 쓸 수 있는 템플릿
POST   /admin/discord/guild-template-expansions           저장 전 구성 펼쳐 보기 (DB-9g)
POST   /admin/discord/cohorts/{cohort_id}/guild-template-plans 적용 미리보기 (DB-9b)
POST   /admin/discord/cohorts/{cohort_id}/guild-template-applications 적용 요청 202 (DB-9c)
GET    /admin/discord/cohorts/{cohort_id}/guild-template-applications 적용 이력
GET    /admin/discord/guild-template-applications/{application_id} 적용 상세·항목별 결과
"""

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal, cast

import httpx
from fastapi import APIRouter, Depends, Query, Request, Response, status
from pydantic import BaseModel, Field

from app.contexts.access.application.permissions import PermissionChecker
from app.contexts.access.presentation.dependencies import (
    get_permission_checker,
    get_user_queries,
    require_permission,
)
from app.contexts.audit.application.recorder import AuditRecorder
from app.contexts.discord.application.bot_tasks import TaskCohorts
from app.contexts.discord.application.guild_template_applications import (
    ApplicationDispatcher,
    TemplateApplicationService,
)
from app.contexts.discord.application.guild_templates import (
    Actor,
    ExpansionResult,
    GuildTemplateService,
    TemplateView,
)
from app.contexts.discord.application.message_templates import MessageContexts
from app.contexts.discord.domain.enums import GuildTemplateApplicationStatus
from app.contexts.discord.domain.guild_template_applications import (
    TemplateApplication,
    input_from_json,
)
from app.contexts.discord.domain.guild_template_plan import (
    ApplyInput,
    OverwriteSpec,
    PlanItem,
    RepeatValue,
)
from app.contexts.discord.domain.guild_templates import (
    TemplateContent,
    content_from_json,
    content_to_json,
)
from app.contexts.discord.domain.permissions import DiscordPermission
from app.contexts.discord.infrastructure.discord_gateway import RestGuildGateway
from app.contexts.discord.infrastructure.guild_template_applications import (
    TortoiseTemplateApplicationRepository,
)
from app.contexts.discord.infrastructure.guild_templates import TortoiseGuildTemplateRepository
from app.contexts.identity.application.auth_service import UserQueries
from app.contexts.identity.domain.entities import User
from app.core.clock import Clock
from app.core.config import Settings
from app.core.dependencies import get_app_settings, get_clock, get_http_client
from app.core.messaging import build_discord
from app.core.pagination import Page
from app.core.uow import UnitOfWork

router = APIRouter(prefix="/admin/discord", tags=["admin-discord"])

Reader = Annotated[User, Depends(require_permission("discord.guild_template.read", any_scope=True))]
Manager = Annotated[
    User, Depends(require_permission("discord.guild_template.manage", any_scope=True))
]
Key = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,29}$")]
VarName = Annotated[str, Field(min_length=1, max_length=20)]
Text = Annotated[str, Field(min_length=1, max_length=100)]
OverwriteState = Literal["allow", "deny", "inherit"]


def _service(
    request: Request, checker: PermissionChecker, discord: RestGuildGateway | None = None
) -> GuildTemplateService:
    return GuildTemplateService(
        cohorts=cast("TaskCohorts", request.app.state.discord_task_cohorts),
        discord=discord,
        templates=TortoiseGuildTemplateRepository(),
        contexts=cast("MessageContexts", request.app.state.discord_message_contexts),
        permissions=checker,
        audit=cast("AuditRecorder", request.app.state.audit_recorder),
        uow=UnitOfWork(),
    )


def get_guild_template_service(
    request: Request, checker: Annotated[PermissionChecker, Depends(get_permission_checker)]
) -> GuildTemplateService:
    """템플릿 CRUD — Discord를 부르지 않는다."""
    return _service(request, checker)


def get_guild_template_planner(
    request: Request,
    checker: Annotated[PermissionChecker, Depends(get_permission_checker)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    http: Annotated[httpx.AsyncClient, Depends(get_http_client)],
) -> GuildTemplateService:
    """미리보기·적용 — 서버의 지금 상태를 Discord에서 읽는다."""
    setup = build_discord(settings, http)
    return _service(request, checker, RestGuildGateway(setup.client) if setup.client else None)


ServiceDep = Annotated[GuildTemplateService, Depends(get_guild_template_service)]
PlannerDep = Annotated[GuildTemplateService, Depends(get_guild_template_planner)]


def get_template_application_service(
    request: Request,
    checker: Annotated[PermissionChecker, Depends(get_permission_checker)],
    planner: PlannerDep,
    clock: Annotated[Clock, Depends(get_clock)],
) -> TemplateApplicationService:
    return TemplateApplicationService(
        planner=planner,
        applications=TortoiseTemplateApplicationRepository(),
        cohorts=cast("TaskCohorts", request.app.state.discord_task_cohorts),
        permissions=checker,
        audit=cast("AuditRecorder", request.app.state.audit_recorder),
        uow=UnitOfWork(),
        dispatcher=cast(
            "ApplicationDispatcher", request.app.state.discord_template_application_dispatcher
        ),
        now=clock.now,
    )


ApplicationDep = Annotated[TemplateApplicationService, Depends(get_template_application_service)]
UsersDep = Annotated[UserQueries, Depends(get_user_queries)]


# ------------------------------------------------------------------ 구성 (content)
class DiscordTemplateVariable(BaseModel):
    """사용자 변수 — 이름에서 {이름}으로 쓰고 적용할 때 값을 넣는다(기본값이 없으면 필수)."""

    name: VarName
    default: Annotated[str, Field(max_length=100)] | None = None


class DiscordTemplateRepeatSet(BaseModel):
    """여러 개 만들기 (G31). RANGE = 숫자 범위(이름에 `{이름 번호}`), LIST = 값 목록(`{이름}`)."""

    key: Key
    label: Annotated[str, Field(min_length=1, max_length=20)]
    kind: Literal["RANGE", "LIST"] = "RANGE"
    default_start: int = Field(default=1, ge=1, le=999, description="숫자 범위 기본 시작 번호")
    default_end: int = Field(default=1, ge=1, le=999, description="숫자 범위 기본 끝 번호")
    default_values: list[Annotated[str, Field(max_length=100)]] = Field(
        default_factory=list, max_length=20, description="값 목록 기본 값들"
    )


class DiscordTemplateOverwrite(BaseModel):
    role: Annotated[str, Field(min_length=1, max_length=100)] = Field(
        description="템플릿 역할 키, @everyone, 또는 서버에 있는 역할 이름"
    )
    view_channel: OverwriteState = "inherit"
    send_messages: OverwriteState = "inherit"


class DiscordTemplateRole(BaseModel):
    key: Key
    name: Text
    color: Annotated[str, Field(pattern=r"^#[0-9A-Fa-f]{6}$")] | None = None
    hoist: bool = False
    mentionable: bool = False
    permissions: list[DiscordPermission] = Field(default_factory=list)
    range_repeat: Key | None = Field(default=None, description="숫자 범위 여러 개 만들기 키")
    list_repeat: Key | None = Field(default=None, description="값 목록 여러 개 만들기 키")


class DiscordTemplateOwnRole(BaseModel):
    """여러 개 만드는 카테고리·채널의 전용 역할 — 항목과 같은 값으로 만들어진다 (G31)."""

    key: Key
    name: Text
    color: Annotated[str, Field(pattern=r"^#[0-9A-Fa-f]{6}$")] | None = None
    hoist: bool = False
    mentionable: bool = False
    permissions: list[DiscordPermission] = Field(default_factory=list)


class DiscordTemplateChannel(BaseModel):
    type: Literal["TEXT", "VOICE"] = "TEXT"
    name: Text
    topic: Annotated[str, Field(max_length=1024)] | None = None
    sync_permissions: bool = False
    overwrites: list[DiscordTemplateOverwrite] = Field(default_factory=list, max_length=20)
    range_repeat: Key | None = None
    list_repeat: Key | None = None
    own_role: DiscordTemplateOwnRole | None = None


class DiscordTemplateCategory(BaseModel):
    key: Key
    name: Text
    overwrites: list[DiscordTemplateOverwrite] = Field(default_factory=list, max_length=20)
    channels: list[DiscordTemplateChannel] = Field(default_factory=list, max_length=50)
    range_repeat: Key | None = None
    list_repeat: Key | None = None
    own_role: DiscordTemplateOwnRole | None = None


class DiscordGuildTemplateContent(BaseModel):
    variables: list[DiscordTemplateVariable] = Field(default_factory=list, max_length=10)
    repeat_sets: list[DiscordTemplateRepeatSet] = Field(default_factory=list, max_length=10)
    roles: list[DiscordTemplateRole] = Field(default_factory=list, max_length=50)
    everyone_permissions: list[DiscordPermission] | None = Field(
        default=None, description="@everyone 권한 (없으면 건드리지 않음)"
    )
    categories: list[DiscordTemplateCategory] = Field(default_factory=list, max_length=20)
    channels: list[DiscordTemplateChannel] = Field(default_factory=list, max_length=50)

    def domain(self) -> TemplateContent:
        return content_from_json(self.model_dump(mode="json"))


class DiscordGuildTemplateRequest(BaseModel):
    name: Annotated[str, Field(min_length=1, max_length=50)]
    description: Annotated[str, Field(max_length=300)] | None = None
    content: DiscordGuildTemplateContent


class DiscordGuildTemplateCreateRequest(DiscordGuildTemplateRequest):
    bootcamp_id: uuid.UUID | None = Field(
        description="null이면 모든 과정에서 쓰는 공통 템플릿 (데이터 범위 전체만)"
    )


class DiscordGuildTemplateCounts(BaseModel):
    roles: int
    categories: int
    channels: int
    repeat_sets: int


class DiscordGuildTemplateSummary(BaseModel):
    id: uuid.UUID
    bootcamp_id: uuid.UUID | None = Field(description="null이면 공통 템플릿")
    bootcamp_name: str | None = Field(description="과정 이름, 공통이면 null (G30)")
    name: str
    description: str | None
    counts: DiscordGuildTemplateCounts = Field(description="펼치기 전 개수")
    applied_cohort_count: int
    created_at: datetime | None
    updated_at: datetime | None


class DiscordGuildTemplateResponse(DiscordGuildTemplateSummary):
    content: DiscordGuildTemplateContent


class DiscordGuildTemplateScopeCounts(BaseModel):
    ALL: int
    BOOTCAMP: int
    COMMON: int


class DiscordGuildTemplatePage(Page[DiscordGuildTemplateSummary]):
    counts: DiscordGuildTemplateScopeCounts = Field(
        description="과정·공통 필터만 빼고 같은 조건의 범위별 건수 (G30)"
    )


class DiscordCohortTemplateOptions(BaseModel):
    items: list[DiscordGuildTemplateResponse]


def _content(content: TemplateContent) -> DiscordGuildTemplateContent:
    return DiscordGuildTemplateContent.model_validate(content_to_json(content))


def _fields(view: TemplateView) -> dict[str, Any]:
    template = view.template
    return {
        "id": template.id,
        "bootcamp_id": template.bootcamp_id,
        "bootcamp_name": view.bootcamp_name,
        "name": template.name,
        "description": template.description,
        "counts": DiscordGuildTemplateCounts(**template.content.counts),
        "applied_cohort_count": view.applied_cohort_count,
        "created_at": template.created_at,
        "updated_at": template.updated_at,
    }


def _response(view: TemplateView) -> DiscordGuildTemplateResponse:
    return DiscordGuildTemplateResponse(
        **_fields(view),
        content=_content(view.template.content),
    )


def _actor(user: User) -> Actor:
    return Actor(user_id=user.id, is_super_admin=user.is_super_admin, name=user.name)


@router.get("/guild-templates", response_model=DiscordGuildTemplatePage)
async def list_templates(
    user: Reader,
    service: ServiceDep,
    bootcamp_id: Annotated[uuid.UUID | None, Query(description="이 과정의 템플릿만")] = None,
    common: Annotated[bool | None, Query(description="true 공통만, false 과정만")] = None,
    q: Annotated[str | None, Query(max_length=100, description="이름 검색 (G30)")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> DiscordGuildTemplatePage:
    result = await service.list_templates(
        user.id, bootcamp_id=bootcamp_id, common=common, query=q, limit=limit, offset=offset
    )
    return DiscordGuildTemplatePage(
        items=[DiscordGuildTemplateSummary(**_fields(v)) for v in result.items],
        total=result.total,
        limit=limit,
        offset=offset,
        counts=DiscordGuildTemplateScopeCounts(**result.counts),
    )


@router.post(
    "/guild-templates",
    response_model=DiscordGuildTemplateResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_template(
    user: Manager, service: ServiceDep, body: DiscordGuildTemplateCreateRequest
) -> DiscordGuildTemplateResponse:
    view = await service.create_template(
        _actor(user),
        bootcamp_id=body.bootcamp_id,
        name=body.name.strip(),
        description=(body.description or "").strip() or None,
        content=body.content.domain(),
    )
    return _response(view)


@router.get("/guild-templates/{template_id}", response_model=DiscordGuildTemplateResponse)
async def get_template(
    user: Reader, service: ServiceDep, template_id: uuid.UUID
) -> DiscordGuildTemplateResponse:
    return _response(await service.get_template(user.id, template_id))


@router.put("/guild-templates/{template_id}", response_model=DiscordGuildTemplateResponse)
async def update_template(
    user: Manager, service: ServiceDep, template_id: uuid.UUID, body: DiscordGuildTemplateRequest
) -> DiscordGuildTemplateResponse:
    view = await service.update_template(
        _actor(user),
        template_id,
        name=body.name.strip(),
        description=(body.description or "").strip() or None,
        content=body.content.domain(),
    )
    return _response(view)


@router.delete("/guild-templates/{template_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_template(user: Manager, service: ServiceDep, template_id: uuid.UUID) -> Response:
    await service.delete_template(_actor(user), template_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/cohorts/{cohort_id}/guild-templates", response_model=DiscordCohortTemplateOptions)
async def cohort_options(
    user: Reader, service: ServiceDep, cohort_id: uuid.UUID
) -> DiscordCohortTemplateOptions:
    """그 과정의 템플릿 → 공통 템플릿 (적용할 때 고르는 목록)."""
    views = await service.cohort_options(user.id, cohort_id)
    return DiscordCohortTemplateOptions(items=[_response(v) for v in views])


# ------------------------------------------------------------------ 미리보기
Value = Annotated[str, Field(max_length=100)]


class DiscordTemplateRepeatInput(BaseModel):
    """숫자 범위는 start ~ end, 값 목록은 values. 없으면 템플릿 기본값 (G32)."""

    start: int | None = Field(default=None, ge=1, le=999, description="숫자 범위 시작 번호")
    end: int | None = Field(default=None, ge=1, le=999, description="숫자 범위 끝 번호")
    values: list[Value] | None = Field(default=None, max_length=20, description="값 목록")


class DiscordTemplateInputValues(BaseModel):
    """물어볼 값·여러 개 만들기 입력 (적용·펼쳐 보기 공통)."""

    variables: dict[str, Value] = Field(default_factory=dict, description="사용자 변수 이름 → 값")
    repeats: dict[str, DiscordTemplateRepeatInput] = Field(
        default_factory=dict, description="여러 개 만들기 키 → 입력"
    )

    def domain(self) -> ApplyInput:
        return ApplyInput(
            variables=dict(self.variables),
            repeats={
                k: RepeatValue(
                    start=v.start,
                    end=v.end,
                    values=tuple(v.values) if v.values is not None else None,
                )
                for k, v in self.repeats.items()
            },
        )


class DiscordTemplateApplyInputs(DiscordTemplateInputValues):
    template_id: uuid.UUID


class DiscordTemplateApplyRequest(DiscordTemplateApplyInputs):
    content: DiscordGuildTemplateContent | None = Field(
        default=None,
        description="이번 적용에만 쓸 구성 전체 (구성 조정 G32·G33). 없으면 템플릿 구성",
    )

    def content_domain(self) -> TemplateContent | None:
        return self.content.domain() if self.content is not None else None


class DiscordPlanOverwrite(BaseModel):
    role: str = Field(description="역할 이름 (@everyone 포함)")
    view_channel: OverwriteState
    send_messages: OverwriteState


class DiscordPlanItem(BaseModel):
    id: str
    kind: Literal["ROLE", "EVERYONE", "ROLE_ORDER", "CATEGORY", "CHANNEL"]
    name: str
    parent: str | None = Field(description="채널이 속한 카테고리 이름")
    channel_type: Literal["TEXT", "VOICE"] | None
    repeat_label: str | None = Field(description="여러 개 만들기 이름 (조합이면 '트랙 × 팀')")
    action: Literal["CREATE", "UPDATE", "UNCHANGED", "CONFLICT", "SKIP"]
    changes: list[str] = Field(description="바뀔 설정 (색·표시·권한·주제·역할별 권한 등)")
    reason: str | None = Field(description="충돌·건너뜀 사유, 참고")
    color: str | None
    hoist: bool | None
    mentionable: bool | None
    permissions: list[str] | None
    topic: str | None
    overwrites: list[DiscordPlanOverwrite] | None


class DiscordPlanSummary(BaseModel):
    create: int
    update: int
    unchanged: int
    conflict: int
    skip: int


class DiscordTemplatePlanResponse(BaseModel):
    template_id: uuid.UUID
    guild_id: str
    summary: DiscordPlanSummary
    items: list[DiscordPlanItem]


def plan_item(item: PlanItem) -> DiscordPlanItem:
    """화면용 칸만 (적용에 쓰는 대상 ID·설정은 빼고)."""
    return DiscordPlanItem(
        id=item.id,
        kind=item.kind,
        name=item.name,
        parent=item.parent,
        channel_type=item.channel_type,
        repeat_label=item.repeat_label,
        action=item.action,
        changes=item.changes,
        reason=item.reason,
        color=item.color,
        hoist=item.hoist,
        mentionable=item.mentionable,
        permissions=item.permissions,
        topic=item.topic,
        overwrites=[DiscordPlanOverwrite.model_validate(o) for o in item.overwrites]
        if item.overwrites is not None
        else None,
    )


@router.post(
    "/cohorts/{cohort_id}/guild-template-plans", response_model=DiscordTemplatePlanResponse
)
async def preview_plan(
    user: Manager, service: PlannerDep, cohort_id: uuid.UUID, body: DiscordTemplateApplyRequest
) -> DiscordTemplatePlanResponse:
    """적용 미리보기: 항목마다 생성·변경·그대로·충돌·건너뜀 (서버 상태는 캐시 없이 최신)."""
    result = await service.preview(
        _actor(user), cohort_id, body.template_id, body.domain(), body.content_domain()
    )
    return DiscordTemplatePlanResponse(
        template_id=result.template.id,
        guild_id=result.guild_id,
        summary=DiscordPlanSummary(**result.plan.summary),
        items=[plan_item(i) for i in result.plan.items],
    )


# ------------------------------------------------------------------ 펼쳐 보기 (DB-9g)
class DiscordGuildTemplateExpansionRequest(DiscordTemplateInputValues):
    content: DiscordGuildTemplateContent = Field(description="저장 전 구성 전체")
    cohort_id: uuid.UUID | None = Field(
        default=None, description="예시 기수 (없으면 OZ · 오즈 과정 · 1기)"
    )


class DiscordExpandedOverwrite(BaseModel):
    kind: Literal["TEMPLATE", "EVERYONE", "NAME"] = Field(
        description="TEMPLATE = 펼친 역할 id, EVERYONE = @everyone, NAME = 서버 역할 이름"
    )
    ref: str
    view_channel: OverwriteState
    send_messages: OverwriteState


class DiscordExpandedRole(BaseModel):
    id: str
    name: str
    color: str | None
    hoist: bool
    mentionable: bool
    permissions: list[DiscordPermission]
    repeat_label: str | None = Field(description="여러 개 만든 역할이면 반복 표시")


class DiscordExpandedCategory(BaseModel):
    id: str
    name: str
    overwrites: list[DiscordExpandedOverwrite]
    repeat_label: str | None


class DiscordExpandedChannel(BaseModel):
    id: str
    category_id: str | None
    type: Literal["TEXT", "VOICE"]
    name: str
    topic: str | None
    sync_permissions: bool
    overwrites: list[DiscordExpandedOverwrite]
    repeat_label: str | None


class DiscordGuildTemplateExpansionResponse(BaseModel):
    system: dict[str, str] = Field(description="쓴 기수 정보 값 (과정 코드·과정명·기수)")
    roles: list[DiscordExpandedRole] = Field(description="위가 높은 역할 (템플릿 역할 → 전용 역할)")
    everyone_permissions: list[DiscordPermission] | None
    categories: list[DiscordExpandedCategory]
    channels: list[DiscordExpandedChannel]


def _expanded_overwrites(rows: list[OverwriteSpec]) -> list[DiscordExpandedOverwrite]:
    return [
        DiscordExpandedOverwrite.model_validate(
            {
                "kind": o.kind,
                "ref": o.ref,
                "view_channel": o.view_channel,
                "send_messages": o.send_messages,
            }
        )
        for o in rows
    ]


def _expansion(result: ExpansionResult) -> DiscordGuildTemplateExpansionResponse:
    e = result.expanded
    return DiscordGuildTemplateExpansionResponse.model_validate(
        {
            "system": result.system,
            "roles": [
                {
                    "id": r.id,
                    "name": r.name,
                    "color": r.color,
                    "hoist": r.hoist,
                    "mentionable": r.mentionable,
                    "permissions": r.permissions,
                    "repeat_label": r.repeat_label,
                }
                for r in e.roles
            ],
            "everyone_permissions": e.everyone_permissions,
            "categories": [
                {
                    "id": c.id,
                    "name": c.name,
                    "overwrites": _expanded_overwrites(c.overwrites),
                    "repeat_label": c.repeat_label,
                }
                for c in e.categories
            ],
            "channels": [
                {
                    "id": c.id,
                    "category_id": c.category_id,
                    "type": c.type,
                    "name": c.name,
                    "topic": c.topic,
                    "sync_permissions": c.sync_permissions,
                    "overwrites": _expanded_overwrites(c.overwrites),
                    "repeat_label": c.repeat_label,
                }
                for c in e.channels
            ],
        }
    )


@router.post("/guild-template-expansions", response_model=DiscordGuildTemplateExpansionResponse)
async def expand_template(
    user: Reader, service: ServiceDep, body: DiscordGuildTemplateExpansionRequest
) -> DiscordGuildTemplateExpansionResponse:
    """저장 전 구성을 예시 값으로 펼쳐 본다 (G34): 적용과 같은 펼치기, 저장·Discord 호출 없음."""
    result = await service.expand_preview(
        user.id, body.content.domain(), body.cohort_id, body.domain()
    )
    return _expansion(result)


# ------------------------------------------------------------------ 적용·이력 (DB-9c)
class DiscordApplicationUser(BaseModel):
    id: uuid.UUID
    name: str


class DiscordApplicationProgress(BaseModel):
    done: int
    total: int


class DiscordTemplateApplicationResponse(BaseModel):
    id: uuid.UUID
    template_id: uuid.UUID | None = Field(description="템플릿을 지우면 null (이름은 남는다)")
    template_name: str
    cohort_id: uuid.UUID
    guild_id: str = Field(description="적용 당시 기수 서버")
    requested_by: DiscordApplicationUser | None
    status: GuildTemplateApplicationStatus
    summary: DiscordPlanSummary
    progress: DiscordApplicationProgress
    failed: int = Field(description="실패한 항목 수")
    adjusted: bool = Field(description="템플릿 구성을 조정해 적용했는지 (G33)")
    error_message: str | None
    created_at: datetime | None
    started_at: datetime | None
    finished_at: datetime | None


class DiscordAppliedItem(DiscordPlanItem):
    status: Literal["SUCCEEDED", "FAILED", "SKIPPED"] | None = Field(
        description="항목 결과 (아직 실행하지 않았으면 null)"
    )
    error: str | None = Field(description="실패·건너뜀 사유")


class DiscordTemplateApplicationDetail(DiscordTemplateApplicationResponse):
    inputs: DiscordTemplateApplyInputs
    content: DiscordGuildTemplateContent | None = Field(
        description="이번 적용에 쓴 구성 (G33). 구성 저장 이전 이력은 null"
    )
    items: list[DiscordAppliedItem]


async def _application_responses(
    users: UserQueries, applications: list[TemplateApplication]
) -> list[DiscordTemplateApplicationResponse]:
    names = await users.get_many([a.requested_by for a in applications if a.requested_by])
    responses = []
    for a in applications:
        user = names.get(a.requested_by) if a.requested_by else None
        responses.append(
            DiscordTemplateApplicationResponse(
                id=a.id,
                template_id=a.template_id,
                template_name=a.template_name,
                cohort_id=a.cohort_id,
                guild_id=a.guild_id,
                requested_by=DiscordApplicationUser(id=user.id, name=user.name) if user else None,
                status=a.status,
                summary=DiscordPlanSummary(**a.plan.get("summary", {})),
                progress=DiscordApplicationProgress(done=a.done, total=a.total),
                failed=a.failed_count,
                adjusted=a.adjusted,
                error_message=a.error_message,
                created_at=a.created_at,
                started_at=a.started_at,
                finished_at=a.finished_at,
            )
        )
    return responses


def _apply_inputs(application: TemplateApplication) -> DiscordTemplateApplyInputs:
    given = input_from_json(application.inputs)
    return DiscordTemplateApplyInputs(
        template_id=application.template_id or application.id,
        variables=dict(given.variables),
        repeats={
            key: DiscordTemplateRepeatInput(
                start=value.start,
                end=value.end,
                values=list(value.values) if value.values is not None else None,
            )
            for key, value in given.repeats.items()
        },
    )


@router.post(
    "/cohorts/{cohort_id}/guild-template-applications",
    response_model=DiscordTemplateApplicationResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def start_application(
    user: Manager,
    service: ApplicationDep,
    users: UsersDep,
    cohort_id: uuid.UUID,
    body: DiscordTemplateApplyRequest,
) -> DiscordTemplateApplicationResponse:
    """적용 요청: 미리보기와 같은 계획을 저장하고 워커가 적용한다. 같은 서버에 진행 중이면 409."""
    application = await service.start(
        _actor(user), cohort_id, body.template_id, body.domain(), body.content_domain()
    )
    return (await _application_responses(users, [application]))[0]


@router.get(
    "/cohorts/{cohort_id}/guild-template-applications",
    response_model=Page[DiscordTemplateApplicationResponse],
)
async def list_applications(
    user: Reader,
    service: ApplicationDep,
    users: UsersDep,
    cohort_id: uuid.UUID,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[DiscordTemplateApplicationResponse]:
    """기수의 적용 이력 (최근 요청 먼저)."""
    applications, total = await service.list_for_cohort(
        user.id, cohort_id, limit=limit, offset=offset
    )
    return Page(
        items=await _application_responses(users, applications),
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/guild-template-applications/{application_id}",
    response_model=DiscordTemplateApplicationDetail,
)
async def get_application(
    user: Reader, service: ApplicationDep, users: UsersDep, application_id: uuid.UUID
) -> DiscordTemplateApplicationDetail:
    """적용 상세: 입력값과 항목별 결과."""
    application = await service.get(user.id, application_id)
    base = (await _application_responses(users, [application]))[0]
    outcomes = application.outcomes
    items = []
    for item in application.items:
        outcome = outcomes.get(item.id, {})
        items.append(
            DiscordAppliedItem(
                **plan_item(item).model_dump(),
                status=outcome.get("status"),
                error=outcome.get("error"),
            )
        )
    return DiscordTemplateApplicationDetail(
        **base.model_dump(),
        inputs=_apply_inputs(application),
        content=_stored_content(application),
        items=items,
    )


def _stored_content(application: TemplateApplication) -> DiscordGuildTemplateContent | None:
    if application.content is None:
        return None
    return _content(content_from_json(application.content))
