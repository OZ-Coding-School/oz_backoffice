"""기수 서버 템플릿 API (decisions G9·G18, 계획 DB-9a).

GET    /admin/discord/guild-templates                     목록 (공통 → 과정, 이름순)
POST   /admin/discord/guild-templates                     추가 (과정은 만든 뒤 바꿀 수 없음)
GET    /admin/discord/guild-templates/{template_id}       상세
PUT    /admin/discord/guild-templates/{template_id}       이름·설명·구성 통째로
DELETE /admin/discord/guild-templates/{template_id}       삭제 (적용 이력은 남음)
GET    /admin/discord/cohorts/{cohort_id}/guild-templates 기수에 쓸 수 있는 템플릿
"""

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal, cast

from fastapi import APIRouter, Depends, Query, Request, Response, status
from pydantic import BaseModel, Field

from app.contexts.access.application.permissions import PermissionChecker
from app.contexts.access.presentation.dependencies import (
    get_permission_checker,
    require_permission,
)
from app.contexts.audit.application.recorder import AuditRecorder
from app.contexts.discord.application.guild_templates import (
    Actor,
    GuildTemplateService,
    TemplateView,
)
from app.contexts.discord.application.message_templates import MessageContexts
from app.contexts.discord.domain.guild_templates import (
    GuildTemplate,
    TemplateContent,
    content_from_json,
    content_to_json,
)
from app.contexts.discord.domain.permissions import DiscordPermission
from app.contexts.discord.infrastructure.guild_templates import TortoiseGuildTemplateRepository
from app.contexts.identity.domain.entities import User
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


def get_guild_template_service(
    request: Request, checker: Annotated[PermissionChecker, Depends(get_permission_checker)]
) -> GuildTemplateService:
    return GuildTemplateService(
        templates=TortoiseGuildTemplateRepository(),
        contexts=cast("MessageContexts", request.app.state.discord_message_contexts),
        permissions=checker,
        audit=cast("AuditRecorder", request.app.state.audit_recorder),
        uow=UnitOfWork(),
    )


ServiceDep = Annotated[GuildTemplateService, Depends(get_guild_template_service)]


# ------------------------------------------------------------------ 구성 (content)
class DiscordTemplateVariable(BaseModel):
    """사용자 변수 — 이름에서 {이름}으로 쓰고 적용할 때 값을 넣는다(기본값이 없으면 필수)."""

    name: VarName
    default: Annotated[str, Field(max_length=100)] | None = None


class DiscordTemplateRepeatSet(BaseModel):
    """반복 기준. COUNT = 개수 반복({번호}), NAMES = 목록 적용(행마다 기준 변수 값)."""

    key: Key
    label: Annotated[str, Field(min_length=1, max_length=30)]
    input: Literal["COUNT", "NAMES"] = "COUNT"
    default_count: int = Field(default=1, ge=0, le=20)
    variables: list[VarName] = Field(default_factory=list, max_length=5)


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
    repeat: Key | None = Field(default=None, description="반복 기준 키")


class DiscordTemplateChannel(BaseModel):
    type: Literal["TEXT", "VOICE"] = "TEXT"
    name: Text
    topic: Annotated[str, Field(max_length=1024)] | None = None
    sync_permissions: bool = False
    overwrites: list[DiscordTemplateOverwrite] = Field(default_factory=list, max_length=20)
    repeat: Key | None = None


class DiscordTemplateCategory(BaseModel):
    key: Key
    name: Text
    overwrites: list[DiscordTemplateOverwrite] = Field(default_factory=list, max_length=20)
    channels: list[DiscordTemplateChannel] = Field(default_factory=list, max_length=50)
    repeat: Key | None = None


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
    name: str
    description: str | None
    counts: DiscordGuildTemplateCounts = Field(description="펼치기 전 개수")
    applied_cohort_count: int
    created_at: datetime | None
    updated_at: datetime | None


class DiscordGuildTemplateResponse(DiscordGuildTemplateSummary):
    content: DiscordGuildTemplateContent


class DiscordCohortTemplateOptions(BaseModel):
    items: list[DiscordGuildTemplateResponse]


def _content(content: TemplateContent) -> DiscordGuildTemplateContent:
    return DiscordGuildTemplateContent.model_validate(content_to_json(content))


def _fields(template: GuildTemplate, applied: int) -> dict[str, Any]:
    return {
        "id": template.id,
        "bootcamp_id": template.bootcamp_id,
        "name": template.name,
        "description": template.description,
        "counts": DiscordGuildTemplateCounts(**template.content.counts),
        "applied_cohort_count": applied,
        "created_at": template.created_at,
        "updated_at": template.updated_at,
    }


def _response(view: TemplateView) -> DiscordGuildTemplateResponse:
    return DiscordGuildTemplateResponse(
        **_fields(view.template, view.applied_cohort_count),
        content=_content(view.template.content),
    )


def _actor(user: User) -> Actor:
    return Actor(user_id=user.id, is_super_admin=user.is_super_admin)


@router.get("/guild-templates", response_model=Page[DiscordGuildTemplateSummary])
async def list_templates(
    user: Reader,
    service: ServiceDep,
    bootcamp_id: Annotated[uuid.UUID | None, Query(description="이 과정의 템플릿만")] = None,
    common: Annotated[bool | None, Query(description="true 공통만, false 과정만")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[DiscordGuildTemplateSummary]:
    views, total = await service.list_templates(
        user.id, bootcamp_id=bootcamp_id, common=common, limit=limit, offset=offset
    )
    return Page(
        items=[
            DiscordGuildTemplateSummary(**_fields(v.template, v.applied_cohort_count))
            for v in views
        ],
        total=total,
        limit=limit,
        offset=offset,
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
    templates = await service.cohort_options(user.id, cohort_id)
    return DiscordCohortTemplateOptions(
        items=[
            DiscordGuildTemplateResponse(**_fields(t, 0), content=_content(t.content))
            for t in templates
        ]
    )
