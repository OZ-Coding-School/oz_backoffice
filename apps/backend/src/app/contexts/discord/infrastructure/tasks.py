"""봇 작업·기수 대상 리포지토리 (decisions G1·G14)."""

import uuid
from typing import Any

from tortoise import connections
from tortoise.expressions import Q
from tortoise.queryset import QuerySet

from app.contexts.discord.domain.enums import (
    BotTaskScheduleType,
    BotTaskType,
    CohortStage,
    DiscordGuildType,
    ExecutionStatus,
)
from app.contexts.discord.domain.message_templates import variables_from_json, variables_to_json
from app.contexts.discord.domain.tasks import BotTask, LastExecution, TaskFilter, TaskTarget
from app.contexts.discord.infrastructure.models import (
    DiscordBotExecutionModel,
    DiscordBotTaskModel,
    DiscordTaskTargetModel,
)

_RUNNING = [ExecutionStatus.PENDING.value, ExecutionStatus.IN_PROGRESS.value]


def _task(row: DiscordBotTaskModel) -> BotTask:
    return BotTask(
        id=row.id,
        name=row.name,
        description=row.description,
        task_type=BotTaskType(row.task_type),
        target_type=DiscordGuildType(row.target_type),
        schedule_type=BotTaskScheduleType(row.schedule_type),
        cron_expression=row.cron_expression,
        once_scheduled_at=row.once_scheduled_at,
        result_channel_name=row.result_channel_name,
        message_body=row.message_body,
        target_channel_name=row.target_channel_name,
        template_id=row.template_id,  # type: ignore[attr-defined]
        template_bootcamp_id=row.template_bootcamp_id,  # type: ignore[attr-defined]
        template_cohort_id=row.template_cohort_id,  # type: ignore[attr-defined]
        message_variables=variables_from_json(row.message_variables),
        message_values=row.message_values,
        send_stages=[CohortStage(s) for s in row.send_stages] if row.send_stages else None,
        send_until=row.send_until,
        send_immediately=row.send_immediately,
        is_active=row.is_active,
        guild_id=row.guild_id,  # type: ignore[attr-defined]
        guild_target_active=row.guild_target_active,
        guild_target_channel_id=row.guild_target_channel_id,
        guild_result_disabled=row.guild_result_disabled,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _task_values(task: BotTask) -> dict[str, Any]:
    return {
        "name": task.name,
        "description": task.description,
        "task_type": task.task_type,
        "target_type": task.target_type,
        "schedule_type": task.schedule_type,
        "cron_expression": task.cron_expression,
        "once_scheduled_at": task.once_scheduled_at,
        "result_channel_name": task.result_channel_name,
        "message_body": task.message_body,
        "target_channel_name": task.target_channel_name,
        "template_id": task.template_id,
        "template_bootcamp_id": task.template_bootcamp_id,
        "template_cohort_id": task.template_cohort_id,
        "message_variables": variables_to_json(task.message_variables) if task.is_message else None,
        "message_values": task.message_values,
        "send_stages": [s.value for s in task.send_stages] if task.send_stages else None,
        "send_until": task.send_until,
        "send_immediately": task.send_immediately,
        "is_active": task.is_active,
        "guild_id": task.guild_id,
        "guild_target_active": task.guild_target_active,
        "guild_target_channel_id": task.guild_target_channel_id,
        "guild_result_disabled": task.guild_result_disabled,
    }


def _target(row: DiscordTaskTargetModel) -> TaskTarget:
    return TaskTarget(
        id=row.id,
        bot_task_id=row.bot_task_id,  # type: ignore[attr-defined]
        cohort_id=row.cohort_id,  # type: ignore[attr-defined]
        is_active=row.is_active,
        message_values=row.message_values,
        target_channel_id=row.target_channel_id,
        result_disabled=row.result_disabled,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


class TortoiseBotTaskRepository:
    async def get(self, task_id: int) -> BotTask | None:
        row = await DiscordBotTaskModel.get_or_none(id=task_id)
        return _task(row) if row else None

    async def list_by_ids(self, task_ids: list[int]) -> list[BotTask]:
        if not task_ids:
            return []
        return [_task(row) for row in await DiscordBotTaskModel.filter(id__in=task_ids)]

    async def add(self, task: BotTask) -> None:
        row = await DiscordBotTaskModel.create(**_task_values(task))
        task.id, task.created_at, task.updated_at = row.id, row.created_at, row.updated_at

    async def save(self, task: BotTask) -> None:
        values = _task_values(task)
        for fixed in ("task_type", "target_type", "guild_id"):  # 만든 뒤 바꾸지 않는다
            values.pop(fixed)
        await DiscordBotTaskModel.filter(id=task.id).update(**values)
        task.updated_at = (await DiscordBotTaskModel.get(id=task.id)).updated_at

    async def delete(self, task: BotTask) -> None:
        await DiscordBotTaskModel.filter(id=task.id).delete()

    async def _filtered(
        self, where: TaskFilter, *, with_kind: bool = True
    ) -> QuerySet[DiscordBotTaskModel]:
        query = DiscordBotTaskModel.all()
        if with_kind and where.task_type is not None:
            query = query.filter(task_type=where.task_type)
        if with_kind and where.target_type is not None:
            query = query.filter(target_type=where.target_type)
        if where.is_active is not None:
            query = query.filter(is_active=where.is_active)
        if where.query:
            query = query.filter(name__icontains=where.query)
        if not where.include_guild_tasks:
            query = query.filter(target_type=DiscordGuildType.COHORT)
        if where.visible_cohort_ids is not None:
            message_ids = await DiscordTaskTargetModel.filter(
                Q(cohort_id__in=list(where.visible_cohort_ids))
                | Q(cohort__bootcamp_id__in=list(where.visible_bootcamp_ids))
            ).values_list("bot_task_id", flat=True)
            query = query.filter(
                Q(task_type=BotTaskType.ROLE_AUTOMATION, target_type=DiscordGuildType.COHORT)
                | Q(task_type=BotTaskType.RESERVATION_MESSAGE, id__in=list(set(message_ids)))
            )
        return query

    async def search(
        self, where: TaskFilter, *, limit: int, offset: int
    ) -> tuple[list[BotTask], int]:
        query = await self._filtered(where)
        total = await query.count()
        rows = await query.order_by("-id").offset(offset).limit(limit)
        return [_task(row) for row in rows], total

    async def count_by_kind(self, where: TaskFilter) -> dict[str, int]:
        query = await self._filtered(where, with_kind=False)
        return {
            "ROLE_AUTOMATION": await query.filter(
                task_type=BotTaskType.ROLE_AUTOMATION, target_type=DiscordGuildType.COHORT
            ).count(),
            "RESERVATION_MESSAGE": await query.filter(
                task_type=BotTaskType.RESERVATION_MESSAGE
            ).count(),
            "ALUMNI": await query.filter(target_type=DiscordGuildType.ALUMNI).count(),
        }

    async def has_running_executions(self, task_id: int) -> bool:
        return await DiscordBotExecutionModel.filter(
            bot_task_id=task_id, status__in=_RUNNING
        ).exists()

    async def list_active(self) -> list[BotTask]:
        return [_task(row) for row in await DiscordBotTaskModel.filter(is_active=True)]

    async def list_guild_tasks(self, target_type: DiscordGuildType) -> list[BotTask]:
        rows = await DiscordBotTaskModel.filter(target_type=target_type).order_by("id")
        return [_task(row) for row in rows]

    async def deactivate(self, task_ids: list[int]) -> None:
        if task_ids:
            await DiscordBotTaskModel.filter(id__in=task_ids).update(is_active=False)

    async def latest_guild_executions(self, task_ids: list[int]) -> dict[int, LastExecution]:
        if not task_ids:
            return {}
        rows = await connections.get("default").execute_query_dict(
            'SELECT DISTINCT ON ("bot_task_id") "bot_task_id", "id", "status", "scheduled_at", '
            '"finished_at", "created_at" FROM "discord_bot_executions" '
            'WHERE "bot_task_id" = ANY($1) AND "target_id" IS NULL '
            'ORDER BY "bot_task_id", "created_at" DESC',
            [task_ids],
        )
        return {int(row["bot_task_id"]): _last(row) for row in rows}


def _last(row: dict[str, Any]) -> LastExecution:
    return LastExecution(
        id=row["id"],
        status=ExecutionStatus(row["status"]),
        scheduled_at=row["scheduled_at"],
        finished_at=row["finished_at"],
        created_at=row["created_at"],
    )


class TortoiseTaskTargetRepository:
    async def list_by_task(self, task_id: int) -> list[TaskTarget]:
        rows = await DiscordTaskTargetModel.filter(bot_task_id=task_id).order_by("id")
        return [_target(row) for row in rows]

    async def list_by_tasks(self, task_ids: list[int]) -> list[TaskTarget]:
        if not task_ids:
            return []
        rows = await DiscordTaskTargetModel.filter(bot_task_id__in=task_ids).order_by("id")
        return [_target(row) for row in rows]

    async def list_by_cohort(self, cohort_id: uuid.UUID) -> list[TaskTarget]:
        rows = await DiscordTaskTargetModel.filter(cohort_id=cohort_id).order_by("id")
        return [_target(row) for row in rows]

    async def get(self, task_id: int, cohort_id: uuid.UUID) -> TaskTarget | None:
        row = await DiscordTaskTargetModel.get_or_none(bot_task_id=task_id, cohort_id=cohort_id)
        return _target(row) if row else None

    async def add_many(self, targets: list[TaskTarget]) -> None:
        for target in targets:
            row = await DiscordTaskTargetModel.create(
                bot_task_id=target.bot_task_id,
                cohort_id=target.cohort_id,
                is_active=target.is_active,
                message_values=target.message_values,
                target_channel_id=target.target_channel_id,
                result_disabled=target.result_disabled,
            )
            target.id, target.created_at, target.updated_at = (
                row.id,
                row.created_at,
                row.updated_at,
            )

    async def save(self, target: TaskTarget) -> None:
        await DiscordTaskTargetModel.filter(id=target.id).update(
            is_active=target.is_active,
            message_values=target.message_values,
            target_channel_id=target.target_channel_id,
            result_disabled=target.result_disabled,
        )
        target.updated_at = (await DiscordTaskTargetModel.get(id=target.id)).updated_at

    async def delete(self, target: TaskTarget) -> None:
        await DiscordTaskTargetModel.filter(id=target.id).delete()

    async def deactivate(self, target_ids: list[int]) -> None:
        if target_ids:
            await DiscordTaskTargetModel.filter(id__in=target_ids).update(is_active=False)

    async def has_running_executions(self, target_id: int) -> bool:
        return await DiscordBotExecutionModel.filter(
            target_id=target_id, status__in=_RUNNING
        ).exists()

    async def latest_executions(self, targets: list[TaskTarget]) -> dict[int, LastExecution]:
        """대상별 마지막 실행 (DISTINCT ON, 작업 인덱스 `(bot_task_id, created_at)`로 거른다)."""
        target_ids = [t.id for t in targets if t.id is not None]
        if not target_ids:
            return {}
        task_ids = list({t.bot_task_id for t in targets})
        rows = await connections.get("default").execute_query_dict(
            'SELECT DISTINCT ON ("target_id") "target_id", "id", "status", "scheduled_at", '
            '"finished_at", "created_at" FROM "discord_bot_executions" '
            'WHERE "bot_task_id" = ANY($1) AND "target_id" = ANY($2) '
            'ORDER BY "target_id", "created_at" DESC',
            [task_ids, target_ids],
        )
        return {int(row["target_id"]): _last(row) for row in rows}
