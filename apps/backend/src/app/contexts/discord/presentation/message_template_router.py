"""메시지 템플릿·변수 목록·미리보기 API (decisions G9·G12, 계획 DB-5b).

GET    /admin/discord/message-templates                 목록 (범위·과정·기수·분류·쓸 수 있는 기수)
POST   /admin/discord/message-templates                 추가 (범위는 만든 뒤 바꿀 수 없음)
GET    /admin/discord/message-templates/{template_id}   단건
PUT    /admin/discord/message-templates/{template_id}   이름·설명·분류·본문·변수 통째로
DELETE /admin/discord/message-templates/{template_id}   삭제 (작업은 복사본이라 그대로)
GET    /admin/discord/message-variables                 시스템 변수·날짜 형식 (+ 기수 값)
POST   /admin/discord/message-previews                  검사·치환 미리보기

템플릿 범위별 권한은 서비스가 본다(전체 템플릿 쓰기는 데이터 범위 전체만).
변수 목록·미리보기는 메시지 템플릿 또는 봇 작업 조회 권한.
"""

import uuid
from datetime import datetime
from typing import Annotated, Self, cast

from fastapi import APIRouter, Depends, Query, Request, Response, status
from pydantic import BaseModel, Field, model_validator

from app.contexts.access.application.permissions import PermissionChecker
from app.contexts.access.presentation.dependencies import (
    ApprovedUser,
    get_permission_checker,
    require_permission,
)
from app.contexts.audit.application.recorder import AuditRecorder
from app.contexts.discord.application.message_templates import (
    MessageContexts,
    MessageTemplateService,
    PreviewRequest,
    TemplateContent,
    TemplateLabels,
)
from app.contexts.discord.domain.enums import MessageTemplateCategory
from app.contexts.discord.domain.message_templates import MessageTemplate, TemplateScope
from app.contexts.discord.domain.message_variables import (
    DATE_FORMAT_TOKENS,
    DEFAULT_DATE_FORMAT,
    MAX_USER_VARIABLES,
    MESSAGE_LIMIT,
    SYSTEM_VARIABLES,
    UserVariable,
    ValueKind,
    VariableInput,
    VariableKind,
    VariableType,
)
from app.contexts.discord.infrastructure.message_templates import (
    TortoiseMessageTemplateRepository,
)
from app.contexts.identity.domain.entities import User
from app.core.clock import Clock
from app.core.dependencies import get_clock
from app.core.pagination import Page
from app.core.uow import UnitOfWork

router = APIRouter(prefix="/admin/discord", tags=["admin-discord"])

Reader = Annotated[
    User, Depends(require_permission("discord.message_template.read", any_scope=True))
]
Manager = Annotated[
    User, Depends(require_permission("discord.message_template.manage", any_scope=True))
]
VariableValue = Annotated[str, Field(max_length=500)]


def get_template_service(
    request: Request,
    checker: Annotated[PermissionChecker, Depends(get_permission_checker)],
) -> MessageTemplateService:
    return MessageTemplateService(
        templates=TortoiseMessageTemplateRepository(),
        contexts=cast("MessageContexts", request.app.state.discord_message_contexts),
        permissions=checker,
        audit=cast("AuditRecorder", request.app.state.audit_recorder),
        uow=UnitOfWork(),
    )


ServiceDep = Annotated[MessageTemplateService, Depends(get_template_service)]
ClockDep = Annotated[Clock, Depends(get_clock)]


class DiscordMessageVariable(BaseModel):
    """사용자 변수 선언 (템플릿에 선언, 메시지 작업에 복사)."""

    name: str = Field(
        min_length=1, max_length=20, description="본문에서 {이름}으로 쓴다 ({ } : + - @ # 불가)"
    )
    type: VariableType = VariableType.TEXT
    input: VariableInput = Field(
        default=VariableInput.TASK, description="TASK = 작업 공통, COHORT = 대상 기수별"
    )
    default: VariableValue | None = Field(default=None, description="기본값 (없으면 꼭 입력)")
    options: list[Annotated[str, Field(max_length=50)]] = Field(
        default_factory=list, max_length=20, description="선택지 유형의 선택지"
    )
    description: str | None = Field(default=None, max_length=100)


def _variables(items: list[DiscordMessageVariable]) -> list[UserVariable]:
    return [
        UserVariable(
            name=v.name,
            type=v.type,
            input=v.input,
            default=v.default or None,
            options=tuple(v.options),
            description=v.description,
        )
        for v in items
    ]


class DiscordMessageTemplateRequest(BaseModel):
    """이름·설명·분류·본문·변수를 통째로 저장한다 (범위는 바꿀 수 없음)."""

    name: str = Field(min_length=1, max_length=50)
    description: str | None = Field(default=None, max_length=300)
    category: MessageTemplateCategory = MessageTemplateCategory.ETC
    body: str = Field(min_length=1, max_length=2000, description="디스코드 마크다운 + {변수}")
    variables: list[DiscordMessageVariable] = Field(default_factory=list)

    def content(self) -> TemplateContent:
        return TemplateContent(
            name=self.name.strip(),
            body=self.body,
            description=(self.description or "").strip() or None,
            category=self.category,
            variables=_variables(self.variables),
        )


class DiscordMessageTemplateCreateRequest(DiscordMessageTemplateRequest):
    bootcamp_id: uuid.UUID | None = Field(default=None, description="과정 템플릿")
    cohort_id: uuid.UUID | None = Field(
        default=None, description="기수 템플릿 (과정·기수 모두 없으면 전체 템플릿)"
    )

    @model_validator(mode="after")
    def _one_scope(self) -> Self:
        if self.bootcamp_id is not None and self.cohort_id is not None:
            raise ValueError("과정과 기수 중 하나만 지정할 수 있습니다.")
        return self


class DiscordMessageTemplateResponse(BaseModel):
    id: uuid.UUID
    scope: TemplateScope
    bootcamp_id: uuid.UUID | None
    cohort_id: uuid.UUID | None
    bootcamp_name: str | None = Field(
        description="과정 이름 (과정 템플릿은 그 과정, 기수 템플릿은 그 기수의 과정, G26)"
    )
    cohort_number: int | None = Field(description="기수 템플릿의 기수 번호 (G26)")
    name: str
    description: str | None
    category: MessageTemplateCategory
    body: str
    variables: list[DiscordMessageVariable]
    created_at: datetime | None
    updated_at: datetime | None


class DiscordMessageTemplateScopeCounts(BaseModel):
    ALL: int
    BOOTCAMP: int
    COHORT: int


class DiscordMessageTemplatePage(Page[DiscordMessageTemplateResponse]):
    counts: DiscordMessageTemplateScopeCounts = Field(
        description="범위 필터만 빼고 같은 조건의 범위별 건수 (G26)"
    )


def _template(t: MessageTemplate, labels: TemplateLabels) -> DiscordMessageTemplateResponse:
    return DiscordMessageTemplateResponse(
        id=t.id,
        scope=t.scope,
        bootcamp_id=t.bootcamp_id,
        cohort_id=t.cohort_id,
        bootcamp_name=labels.bootcamp_name(t),
        cohort_number=labels.cohort_number(t),
        name=t.name,
        description=t.description,
        category=t.category,
        body=t.body,
        variables=[
            DiscordMessageVariable(
                name=v.name,
                type=v.type,
                input=v.input,
                default=v.default,
                options=list(v.options),
                description=v.description,
            )
            for v in t.variables
        ],
        created_at=t.created_at,
        updated_at=t.updated_at,
    )


@router.get("/message-templates", response_model=DiscordMessageTemplatePage)
async def list_templates(
    user: Reader,
    service: ServiceDep,
    scope: TemplateScope | None = None,
    bootcamp_id: Annotated[uuid.UUID | None, Query(description="이 과정의 과정 템플릿")] = None,
    cohort_id: Annotated[uuid.UUID | None, Query(description="이 기수의 기수 템플릿")] = None,
    category: MessageTemplateCategory | None = None,
    usable_for_cohort_id: Annotated[
        uuid.UUID | None,
        Query(description="이 기수를 대상으로 쓸 수 있는 템플릿만 (전체 + 그 과정 + 그 기수)"),
    ] = None,
    q: Annotated[str | None, Query(max_length=50, description="이름 부분 일치 (G26)")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> DiscordMessageTemplatePage:
    """전체 → 과정 → 기수 템플릿, 각각 이름순. `counts`는 범위 필터만 뺀 범위별 건수."""
    listed = await service.list_templates(
        user.id,
        scope=scope,
        bootcamp_id=bootcamp_id,
        cohort_id=cohort_id,
        category=category,
        usable_for_cohort_id=usable_for_cohort_id,
        query=q,
        limit=limit,
        offset=offset,
    )
    labels = await service.labels(listed.items)
    return DiscordMessageTemplatePage(
        items=[_template(t, labels) for t in listed.items],
        total=listed.total,
        limit=limit,
        offset=offset,
        counts=DiscordMessageTemplateScopeCounts(
            **{scope.value: n for scope, n in listed.counts.items()}
        ),
    )


async def _one(
    service: MessageTemplateService, t: MessageTemplate
) -> DiscordMessageTemplateResponse:
    return _template(t, await service.labels([t]))


@router.post(
    "/message-templates",
    response_model=DiscordMessageTemplateResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_template(
    user: Manager, service: ServiceDep, body: DiscordMessageTemplateCreateRequest
) -> DiscordMessageTemplateResponse:
    template = await service.create_template(
        user.id, bootcamp_id=body.bootcamp_id, cohort_id=body.cohort_id, content=body.content()
    )
    return await _one(service, template)


@router.get("/message-templates/{template_id}", response_model=DiscordMessageTemplateResponse)
async def get_template(
    user: Reader, service: ServiceDep, template_id: uuid.UUID
) -> DiscordMessageTemplateResponse:
    return await _one(service, await service.get_template(user.id, template_id))


@router.put("/message-templates/{template_id}", response_model=DiscordMessageTemplateResponse)
async def update_template(
    user: Manager,
    service: ServiceDep,
    template_id: uuid.UUID,
    body: DiscordMessageTemplateRequest,
) -> DiscordMessageTemplateResponse:
    return await _one(service, await service.update_template(user.id, template_id, body.content()))


@router.delete("/message-templates/{template_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_template(user: Manager, service: ServiceDep, template_id: uuid.UUID) -> Response:
    await service.delete_template(user.id, template_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ------------------------------------------------------------------ 변수·미리보기
class DiscordSystemVariable(BaseModel):
    name: str
    kind: VariableKind = Field(description="COHORT 기수 정보 · SEND_TIME 발송 시점 · STAFF 담당자")
    value_kind: ValueKind = Field(description="DATE면 형식·계산·D-day를 쓸 수 있다")
    description: str


class DiscordMessageVariablesResponse(BaseModel):
    variables: list[DiscordSystemVariable]
    date_format_tokens: list[str] = Field(description="날짜 형식 글자 (그 밖의 글자는 그대로)")
    default_date_format: str
    max_user_variables: int
    message_limit: int
    values: dict[str, str] | None = Field(
        description="cohort_id를 주면 그 기수·시각의 값 (멘션은 <@&role:이름>·<@ID> 토큰)"
    )


@router.get("/message-variables", response_model=DiscordMessageVariablesResponse)
async def list_variables(
    user: ApprovedUser,
    service: ServiceDep,
    clock: ClockDep,
    cohort_id: Annotated[uuid.UUID | None, Query(description="주면 이 기수의 값도")] = None,
    at: Annotated[datetime | None, Query(description="발송 시점 기준 (기본: 지금)")] = None,
) -> DiscordMessageVariablesResponse:
    values = await service.variable_values(user.id, cohort_id=cohort_id, at=at or clock.now())
    return DiscordMessageVariablesResponse(
        variables=[
            DiscordSystemVariable(
                name=v.name, kind=v.kind, value_kind=v.value_kind, description=v.description
            )
            for v in SYSTEM_VARIABLES
        ],
        date_format_tokens=list(DATE_FORMAT_TOKENS),
        default_date_format=DEFAULT_DATE_FORMAT,
        max_user_variables=MAX_USER_VARIABLES,
        message_limit=MESSAGE_LIMIT,
        values=values,
    )


class DiscordMessagePreviewRequest(BaseModel):
    body: str = Field(min_length=1, max_length=2000)
    variables: list[DiscordMessageVariable] = Field(default_factory=list)
    values: dict[str, VariableValue] = Field(default_factory=dict, description="작업 공통 값")
    target_values: dict[str, VariableValue] = Field(
        default_factory=dict, description="대상 기수별 값"
    )
    cohort_id: uuid.UUID | None = Field(default=None, description="없으면 검사만")
    at: datetime | None = Field(default=None, description="발송 시점 (기본: 지금)")


class DiscordMessageMentions(BaseModel):
    roles: list[str] = Field(description="이름으로 찾을 역할 (없으면 @이름 글자)")
    channels: list[str] = Field(description="이름으로 찾을 채널 (없으면 #이름 글자)")
    users: list[str] = Field(description="태그할 사용자 디스코드 ID (담당자)")
    user_names: dict[str, str] = Field(
        default_factory=dict, description="태그한 담당자 디스코드 ID → 이름 (미리보기 표시, G27)"
    )


class DiscordMessagePreviewResponse(BaseModel):
    errors: list[str] = Field(description="본문·변수 선언·값 오류 (있으면 저장·발송 불가)")
    body: str | None = Field(description="치환한 본문 (값이 없는 변수는 원래 글자)")
    length: int | None
    missing: list[str] = Field(description="값이 없는 변수 이름")
    too_long: bool
    mentions: DiscordMessageMentions | None
    warnings: list[str] = Field(description="보낼 수는 있지만 확인할 것 (담당자 없음 등)")


@router.post("/message-previews", response_model=DiscordMessagePreviewResponse)
async def preview_message(
    user: ApprovedUser, service: ServiceDep, clock: ClockDep, body: DiscordMessagePreviewRequest
) -> DiscordMessagePreviewResponse:
    preview = await service.preview(
        user.id,
        PreviewRequest(
            body=body.body,
            variables=_variables(body.variables),
            values=body.values,
            target_values=body.target_values,
            cohort_id=body.cohort_id,
            at=body.at,
        ),
        now=clock.now(),
    )
    result = preview.result
    return DiscordMessagePreviewResponse(
        errors=preview.errors,
        body=result.body if result else None,
        length=result.length if result else None,
        missing=result.missing if result else [],
        too_long=result.too_long if result else False,
        mentions=DiscordMessageMentions(
            roles=result.mentions.roles,
            channels=result.mentions.channels,
            users=result.mentions.users,
            user_names=result.mentions.user_names,
        )
        if result
        else None,
        warnings=result.warnings if result else [],
    )
