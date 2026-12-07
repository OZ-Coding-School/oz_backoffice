"""서버 템플릿 적용 요청·이력 (계획 DB-9c, 원본 guild_template).

적용 요청은 미리보기와 같은 계획을 만들어 스냅샷으로 저장(PENDING)하고 워커로 보낸다.
같은 서버에 끝나지 않은 적용이 있으면 409. 이력 조회는 그 기수의 템플릿 조회 권한.
"""

import logging
import uuid
from collections.abc import Callable
from datetime import datetime
from typing import Protocol

from app.contexts.access.application.permissions import PermissionChecker, PermissionTarget
from app.contexts.audit.application.recorder import AuditRecorder
from app.contexts.discord.application.bot_tasks import TaskCohorts
from app.contexts.discord.application.guild_templates import (
    READ,
    Actor,
    GuildTemplateService,
)
from app.contexts.discord.domain.guild_template_applications import (
    TemplateApplication,
    TemplateApplicationRepository,
)
from app.contexts.discord.domain.guild_template_plan import ApplyInput
from app.contexts.discord.domain.guild_templates import TemplateContent, content_to_json
from app.core.uow import UnitOfWork
from app.shared.errors import (
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    ServiceUnavailableError,
)

logger = logging.getLogger(__name__)


class ApplicationDispatcher(Protocol):
    async def dispatch(self, application_id: uuid.UUID, *, reason: str) -> None: ...


def _not_found() -> NotFoundError:
    return NotFoundError(
        "템플릿 적용 이력을 찾을 수 없습니다.", code="guild_template_application_not_found"
    )


def _denied() -> PermissionDeniedError:
    return PermissionDeniedError("이 작업을 할 권한이 없습니다.", code="permission_denied")


def apply_reason(actor: Actor, template_name: str) -> str:
    return f"[admin] {actor.name}: 서버 템플릿 적용 {template_name}"


class TemplateApplicationService:
    def __init__(
        self,
        *,
        planner: GuildTemplateService,
        applications: TemplateApplicationRepository,
        cohorts: TaskCohorts,
        permissions: PermissionChecker,
        audit: AuditRecorder,
        uow: UnitOfWork,
        dispatcher: ApplicationDispatcher,
        now: Callable[[], datetime],
    ) -> None:
        self._planner = planner
        self._applications = applications
        self._cohorts = cohorts
        self._permissions = permissions
        self._audit = audit
        self._uow = uow
        self._dispatcher = dispatcher
        self._now = now

    async def start(
        self,
        actor: Actor,
        cohort_id: uuid.UUID,
        template_id: uuid.UUID,
        given: ApplyInput,
        content: TemplateContent | None = None,
    ) -> TemplateApplication:
        """적용 요청 (202). 권한·입력·구성 검사는 미리보기와 같다. 쓴 구성을 이력에 남긴다(G33)."""
        preview = await self._planner.preview(actor, cohort_id, template_id, given, content)
        if await self._applications.has_active_for_guild(preview.guild_id):
            raise ConflictError(
                "이 서버에 진행 중인 템플릿 적용이 있습니다. 끝난 뒤 다시 적용하세요.",
                code="guild_template_application_in_progress",
            )
        application = TemplateApplication.new(
            template_id=preview.template.id,
            template_name=preview.template.name,
            cohort_id=cohort_id,
            guild_id=preview.guild_id,
            requested_by=actor.user_id,
            given=given,
            plan=preview.plan,
            content=content_to_json(preview.content),
            adjusted=preview.adjusted,
        )
        async with self._uow:
            await self._applications.add(application)
            await self._audit.record(
                actor_user_id=actor.user_id,
                action="discord.guild_template.apply",
                target_type="discord_guild_template_application",
                target_id=application.id,
                after={
                    "template_id": str(preview.template.id),
                    "template_name": preview.template.name,
                    "cohort_id": str(cohort_id),
                    "guild_id": preview.guild_id,
                    "summary": application.plan["summary"],
                    "adjusted": preview.adjusted,
                },
            )
        try:
            await self._dispatcher.dispatch(
                application.id, reason=apply_reason(actor, preview.template.name)
            )
        except Exception as e:
            logger.exception("서버 템플릿 적용 요청 발행 실패 - application=%s", application.id)
            await self._applications.fail_unpublished(
                application.id, now=self._now(), message="적용 요청을 워커로 보내지 못했습니다."
            )
            raise ServiceUnavailableError(
                "적용 요청을 워커로 보내지 못했습니다.", code="application_queue_unavailable"
            ) from e
        logger.info("서버 템플릿 적용 요청 - application=%s", application.id)
        return application

    async def list_for_cohort(
        self, user_id: uuid.UUID, cohort_id: uuid.UUID, *, limit: int, offset: int
    ) -> tuple[list[TemplateApplication], int]:
        if cohort_id not in await self._cohorts.get_many([cohort_id]):
            raise NotFoundError("기수를 찾을 수 없습니다.", code="cohort_not_found")
        await self._require_read(user_id, cohort_id)
        return await self._applications.list_by_cohort(cohort_id, limit=limit, offset=offset)

    async def get(self, user_id: uuid.UUID, application_id: uuid.UUID) -> TemplateApplication:
        application = await self._get(application_id)
        await self._require_read(user_id, application.cohort_id)
        return application

    async def _require_read(self, user_id: uuid.UUID, cohort_id: uuid.UUID) -> None:
        if not await self._permissions.has(user_id, READ, PermissionTarget.cohort(cohort_id)):
            raise _denied()

    async def _get(self, application_id: uuid.UUID) -> TemplateApplication:
        application = await self._applications.get(application_id)
        if application is None:
            raise _not_found()
        return application
