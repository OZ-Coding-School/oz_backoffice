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
from app.contexts.discord.application.bot_tasks import TaskCohorts
from app.contexts.discord.application.guilds import discord_read, require_gateway
from app.contexts.discord.application.message_templates import MessageContexts
from app.contexts.discord.domain.guild_template_plan import (
    ApplyInput,
    DangerousChange,
    Expanded,
    GuildState,
    Plan,
    TemplateInputError,
    build_plan,
    expand,
)
from app.contexts.discord.domain.guild_templates import (
    GuildTemplate,
    GuildTemplateRepository,
    TemplateContent,
    content_to_json,
    dangerous_grants,
    validate_content,
)
from app.contexts.discord.domain.guilds import DiscordGuildGateway
from app.contexts.discord.domain.permissions import PERMISSION_BITS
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
    bootcamp_name: str | None = None  # 공통이면 None (G30)


@dataclass(frozen=True, slots=True)
class TemplateList:
    items: list[TemplateView]
    total: int
    counts: dict[str, int]  # 범위 탭 건수 {ALL, BOOTCAMP, COMMON} (G30)


@dataclass(frozen=True, slots=True)
class PreviewResult:
    template: GuildTemplate
    guild_id: str
    plan: Plan
    content: TemplateContent  # 계획에 쓴 구성 (조정했으면 조정한 구성, G33)
    adjusted: bool  # 템플릿 구성과 달랐는지


@dataclass(frozen=True, slots=True)
class ExpansionResult:
    system: dict[str, str]  # 쓴 기수 정보 값 (과정 코드·과정명·기수)
    expanded: Expanded


# 예시 기수가 없을 때 펼쳐 보는 기수 정보 값 (G34, F138 예시 줄과 같은 값)
EXAMPLE_SYSTEM = {"과정 코드": "OZ", "과정명": "오즈 과정", "기수": "1기"}


@dataclass(frozen=True, slots=True)
class Actor:
    user_id: uuid.UUID
    is_super_admin: bool
    name: str = ""  # Discord 감사 로그 사유에 쓴다 (적용)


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
        cohorts: TaskCohorts | None = None,
        discord: DiscordGuildGateway | None = None,
    ) -> None:
        self._cohorts = cohorts
        self._gateway = discord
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
        query: str | None = None,
        limit: int,
        offset: int,
    ) -> TemplateList:
        visible = await self._visible(user_id)
        text = query.strip() if query and query.strip() else None
        templates, total = await self._templates.search(
            visible_bootcamp_ids=visible,
            bootcamp_id=bootcamp_id,
            common=common,
            query=text,
            limit=limit,
            offset=offset,
        )
        counts = await self._templates.count_by_scope(visible_bootcamp_ids=visible, query=text)
        return TemplateList(items=await self._views(templates), total=total, counts=counts)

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
        return (await self._views([template]))[0]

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

    async def cohort_options(self, user_id: uuid.UUID, cohort_id: uuid.UUID) -> list[TemplateView]:
        """기수에 쓸 수 있는 템플릿: 그 과정의 템플릿 → 공통."""
        bootcamps = await self._contexts.bootcamp_ids_of([cohort_id])
        if cohort_id not in bootcamps:
            raise NotFoundError("기수를 찾을 수 없습니다.", code="cohort_not_found")
        if not await self._permissions.has(user_id, READ, PermissionTarget.cohort(cohort_id)):
            raise _denied()
        return await self._views(await self._templates.list_for_bootcamp(bootcamps[cohort_id]))

    # ------------------------------------------------------------------ 미리보기
    async def preview(
        self,
        actor: Actor,
        cohort_id: uuid.UUID,
        template_id: uuid.UUID,
        given: ApplyInput,
        content: TemplateContent | None = None,
    ) -> PreviewResult:
        """적용 미리보기: 입력으로 펼치고 서버의 지금 상태(캐시 없이)와 맞춘 계획.
        적용(DB-9c)도 같은 계획을 만든다. 권한은 그 기수의 `discord.guild_template.manage`.
        `content`를 주면 이번 적용에만 그 구성을 쓴다(구성 조정 G32·G33: 템플릿 저장과
        같은 검증, 위험 권한이 템플릿과 다르면 최고 관리자만)."""
        if self._cohorts is None:
            raise RuntimeError("미리보기에는 기수 조회가 필요합니다.")
        cohort = (await self._cohorts.get_many([cohort_id])).get(cohort_id)
        if cohort is None:
            raise NotFoundError("기수를 찾을 수 없습니다.", code="cohort_not_found")
        if not await self._permissions.has(
            actor.user_id, MANAGE, PermissionTarget.cohort(cohort_id)
        ):
            raise _denied()
        if cohort.discord_guild_id is None:
            raise BusinessRuleViolation(
                "기수에 디스코드 서버가 연결되어 있지 않습니다.", code="cohort_guild_not_linked"
            )
        template = await self._templates.get(template_id)
        if template is None:
            raise _not_found()
        if template.bootcamp_id is not None and template.bootcamp_id != cohort.bootcamp_id:
            raise BusinessRuleViolation(
                "기수 과정의 템플릿이나 공통 템플릿만 적용할 수 있습니다.",
                code="guild_template_bootcamp_mismatch",
            )
        used, adjusted = template.content, False
        if content is not None:
            _check(content, dangerous_grants(template.content), actor, what="조정한 구성")
            used = content
            adjusted = content_to_json(content) != content_to_json(template.content)
        system = {
            "과정 코드": cohort.bootcamp_code,
            "과정명": cohort.bootcamp_name,
            "기수": f"{cohort.cohort_number}기",
        }
        try:
            expanded = expand(used, system, given)
            state = await self._guild_state(cohort.discord_guild_id)
            plan = build_plan(expanded, state, super_admin=actor.is_super_admin)
        except TemplateInputError as e:
            raise BusinessRuleViolation(
                "적용 입력값이 올바르지 않습니다: " + " / ".join(e.errors),
                code="invalid_template_input",
            ) from e
        except DangerousChange as e:
            raise PermissionDeniedError(
                "적용하면 관리자·서버 관리 등 위험 권한이 바뀝니다. 최고 관리자만 적용할 수 "
                "있습니다.",
                code="dangerous_permission_super_admin_only",
            ) from e
        return PreviewResult(template, cohort.discord_guild_id, plan, used, adjusted)

    async def expand_preview(
        self,
        user_id: uuid.UUID,
        content: TemplateContent,
        cohort_id: uuid.UUID | None,
        given: ApplyInput,
    ) -> ExpansionResult:
        """저장 전 구성을 예시 값으로 펼쳐 본다 (G34, 등록·수정 위저드 미리보기).
        적용 계획과 같은 펼치기 코드를 쓰고, 저장하거나 Discord를 부르지 않는다.
        권한은 조회 — 예시 기수를 주면 그 기수의 조회 범위, 그 기수의 실제 기수 정보 값."""
        if cohort_id is None:
            await self._visible(user_id)
            system = dict(EXAMPLE_SYSTEM)
        else:
            if self._cohorts is None:
                raise RuntimeError("예시 기수 조회가 필요합니다.")
            cohort = (await self._cohorts.get_many([cohort_id])).get(cohort_id)
            if cohort is None:
                raise NotFoundError("기수를 찾을 수 없습니다.", code="cohort_not_found")
            if not await self._permissions.has(user_id, READ, PermissionTarget.cohort(cohort_id)):
                raise _denied()
            system = {
                "과정 코드": cohort.bootcamp_code,
                "과정명": cohort.bootcamp_name,
                "기수": f"{cohort.cohort_number}기",
            }
        errors = validate_content(content)
        if errors:
            raise BusinessRuleViolation(
                "템플릿 구성이 올바르지 않습니다: " + " / ".join(errors),
                code="invalid_guild_template",
            )
        try:
            expanded = expand(content, system, given)
        except TemplateInputError as e:
            raise BusinessRuleViolation(
                "펼친 결과가 올바르지 않습니다: " + " / ".join(e.errors),
                code="invalid_template_input",
            ) from e
        return ExpansionResult(system, expanded)

    async def _guild_state(self, guild_id: str) -> GuildState:
        """미리보기·적용은 캐시 없이 최신 서버 상태로 계획한다."""
        discord = require_gateway(self._gateway)
        roles = await discord_read(discord.roles(guild_id))
        channels = await discord_read(discord.channels(guild_id))
        bot_ids = set(await discord_read(discord.bot_role_ids(guild_id)))
        bot_roles = [r for r in roles if r.id in bot_ids]
        bot_top = max((r.position for r in bot_roles), default=0)
        # 봇 연동 역할(managed)을 우선 쓰고, 없으면 봇의 가장 높은 역할
        bot_role = max(bot_roles, key=lambda r: (r.managed, r.position), default=None)
        admin = PERMISSION_BITS["ADMINISTRATOR"]
        return GuildState(
            guild_id=guild_id,
            roles=roles,
            channels=channels,
            bot_top_position=bot_top,
            bot_role=bot_role,
            bot_is_admin=any(r.permissions & admin for r in bot_roles),
        )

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
        labels = await self._contexts.labels(
            {t.bootcamp_id for t in templates if t.bootcamp_id}, ()
        )
        return [
            TemplateView(
                t,
                counts.get(t.id, 0),
                labels.bootcamp_names.get(t.bootcamp_id) if t.bootcamp_id else None,
            )
            for t in templates
        ]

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


def _check(
    content: TemplateContent,
    before: set[tuple[str, str]],
    actor: Actor,
    *,
    what: str = "템플릿 구성",
) -> None:
    errors = validate_content(content)
    if errors:
        raise BusinessRuleViolation(
            f"{what}이 올바르지 않습니다: " + " / ".join(errors), code="invalid_guild_template"
        )
    if dangerous_grants(content) != before and not actor.is_super_admin:
        raise PermissionDeniedError(
            "관리자·서버 관리 등 위험 권한은 최고 관리자만 넣거나 뺄 수 있습니다.",
            code="dangerous_permission_super_admin_only",
        )
