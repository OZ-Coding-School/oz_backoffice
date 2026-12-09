"""서버 템플릿 적용 이력 리포지토리 (계획 DB-9c)."""

import uuid
from collections.abc import Iterable
from datetime import datetime
from typing import Any

from tortoise import connections

from app.contexts.discord.domain.enums import GuildTemplateApplicationStatus
from app.contexts.discord.domain.guild_template_applications import (
    ACTIVE_STATUSES,
    STALE_MESSAGE,
    LatestApplication,
    TemplateApplication,
)
from app.contexts.discord.infrastructure.models import DiscordGuildTemplateApplicationModel

Status = GuildTemplateApplicationStatus


def _entity(row: DiscordGuildTemplateApplicationModel) -> TemplateApplication:
    return TemplateApplication(
        id=row.id,
        template_id=row.template_id,  # type: ignore[attr-defined]
        template_name=row.template_name,
        cohort_id=row.cohort_id,  # type: ignore[attr-defined]
        guild_id=row.guild_id,
        requested_by=row.requested_by_id,  # type: ignore[attr-defined]
        status=Status(row.status),
        inputs=row.inputs,
        plan=row.plan,
        result=row.result,
        error_message=row.error_message,
        created_at=row.created_at,
        started_at=row.started_at,
        finished_at=row.finished_at,
    )


# 기수별 마지막 적용 요청 (DISTINCT ON, 인덱스: 기수·생성 시각, 과정 대시보드 G42)
_LATEST_BY_COHORT_SQL = """
SELECT DISTINCT ON (cohort_id) id, cohort_id, template_name, status, created_at, finished_at
FROM discord_guild_template_applications
WHERE cohort_id = ANY($1::uuid[])
ORDER BY cohort_id, created_at DESC, id DESC
"""


class TortoiseTemplateApplicationRepository:
    async def add(self, application: TemplateApplication) -> None:
        row = await DiscordGuildTemplateApplicationModel.create(
            id=application.id,
            template_id=application.template_id,
            template_name=application.template_name,
            cohort_id=application.cohort_id,
            guild_id=application.guild_id,
            requested_by_id=application.requested_by,
            status=application.status,
            inputs=application.inputs,
            plan=application.plan,
            result=application.result,
        )
        application.created_at = row.created_at

    async def get(self, application_id: uuid.UUID) -> TemplateApplication | None:
        row = await DiscordGuildTemplateApplicationModel.get_or_none(id=application_id)
        return _entity(row) if row else None

    async def list_by_cohort(
        self, cohort_id: uuid.UUID, *, limit: int, offset: int
    ) -> tuple[list[TemplateApplication], int]:
        query = DiscordGuildTemplateApplicationModel.filter(cohort_id=cohort_id)
        total = await query.count()
        rows = await query.order_by("-created_at", "-id").offset(offset).limit(limit)
        return [_entity(row) for row in rows], total

    async def latest_by_cohorts(
        self, cohort_ids: Iterable[uuid.UUID]
    ) -> dict[uuid.UUID, LatestApplication]:
        ids = [str(i) for i in cohort_ids]
        if not ids:
            return {}
        rows = await connections.get("default").execute_query_dict(_LATEST_BY_COHORT_SQL, [ids])
        return {
            uuid.UUID(str(row["cohort_id"])): LatestApplication(
                id=uuid.UUID(str(row["id"])),
                cohort_id=uuid.UUID(str(row["cohort_id"])),
                template_name=row["template_name"],
                status=Status(row["status"]),
                created_at=row["created_at"],
                finished_at=row["finished_at"],
            )
            for row in rows
        }

    async def has_active_for_guild(self, guild_id: str) -> bool:
        return await DiscordGuildTemplateApplicationModel.filter(
            guild_id=guild_id, status__in=ACTIVE_STATUSES
        ).exists()

    async def start(self, application_id: uuid.UUID, *, now: datetime) -> bool:
        updated = await DiscordGuildTemplateApplicationModel.filter(
            id=application_id, status=Status.PENDING
        ).update(status=Status.IN_PROGRESS, started_at=now)
        return bool(updated)

    async def save_result(self, application_id: uuid.UUID, result: dict[str, Any]) -> None:
        await DiscordGuildTemplateApplicationModel.filter(
            id=application_id, status=Status.IN_PROGRESS
        ).update(result=result)

    async def finish(
        self,
        application_id: uuid.UUID,
        *,
        status: GuildTemplateApplicationStatus,
        now: datetime,
        result: dict[str, Any],
        error_message: str | None = None,
    ) -> bool:
        updated = await DiscordGuildTemplateApplicationModel.filter(
            id=application_id, status=Status.IN_PROGRESS
        ).update(status=status, finished_at=now, result=result, error_message=error_message)
        return bool(updated)

    async def fail_unpublished(
        self, application_id: uuid.UUID, *, now: datetime, message: str
    ) -> None:
        await DiscordGuildTemplateApplicationModel.filter(
            id=application_id, status=Status.PENDING
        ).update(status=Status.FAILED, finished_at=now, error_message=message)

    async def fail_stale(self, before: datetime, *, now: datetime) -> int:
        changes = {"status": Status.FAILED, "finished_at": now, "error_message": STALE_MESSAGE}
        pending = await DiscordGuildTemplateApplicationModel.filter(
            status=Status.PENDING, created_at__lt=before
        ).update(**changes)
        running = await DiscordGuildTemplateApplicationModel.filter(
            status=Status.IN_PROGRESS, started_at__lt=before
        ).update(**changes)
        return pending + running
