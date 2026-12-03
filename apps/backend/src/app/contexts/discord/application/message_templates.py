"""메시지 템플릿·변수 목록·미리보기 (decisions G9·G12, 계획 DB-5b, 원본 MessageTemplateService).

권한(G9·원본 규칙):
- 기수 템플릿은 그 기수의 담당 범위, 과정 템플릿은 그 과정의 담당 범위. 담당 기수만 있는 직원도
  그 기수가 속한 과정의 과정 템플릿은 볼 수 있다(조회만).
- 전체 템플릿은 조회 권한이 있으면 보고, 추가·수정·삭제는 데이터 범위 전체만.
- 변수 목록·미리보기는 메시지 템플릿 또는 봇 작업 조회 권한, 기수 값은 그 기수가 범위 안일 때.
"""

import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from app.contexts.access.application.permissions import PermissionChecker, PermissionTarget
from app.contexts.audit.application.recorder import AuditRecorder
from app.contexts.discord.domain.enums import MessageTemplateCategory
from app.contexts.discord.domain.message_templates import (
    MessageTemplate,
    MessageTemplateRepository,
    TemplateFilter,
    TemplateScope,
    TemplateVisibility,
    variables_to_json,
)
from app.contexts.discord.domain.message_variables import (
    CohortContext,
    RenderResult,
    UserVariable,
    VariableInput,
    body_errors,
    declaration_errors,
    preview_values,
    render_message,
    value_error,
)
from app.core.uow import UnitOfWork
from app.shared.errors import (
    BusinessRuleViolation,
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
)

READ = "discord.message_template.read"
MANAGE = "discord.message_template.manage"
TASK_READ = "discord.task.read"


class MessageContexts(Protocol):
    """기수 정보·과정 조회 (composition이 학사·조직·회원으로 구현)."""

    async def context(self, cohort_id: uuid.UUID) -> CohortContext | None: ...
    async def bootcamp_ids_of(
        self, cohort_ids: Iterable[uuid.UUID]
    ) -> dict[uuid.UUID, uuid.UUID]: ...
    async def bootcamp_exists(self, bootcamp_id: uuid.UUID) -> bool: ...
    async def labels(
        self, bootcamp_ids: Iterable[uuid.UUID], cohort_ids: Iterable[uuid.UUID]
    ) -> "TemplateLabels": ...


@dataclass(frozen=True, slots=True)
class CohortLabel:
    bootcamp_id: uuid.UUID
    cohort_number: int


@dataclass(frozen=True, slots=True)
class TemplateLabels:
    """과정 이름·기수 번호 (응답 표시용, G26)."""

    bootcamp_names: Mapping[uuid.UUID, str]
    cohorts: Mapping[uuid.UUID, CohortLabel]

    def bootcamp_name(self, template: MessageTemplate) -> str | None:
        bootcamp_id = template.bootcamp_id
        if template.cohort_id is not None and (c := self.cohorts.get(template.cohort_id)):
            bootcamp_id = c.bootcamp_id
        return self.bootcamp_names.get(bootcamp_id) if bootcamp_id else None

    def cohort_number(self, template: MessageTemplate) -> int | None:
        c = self.cohorts.get(template.cohort_id) if template.cohort_id else None
        return c.cohort_number if c else None


@dataclass(frozen=True, slots=True)
class TemplateList:
    items: list[MessageTemplate]
    total: int
    counts: dict[TemplateScope, int]  # 범위 필터만 뺀 범위별 건수 (G26)


@dataclass(frozen=True, slots=True)
class TemplateContent:
    name: str
    body: str
    description: str | None = None
    category: MessageTemplateCategory = MessageTemplateCategory.ETC
    variables: Sequence[UserVariable] = ()


@dataclass(frozen=True, slots=True)
class PreviewRequest:
    body: str
    variables: Sequence[UserVariable] = ()
    values: Mapping[str, str] | None = None  # 작업 공통 값
    target_values: Mapping[str, str] | None = None  # 대상 기수별 값
    cohort_id: uuid.UUID | None = None
    at: datetime | None = None


@dataclass(frozen=True, slots=True)
class Preview:
    errors: list[str]  # 본문·변수 선언·값 오류 (있으면 저장·발송할 수 없음)
    result: RenderResult | None  # 기수를 줬고 오류가 없을 때


def _not_found() -> NotFoundError:
    return NotFoundError("메시지 템플릿을 찾을 수 없습니다.", code="message_template_not_found")


def _cohort_not_found() -> NotFoundError:
    return NotFoundError("기수를 찾을 수 없습니다.", code="cohort_not_found")


def _denied() -> PermissionDeniedError:
    return PermissionDeniedError("이 작업을 할 권한이 없습니다.", code="permission_denied")


class MessageTemplateService:
    def __init__(
        self,
        *,
        templates: MessageTemplateRepository,
        contexts: MessageContexts,
        permissions: PermissionChecker,
        audit: AuditRecorder,
        uow: UnitOfWork,
    ) -> None:
        self._templates = templates
        self._contexts = contexts
        self._permissions = permissions
        self._audit = audit
        self._uow = uow

    # ------------------------------------------------------------------ 템플릿
    async def list_templates(
        self,
        user_id: uuid.UUID,
        *,
        scope: TemplateScope | None = None,
        bootcamp_id: uuid.UUID | None = None,
        cohort_id: uuid.UUID | None = None,
        category: MessageTemplateCategory | None = None,
        usable_for_cohort_id: uuid.UUID | None = None,
        query: str | None = None,
        limit: int,
        offset: int,
    ) -> TemplateList:
        usable_for = None
        if usable_for_cohort_id is not None:
            found = await self._contexts.bootcamp_ids_of([usable_for_cohort_id])
            if usable_for_cohort_id not in found:
                raise _cohort_not_found()
            usable_for = (usable_for_cohort_id, found[usable_for_cohort_id])
        where = TemplateFilter(
            visible=await self._visibility(user_id),
            scope=scope,
            bootcamp_id=bootcamp_id,
            cohort_id=cohort_id,
            category=category,
            usable_for=usable_for,
            query=query.strip() if query and query.strip() else None,
        )
        items, total = await self._templates.search(where, limit=limit, offset=offset)
        counts = await self._templates.count_by_scope(where)
        return TemplateList(items=items, total=total, counts=counts)

    async def labels(self, templates: Iterable[MessageTemplate]) -> TemplateLabels:
        """응답에 붙일 과정 이름·기수 번호 (한 번에 모아 조회)."""
        templates = list(templates)
        return await self._contexts.labels(
            {t.bootcamp_id for t in templates if t.bootcamp_id},
            {t.cohort_id for t in templates if t.cohort_id},
        )

    async def get_template(self, user_id: uuid.UUID, template_id: uuid.UUID) -> MessageTemplate:
        template = await self._templates.get(template_id)
        if template is None or not await self._can_read(user_id, template):
            raise _not_found()
        return template

    async def create_template(
        self,
        user_id: uuid.UUID,
        *,
        bootcamp_id: uuid.UUID | None,
        cohort_id: uuid.UUID | None,
        content: TemplateContent,
    ) -> MessageTemplate:
        if cohort_id is not None:
            if cohort_id not in await self._contexts.bootcamp_ids_of([cohort_id]):
                raise _cohort_not_found()
        elif bootcamp_id is not None and not await self._contexts.bootcamp_exists(bootcamp_id):
            raise NotFoundError("과정을 찾을 수 없습니다.", code="bootcamp_not_found")
        await self._require_manage(user_id, bootcamp_id, cohort_id)
        _check_content(content)
        template = MessageTemplate(
            bootcamp_id=bootcamp_id,
            cohort_id=cohort_id,
            name=content.name,
            description=content.description,
            category=content.category,
            body=content.body,
            variables=list(content.variables),
        )
        async with self._uow:
            await self._ensure_name_free(template)
            await self._templates.add(template)
            await self._record(user_id, "discord.message_template.create", template, after=True)
        return template

    async def update_template(
        self, user_id: uuid.UUID, template_id: uuid.UUID, content: TemplateContent
    ) -> MessageTemplate:
        """이름·설명·분류·본문·변수를 통째로 바꾼다(범위는 그대로). 이 템플릿으로 등록한 작업은
        그대로다(등록 때 복사)."""
        template = await self.get_template(user_id, template_id)
        await self._require_manage(user_id, template.bootcamp_id, template.cohort_id)
        _check_content(content)
        template.name = content.name
        template.description = content.description
        template.category = content.category
        template.body = content.body
        template.variables = list(content.variables)
        async with self._uow:
            await self._ensure_name_free(template, exclude=template.id)
            await self._templates.save(template)
            await self._record(user_id, "discord.message_template.update", template, after=True)
        return template

    async def delete_template(self, user_id: uuid.UUID, template_id: uuid.UUID) -> None:
        """작업은 템플릿을 복사해 쓰므로 지워도 된다 (작업의 template_id는 SET NULL)."""
        template = await self.get_template(user_id, template_id)
        await self._require_manage(user_id, template.bootcamp_id, template.cohort_id)
        async with self._uow:
            await self._templates.delete(template)
            await self._record(user_id, "discord.message_template.delete", template, after=False)

    # ------------------------------------------------------------------ 변수·미리보기
    async def variable_values(
        self, user_id: uuid.UUID, *, cohort_id: uuid.UUID | None, at: datetime
    ) -> dict[str, str] | None:
        """시스템 변수의 기수 값 (cohort_id가 있을 때, 날짜는 기본 형식)."""
        await self._require_preview(user_id)
        if cohort_id is None:
            return None
        return preview_values(await self._readable_context(user_id, cohort_id), at)

    async def preview(
        self, user_id: uuid.UUID, request: PreviewRequest, *, now: datetime
    ) -> Preview:
        """본문·변수 선언·값 검사와 치환 결과 (실제 발송과 같은 치환)."""
        await self._require_preview(user_id)
        errors = [
            *declaration_errors(request.variables),
            *body_errors(request.body, request.variables),
            *_value_errors(request.variables, request.values, VariableInput.TASK),
            *_value_errors(request.variables, request.target_values, VariableInput.COHORT),
        ]
        if errors or request.cohort_id is None:
            return Preview(errors=errors, result=None)
        context = await self._readable_context(user_id, request.cohort_id)
        result = render_message(
            request.body,
            context=context,
            at=request.at or now,
            variables=request.variables,
            task_values=request.values,
            target_values=request.target_values,
        )
        return Preview(errors=[], result=result)

    # ------------------------------------------------------------------ 내부
    async def _visibility(self, user_id: uuid.UUID) -> TemplateVisibility | None:
        scope = await self._permissions.scope_of(user_id, READ)
        if scope.is_global:
            return None
        cohort_bootcamps = await self._contexts.bootcamp_ids_of(scope.cohort_ids)
        return TemplateVisibility(
            bootcamp_ids=scope.bootcamp_ids | frozenset(cohort_bootcamps.values()),
            cohort_ids=scope.cohort_ids,
            cohort_bootcamp_ids=scope.bootcamp_ids,
        )

    async def _can_read(self, user_id: uuid.UUID, template: MessageTemplate) -> bool:
        if not await self._permissions.has(user_id, READ, PermissionTarget.any_scope()):
            return False
        visible = await self._visibility(user_id)
        if visible is None or template.scope is TemplateScope.ALL:
            return True
        if template.bootcamp_id is not None:
            return template.bootcamp_id in visible.bootcamp_ids
        if template.cohort_id is None:
            return False
        if template.cohort_id in visible.cohort_ids:
            return True
        bootcamps = await self._contexts.bootcamp_ids_of([template.cohort_id])
        return bootcamps.get(template.cohort_id) in visible.cohort_bootcamp_ids

    async def _require_manage(
        self, user_id: uuid.UUID, bootcamp_id: uuid.UUID | None, cohort_id: uuid.UUID | None
    ) -> None:
        if cohort_id is not None:
            target = PermissionTarget.cohort(cohort_id)
        elif bootcamp_id is not None:
            target = PermissionTarget.bootcamp(bootcamp_id)
        else:
            target = PermissionTarget.global_()  # 전체 템플릿 쓰기는 데이터 범위 전체만
        if not await self._permissions.has(user_id, MANAGE, target):
            raise _denied()

    async def _require_preview(self, user_id: uuid.UUID) -> None:
        any_scope = PermissionTarget.any_scope()
        if not (
            await self._permissions.has(user_id, READ, any_scope)
            or await self._permissions.has(user_id, TASK_READ, any_scope)
        ):
            raise _denied()

    async def _readable_context(self, user_id: uuid.UUID, cohort_id: uuid.UUID) -> CohortContext:
        context = await self._contexts.context(cohort_id)
        if context is None:
            raise _cohort_not_found()
        target = PermissionTarget.cohort(cohort_id)
        if not (
            await self._permissions.has(user_id, READ, target)
            or await self._permissions.has(user_id, TASK_READ, target)
        ):
            raise PermissionDeniedError("권한 범위 밖의 기수입니다.", code="permission_denied")
        return context

    async def _ensure_name_free(
        self, template: MessageTemplate, *, exclude: uuid.UUID | None = None
    ) -> None:
        if await self._templates.name_taken(
            bootcamp_id=template.bootcamp_id,
            cohort_id=template.cohort_id,
            name=template.name,
            exclude=exclude,
        ):
            raise ConflictError(
                "같은 범위에 같은 이름의 메시지 템플릿이 있습니다.",
                code="message_template_name_taken",
            )

    async def _record(
        self, actor_id: uuid.UUID, action: str, template: MessageTemplate, *, after: bool
    ) -> None:
        state: dict[str, Any] = {
            "scope": template.scope.value,
            "bootcamp_id": str(template.bootcamp_id) if template.bootcamp_id else None,
            "cohort_id": str(template.cohort_id) if template.cohort_id else None,
            "name": template.name,
            "category": template.category.value,
            "body": template.body,
            "variables": variables_to_json(template.variables),
        }
        await self._audit.record(
            actor_user_id=actor_id,
            action=action,
            target_type="discord_message_template",
            target_id=template.id,
            before=None if after else state,
            after=state if after else None,
        )


def _check_content(content: TemplateContent) -> None:
    errors = [
        *declaration_errors(content.variables),
        *body_errors(content.body, content.variables),
    ]
    if errors:
        raise BusinessRuleViolation(
            "메시지 템플릿 설정이 올바르지 않습니다: " + " / ".join(errors),
            code="invalid_message_template",
        )


def _value_errors(
    variables: Sequence[UserVariable], values: Mapping[str, str] | None, mode: VariableInput
) -> list[str]:
    by_name = {v.name: v for v in variables if v.input is mode}
    errors: list[str] = []
    for name, value in (values or {}).items():
        variable = by_name.get(name)
        if variable is not None and value and (problem := value_error(variable, value)):
            errors.append(problem)
    return errors
