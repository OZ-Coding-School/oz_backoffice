"""서버 템플릿 리포지토리 (decisions G18)."""

import uuid

from tortoise.expressions import Q, RawSQL
from tortoise.functions import Count
from tortoise.queryset import QuerySet

from app.contexts.discord.domain.guild_templates import (
    GuildTemplate,
    content_from_json,
    content_to_json,
)
from app.contexts.discord.infrastructure.models import (
    DiscordGuildTemplateApplicationModel,
    DiscordGuildTemplateModel,
)

# 정렬: 공통(0) → 과정(1), 각각 이름순
_SCOPE_ORDER = 'CASE WHEN "bootcamp_id" IS NULL THEN 0 ELSE 1 END'


def _entity(row: DiscordGuildTemplateModel) -> GuildTemplate:
    return GuildTemplate(
        id=row.id,
        bootcamp_id=row.bootcamp_id,  # type: ignore[attr-defined]
        name=row.name,
        description=row.description,
        content=content_from_json(row.content),
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _visible(
    visible_bootcamp_ids: frozenset[uuid.UUID] | None, query: str | None
) -> QuerySet[DiscordGuildTemplateModel]:
    rows = DiscordGuildTemplateModel.all()
    if visible_bootcamp_ids is not None:
        rows = rows.filter(
            Q(bootcamp_id__isnull=True) | Q(bootcamp_id__in=list(visible_bootcamp_ids))
        )
    if query:
        rows = rows.filter(name__icontains=query)
    return rows


class TortoiseGuildTemplateRepository:
    async def get(self, template_id: uuid.UUID) -> GuildTemplate | None:
        row = await DiscordGuildTemplateModel.get_or_none(id=template_id)
        return _entity(row) if row else None

    async def add(self, template: GuildTemplate) -> None:
        row = await DiscordGuildTemplateModel.create(
            id=template.id,
            bootcamp_id=template.bootcamp_id,
            name=template.name,
            description=template.description,
            content=content_to_json(template.content),
        )
        template.created_at, template.updated_at = row.created_at, row.updated_at

    async def save(self, template: GuildTemplate) -> None:
        await DiscordGuildTemplateModel.filter(id=template.id).update(
            name=template.name,
            description=template.description,
            content=content_to_json(template.content),
        )
        template.updated_at = (await DiscordGuildTemplateModel.get(id=template.id)).updated_at

    async def delete(self, template: GuildTemplate) -> None:
        await DiscordGuildTemplateModel.filter(id=template.id).delete()

    async def search(
        self,
        *,
        visible_bootcamp_ids: frozenset[uuid.UUID] | None,
        bootcamp_id: uuid.UUID | None,
        common: bool | None,
        query: str | None = None,
        limit: int,
        offset: int,
    ) -> tuple[list[GuildTemplate], int]:
        filtered = _visible(visible_bootcamp_ids, query)
        if bootcamp_id is not None:
            filtered = filtered.filter(bootcamp_id=bootcamp_id)
        if common is not None:
            filtered = filtered.filter(bootcamp_id__isnull=common)
        total = await filtered.count()
        rows = (
            await filtered.annotate(scope_order=RawSQL(_SCOPE_ORDER))
            .order_by("scope_order", "name", "id")
            .offset(offset)
            .limit(limit)
        )
        return [_entity(row) for row in rows], total

    async def count_by_scope(
        self, *, visible_bootcamp_ids: frozenset[uuid.UUID] | None, query: str | None
    ) -> dict[str, int]:
        base = _visible(visible_bootcamp_ids, query)
        common = await base.filter(bootcamp_id__isnull=True).count()
        bootcamp = await base.filter(bootcamp_id__isnull=False).count()
        return {"ALL": common + bootcamp, "BOOTCAMP": bootcamp, "COMMON": common}

    async def list_for_bootcamp(self, bootcamp_id: uuid.UUID) -> list[GuildTemplate]:
        rows = (
            await DiscordGuildTemplateModel.filter(
                Q(bootcamp_id=bootcamp_id) | Q(bootcamp_id__isnull=True)
            )
            .annotate(scope_order=RawSQL('CASE WHEN "bootcamp_id" IS NULL THEN 1 ELSE 0 END'))
            .order_by("scope_order", "name", "id")
        )
        return [_entity(row) for row in rows]

    async def name_taken(
        self, bootcamp_id: uuid.UUID | None, name: str, *, exclude: uuid.UUID | None = None
    ) -> bool:
        query = DiscordGuildTemplateModel.filter(name=name)
        query = (
            query.filter(bootcamp_id__isnull=True)
            if bootcamp_id is None
            else query.filter(bootcamp_id=bootcamp_id)
        )
        if exclude is not None:
            query = query.exclude(id=exclude)
        return await query.exists()

    async def applied_cohort_counts(self, template_ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
        if not template_ids:
            return {}
        rows = (
            await DiscordGuildTemplateApplicationModel.filter(template_id__in=template_ids)
            .annotate(n=Count("cohort_id", distinct=True))
            .group_by("template_id")
            .values("template_id", "n")
        )
        return {row["template_id"]: int(row["n"]) for row in rows}
