"""기수 서버 템플릿 관리 (decisions G9·G18, 계획 DB-9a, 원본 GuildTemplateService 템플릿 부분).

권한(G9): `discord.guild_template.read`·`.manage`.
- 과정 템플릿은 그 과정의 담당 범위. 담당 기수만 있는 직원도 그 기수 과정의 템플릿은 본다(조회만).
- 공통 템플릿은 조회 권한이 있으면 보고, 추가·수정·삭제는 데이터 범위 전체만.
- 위험 권한을 넣거나 빼는 것은 최고 관리자만.
- 기수에 쓸 수 있는 템플릿(그 과정 템플릿 → 공통)은 그 기수의 조회 권한으로 본다.
템플릿을 지워도 적용 이력은 남는다(이력에 적용 당시 구성 스냅샷).
"""

import uuid
from dataclasses import dataclass
from typing import Any

from app.contexts.access.application.permissions import PermissionChecker, PermissionTarget
from app.contexts.audit.application.recorder import AuditRecorder
from app.contexts.discord.application.message_templates import MessageContexts
from app.contexts.discord.domain.guild_templates import (
    GuildTemplate,
    GuildTemplateRepository,
    TemplateContent,
    content_to_json,
    dangerous_grants,
    validate_content,
)
from app.core.uow import UnitOfWork
from app.shared.errors import (
    BusinessRuleViolation,
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
)

READ = "discord.guild_template.read"
MANAGE = "discord.guild_template.manage"


@dataclass(frozen=True, slots=True)
class TemplateView:
    template: GuildTemplate
    applied_cohort_count: int


@dataclass(frozen=True, slots=True)
class Actor:
    user_id: uuid.UUID
    is_super_admin: bool


def _not_found() -> NotFoundError:
    return NotFoundError("서버 템플릿을 찾을 수 없습니다.", code="guild_template_not_found")


def _denied() -> PermissionDeniedError:
    return PermissionDeniedError("이 작업을 할 권한이 없습니다.", code="permission_denied")


class GuildTemplateService:
    def __init__(
        self,
        *,
        templates: GuildTemplateRepository,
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

    async def list_templates(
        self,
        user_id: uuid.UUID,
        *,
        bootcamp_id: uuid.UUID | None,
        common: bool | None,
        limit: int,
        offset: int,
    ) -> tuple[list[TemplateView], int]:
        templates, total = await self._templates.search(
            visible_bootcamp_ids=await self._visible(user_id),
            bootcamp_id=bootcamp_id,
            common=common,
            limit=limit,
            offset=offset,
        )
        return await self._views(templates), total

    async def get_template(self, user_id: uuid.UUID, template_id: uuid.UUID) -> TemplateView:
        template = await self._readable(user_id, template_id)
        return (await self._views([template]))[0]

    async def create_template(
        self,
        actor: Actor,
        *,
        bootcamp_id: uuid.UUID | None,
        name: str,
        description: str | None,
        content: TemplateContent,
    ) -> TemplateView:
        if bootcamp_id is not None and not await self._contexts.bootcamp_exists(bootcamp_id):
            raise NotFoundError("과정을 찾을 수 없습니다.", code="bootcamp_not_found")
        await self._require_manage(actor.user_id, bootcamp_id)
        _check(content, set(), actor)
        template = GuildTemplate(
            bootcamp_id=bootcamp_id, name=name, description=description, content=content
        )
        async with self._uow:
            await self._ensure_name_free(template)
            await self._templates.add(template)
            await self._record(actor, "discord.guild_template.create", template, deleted=False)
        return TemplateView(template, 0)

    async def update_template(
        self,
        actor: Actor,
        template_id: uuid.UUID,
        *,
        name: str,
        description: str | None,
        content: TemplateContent,
    ) -> TemplateView:
        """이름·설명·구성을 통째로 바꾼다 (과정은 그대로)."""
        template = await self._readable(actor.user_id, template_id)
        await self._require_manage(actor.user_id, template.bootcamp_id)
        _check(content, dangerous_grants(template.content), actor)
        template.name, template.description, template.content = name, description, content
        async with self._uow:
            await self._ensure_name_free(template, exclude=template.id)
            await self._templates.save(template)
            await self._record(actor, "discord.guild_template.update", template, deleted=False)
        return (await self._views([template]))[0]

    async def delete_template(self, actor: Actor, template_id: uuid.UUID) -> None:
        template = await self._readable(actor.user_id, template_id)
        await self._require_manage(actor.user_id, template.bootcamp_id)
        async with self._uow:
            await self._templates.delete(template)
            await self._record(actor, "discord.guild_template.delete", template, deleted=True)

    async def cohort_options(self, user_id: uuid.UUID, cohort_id: uuid.UUID) -> list[GuildTemplate]:
        """기수에 쓸 수 있는 템플릿: 그 과정의 템플릿 → 공통."""
        bootcamps = await self._contexts.bootcamp_ids_of([cohort_id])
        if cohort_id not in bootcamps:
            raise NotFoundError("기수를 찾을 수 없습니다.", code="cohort_not_found")
        if not await self._permissions.has(user_id, READ, PermissionTarget.cohort(cohort_id)):
            raise _denied()
        return await self._templates.list_for_bootcamp(bootcamps[cohort_id])

    # ------------------------------------------------------------------ 내부
    async def _visible(self, user_id: uuid.UUID) -> frozenset[uuid.UUID] | None:
        scope = await self._permissions.scope_of(user_id, READ)
        if scope.is_global:
            return None
        if scope.is_empty:
            raise _denied()
        cohort_bootcamps = await self._contexts.bootcamp_ids_of(scope.cohort_ids)
        return scope.bootcamp_ids | frozenset(cohort_bootcamps.values())

    async def _readable(self, user_id: uuid.UUID, template_id: uuid.UUID) -> GuildTemplate:
        template = await self._templates.get(template_id)
        visible = await self._visible(user_id)
        if template is None or (
            visible is not None
            and template.bootcamp_id is not None
            and template.bootcamp_id not in visible
        ):
            raise _not_found()
        return template

    async def _require_manage(self, user_id: uuid.UUID, bootcamp_id: uuid.UUID | None) -> None:
        target = (
            PermissionTarget.bootcamp(bootcamp_id)
            if bootcamp_id is not None
            else PermissionTarget.global_()  # 공통 템플릿은 데이터 범위 전체만
        )
        if not await self._permissions.has(user_id, MANAGE, target):
            raise _denied()

    async def _ensure_name_free(
        self, template: GuildTemplate, *, exclude: uuid.UUID | None = None
    ) -> None:
        if await self._templates.name_taken(template.bootcamp_id, template.name, exclude=exclude):
            raise ConflictError(
                "같은 범위에 같은 이름의 서버 템플릿이 있습니다.", code="guild_template_name_taken"
            )

    async def _views(self, templates: list[GuildTemplate]) -> list[TemplateView]:
        counts = await self._templates.applied_cohort_counts([t.id for t in templates])
        return [TemplateView(t, counts.get(t.id, 0)) for t in templates]

    async def _record(
        self, actor: Actor, action: str, template: GuildTemplate, *, deleted: bool
    ) -> None:
        state: dict[str, Any] = {
            "bootcamp_id": str(template.bootcamp_id) if template.bootcamp_id else None,
            "name": template.name,
            "content": content_to_json(template.content),
        }
        await self._audit.record(
            actor_user_id=actor.user_id,
            action=action,
            target_type="discord_guild_template",
            target_id=template.id,
            before=state if deleted else None,
            after=None if deleted else state,
        )


def _check(content: TemplateContent, before: set[tuple[str, str]], actor: Actor) -> None:
    errors = validate_content(content)
    if errors:
        raise BusinessRuleViolation(
            "템플릿 구성이 올바르지 않습니다: " + " / ".join(errors), code="invalid_guild_template"
        )
    if dangerous_grants(content) != before and not actor.is_super_admin:
        raise PermissionDeniedError(
            "관리자·서버 관리 등 위험 권한은 최고 관리자만 넣거나 뺄 수 있습니다.",
            code="dangerous_permission_super_admin_only",
        )
