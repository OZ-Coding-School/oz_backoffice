"""메시지 템플릿 리포지토리 (decisions G12)."""

import uuid

from tortoise.expressions import Q, RawSQL
from tortoise.queryset import QuerySet

from app.contexts.discord.domain.enums import MessageTemplateCategory
from app.contexts.discord.domain.message_templates import (
    MessageTemplate,
    TemplateFilter,
    TemplateScope,
    variables_from_json,
    variables_to_json,
)
from app.contexts.discord.infrastructure.models import DiscordMessageTemplateModel

# 정렬: 전체(0) → 과정(1) → 기수(2)
# (기수 조건으로 cohorts를 조인하면 컬럼이 겹쳐 테이블 이름을 붙인다)
_SCOPE_ORDER = (
    'CASE WHEN "discord_message_templates"."cohort_id" IS NOT NULL THEN 2 '
    'WHEN "discord_message_templates"."bootcamp_id" IS NOT NULL THEN 1 ELSE 0 END'
)


def _to_entity(row: DiscordMessageTemplateModel) -> MessageTemplate:
    return MessageTemplate(
        id=row.id,
        bootcamp_id=row.bootcamp_id,  # type: ignore[attr-defined]
        cohort_id=row.cohort_id,  # type: ignore[attr-defined]
        name=row.name,
        description=row.description,
        category=MessageTemplateCategory(row.category),
        body=row.body,
        variables=variables_from_json(row.variables),
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


class TortoiseMessageTemplateRepository:
    async def get(self, template_id: uuid.UUID) -> MessageTemplate | None:
        row = await DiscordMessageTemplateModel.get_or_none(id=template_id)
        return _to_entity(row) if row else None

    async def add(self, template: MessageTemplate) -> None:
        row = await DiscordMessageTemplateModel.create(
            id=template.id,
            bootcamp_id=template.bootcamp_id,
            cohort_id=template.cohort_id,
            name=template.name,
            description=template.description,
            category=template.category,
            body=template.body,
            variables=variables_to_json(template.variables),
        )
        template.created_at, template.updated_at = row.created_at, row.updated_at

    async def save(self, template: MessageTemplate) -> None:
        await DiscordMessageTemplateModel.filter(id=template.id).update(
            name=template.name,
            description=template.description,
            category=template.category,
            body=template.body,
            variables=variables_to_json(template.variables),
        )
        row = await DiscordMessageTemplateModel.get(id=template.id)
        template.updated_at = row.updated_at

    async def delete(self, template: MessageTemplate) -> None:
        await DiscordMessageTemplateModel.filter(id=template.id).delete()

    def _filtered(
        self, where: TemplateFilter, *, with_scope: bool = True
    ) -> QuerySet[DiscordMessageTemplateModel]:
        query = DiscordMessageTemplateModel.all()
        if (visible := where.visible) is not None:
            query = query.filter(
                Q(bootcamp_id__isnull=True, cohort_id__isnull=True)
                | Q(bootcamp_id__in=list(visible.bootcamp_ids))
                | Q(cohort_id__in=list(visible.cohort_ids))
                | Q(cohort__bootcamp_id__in=list(visible.cohort_bootcamp_ids))
            )
        if with_scope:
            if where.scope is TemplateScope.ALL:
                query = query.filter(bootcamp_id__isnull=True, cohort_id__isnull=True)
            elif where.scope is TemplateScope.BOOTCAMP:
                query = query.filter(bootcamp_id__isnull=False)
            elif where.scope is TemplateScope.COHORT:
                query = query.filter(cohort_id__isnull=False)
        if where.bootcamp_id is not None:
            query = query.filter(bootcamp_id=where.bootcamp_id)
        if where.cohort_id is not None:
            query = query.filter(cohort_id=where.cohort_id)
        if where.category is not None:
            query = query.filter(category=where.category)
        if where.usable_for is not None:
            cohort_id, bootcamp_id = where.usable_for
            query = query.filter(
                Q(bootcamp_id__isnull=True, cohort_id__isnull=True)
                | Q(bootcamp_id=bootcamp_id)
                | Q(cohort_id=cohort_id)
            )
        if where.query:
            query = query.filter(name__icontains=where.query)
        return query

    async def search(
        self, where: TemplateFilter, *, limit: int, offset: int
    ) -> tuple[list[MessageTemplate], int]:
        query = self._filtered(where)
        total = await query.count()
        rows = (
            await query.annotate(scope_order=RawSQL(_SCOPE_ORDER))
            .order_by("scope_order", "name", "id")
            .offset(offset)
            .limit(limit)
        )
        return [_to_entity(row) for row in rows], total

    async def count_by_scope(self, where: TemplateFilter) -> dict[TemplateScope, int]:
        query = self._filtered(where, with_scope=False)
        return {
            TemplateScope.ALL: await query.filter(
                bootcamp_id__isnull=True, cohort_id__isnull=True
            ).count(),
            TemplateScope.BOOTCAMP: await query.filter(bootcamp_id__isnull=False).count(),
            TemplateScope.COHORT: await query.filter(cohort_id__isnull=False).count(),
        }

    async def name_taken(
        self,
        *,
        bootcamp_id: uuid.UUID | None,
        cohort_id: uuid.UUID | None,
        name: str,
        exclude: uuid.UUID | None = None,
    ) -> bool:
        query = DiscordMessageTemplateModel.filter(
            name=name,
            bootcamp_id__isnull=bootcamp_id is None,
            cohort_id__isnull=cohort_id is None,
        )
        if bootcamp_id is not None:
            query = query.filter(bootcamp_id=bootcamp_id)
        if cohort_id is not None:
            query = query.filter(cohort_id=cohort_id)
        if exclude is not None:
            query = query.exclude(id=exclude)
        return await query.exists()
