"""실행 이력 리포지토리 (decisions G3)."""

import json
import uuid
from collections.abc import Iterable
from datetime import datetime
from typing import Any

from tortoise import connections
from tortoise.exceptions import IntegrityError
from tortoise.expressions import Q
from tortoise.functions import Count
from tortoise.queryset import QuerySet

from app.contexts.discord.domain.alumni_dashboard import GuildRun
from app.contexts.discord.domain.dashboard import CohortRun, RoleRun
from app.contexts.discord.domain.enums import (
    BotTaskExecutionBy,
    BotTaskType,
    DiscordGuildType,
    ExecutionFailureReason,
    ExecutionStatus,
)
from app.contexts.discord.domain.executions import Execution, ExecutionFilter
from app.contexts.discord.domain.service_dashboard import ExecutionTarget, StatsRow
from app.contexts.discord.infrastructure.models import DiscordBotExecutionModel, DiscordBotTaskModel

_RUNNING = [ExecutionStatus.PENDING.value, ExecutionStatus.IN_PROGRESS.value]
_FINISHED = [
    ExecutionStatus.COMPLETED.value,
    ExecutionStatus.FAILED.value,
    ExecutionStatus.CANCELED.value,
]


def _entity(row: DiscordBotExecutionModel) -> Execution:
    return Execution(
        id=row.id,
        bot_task_id=row.bot_task_id,  # type: ignore[attr-defined]
        target_id=row.target_id,  # type: ignore[attr-defined]
        cohort_id=row.cohort_id,  # type: ignore[attr-defined]
        execution_by=BotTaskExecutionBy(row.execution_by),
        executed_by=row.executed_by_id,  # type: ignore[attr-defined]
        status=ExecutionStatus(row.status),
        scheduled_at=row.scheduled_at,
        dry_run=row.dry_run,
        notify_nickname=row.notify_nickname,
        message_body=row.message_body,
        result=row.result,
        error_message=row.error_message,
        failure_reason=ExecutionFailureReason(row.failure_reason) if row.failure_reason else None,
        attempt=row.attempt,
        progress=row.progress,
        started_at=row.started_at,
        finished_at=row.finished_at,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


# 서버별 최근 완료 실행 하나 (DISTINCT ON, 인덱스: 작업·생성 시각)
_LATEST_ROLE_COUNTS_SQL = """
SELECT DISTINCT ON (t.guild_id)
    e.id, e.status, e.result, e.created_at, t.guild_id
FROM discord_bot_executions e
JOIN discord_bot_tasks t ON t.id = e.bot_task_id
WHERE e.target_id IS NULL
  AND t.target_type = $1
  AND t.task_type = $2
  AND t.guild_id IS NOT NULL
  AND e.status = $3
  AND NOT e.dry_run
  AND e.result ? 'role_counts'
ORDER BY t.guild_id, e.created_at DESC, e.id DESC
"""


# 기수별 마지막 완료 역할부여 실행 (DISTINCT ON, 인덱스: 기수·생성 시각, 과정 대시보드 G42)
_LATEST_COHORT_ROLE_SQL = """
SELECT DISTINCT ON (e.cohort_id)
    e.id, e.cohort_id, e.status, e.result, e.created_at
FROM discord_bot_executions e
JOIN discord_bot_tasks t ON t.id = e.bot_task_id
WHERE e.cohort_id = ANY($1::uuid[])
  AND e.target_id IS NOT NULL
  AND t.task_type = $2
  AND e.status = $3
  AND NOT e.dry_run
ORDER BY e.cohort_id, e.created_at DESC, e.id DESC
"""


def _guild_role_query(target_type: DiscordGuildType) -> QuerySet[DiscordBotExecutionModel]:
    return DiscordBotExecutionModel.filter(
        target_id__isnull=True,
        bot_task__target_type=target_type,
        bot_task__task_type=BotTaskType.ROLE_AUTOMATION,
        bot_task__guild_id__isnull=False,
        dry_run=False,
    )


def _guild_run(row: dict[str, Any]) -> GuildRun:
    result = row["result"]
    if isinstance(result, str):  # 직접 쿼리는 JSON 문자열로 받을 수 있다
        result = json.loads(result)
    return GuildRun(
        id=row["id"],
        guild_id=row["guild_id"],
        status=ExecutionStatus(row["status"]),
        result=result if isinstance(result, dict) else {},
        created_at=row["created_at"],
    )


def _filtered(where: ExecutionFilter) -> QuerySet[DiscordBotExecutionModel]:
    query = DiscordBotExecutionModel.all()
    if where.task_type is not None:
        query = query.filter(bot_task__task_type=where.task_type)
    if where.target_type is DiscordGuildType.COHORT:
        query = query.filter(target_id__isnull=False)
    elif where.target_type is not None:
        query = query.filter(target_id__isnull=True, bot_task__target_type=where.target_type)
    if where.bot_task_id is not None:
        query = query.filter(bot_task_id=where.bot_task_id)
    if where.cohort_id is not None:
        query = query.filter(cohort_id=where.cohort_id)
    if where.bootcamp_id is not None:
        query = query.filter(cohort__bootcamp_id=where.bootcamp_id)
    if where.status is not None:
        query = query.filter(status=where.status)
    if where.failure_reasons is not None:
        query = query.filter(failure_reason__in=[r.value for r in where.failure_reasons])
    if where.execution_by is not None:
        query = query.filter(execution_by=where.execution_by)
    if where.created_from is not None:
        query = query.filter(created_at__gte=where.created_from)
    if where.created_before is not None:
        query = query.filter(created_at__lt=where.created_before)
    if where.visible_cohort_ids is not None:
        query = query.filter(
            Q(cohort_id__in=list(where.visible_cohort_ids))
            | Q(cohort__bootcamp_id__in=list(where.visible_bootcamp_ids))
        )
    return query


def _target(row: dict[str, Any]) -> ExecutionTarget:
    return ExecutionTarget.COHORT if row["target_id"] is not None else ExecutionTarget.GUILD


class TortoiseExecutionStatsRepository:
    """서비스 운영 대시보드 집계 (DB-10c)."""

    async def stats_rows(self, *, created_from: datetime) -> list[StatsRow]:
        rows = await DiscordBotExecutionModel.filter(created_at__gte=created_from).values(
            "target_id",
            "status",
            "failure_reason",
            "attempt",
            "started_at",
            "finished_at",
            "created_at",
        )
        return [
            StatsRow(
                target=_target(row),
                status=ExecutionStatus(row["status"]),
                failure_reason=ExecutionFailureReason(row["failure_reason"])
                if row["failure_reason"]
                else None,
                attempt=row["attempt"],
                started_at=row["started_at"],
                finished_at=row["finished_at"],
                created_at=row["created_at"],
            )
            for row in rows
        ]

    async def failed_reason_counts(
        self, *, created_from: datetime
    ) -> dict[ExecutionFailureReason, int]:
        rows = (
            await DiscordBotExecutionModel.filter(
                status=ExecutionStatus.FAILED, created_at__gte=created_from
            )
            .annotate(n=Count("id"))
            .group_by("failure_reason")
            .values("failure_reason", "n")
        )
        counts: dict[ExecutionFailureReason, int] = {}
        for row in rows:
            reason = ExecutionFailureReason(row["failure_reason"] or "UNKNOWN")
            counts[reason] = counts.get(reason, 0) + int(row["n"])
        return counts

    async def oldest_pending_at(self) -> datetime | None:
        row = (
            await DiscordBotExecutionModel.filter(status=ExecutionStatus.PENDING)
            .order_by("created_at")
            .first()
            .values("created_at")
        )
        return row["created_at"] if row else None

    async def running_by_target(self) -> dict[ExecutionTarget, int]:
        cohort = await DiscordBotExecutionModel.filter(
            status__in=_RUNNING, target_id__isnull=False
        ).count()
        guild = await DiscordBotExecutionModel.filter(
            status__in=_RUNNING, target_id__isnull=True
        ).count()
        return {ExecutionTarget.COHORT: cohort, ExecutionTarget.GUILD: guild}

    async def active_tasks_by_target(self) -> dict[ExecutionTarget, int]:
        active = DiscordBotTaskModel.filter(is_active=True)
        cohort = await active.filter(target_type=DiscordGuildType.COHORT).count()
        guild = await active.exclude(target_type=DiscordGuildType.COHORT).count()
        return {ExecutionTarget.COHORT: cohort, ExecutionTarget.GUILD: guild}


class TortoiseExecutionRepository:
    async def add(self, execution: Execution) -> None:
        row = await DiscordBotExecutionModel.create(
            id=execution.id,
            bot_task_id=execution.bot_task_id,
            target_id=execution.target_id,
            cohort_id=execution.cohort_id,
            execution_by=execution.execution_by,
            executed_by_id=execution.executed_by,
            status=execution.status,
            scheduled_at=execution.scheduled_at,
            dry_run=execution.dry_run,
            notify_nickname=execution.notify_nickname,
            message_body=execution.message_body,
            result=execution.result,
            error_message=execution.error_message,
            failure_reason=execution.failure_reason.value if execution.failure_reason else None,
            attempt=execution.attempt,
            progress=execution.progress,
            started_at=execution.started_at,
            finished_at=execution.finished_at,
        )
        execution.created_at, execution.updated_at = row.created_at, row.updated_at

    async def add_new(self, execution: Execution) -> bool:
        try:
            await self.add(execution)
        except IntegrityError:
            return False
        return True

    async def list_in_progress(self) -> list[Execution]:
        rows = await DiscordBotExecutionModel.filter(status=ExecutionStatus.IN_PROGRESS)
        return [_entity(row) for row in rows]

    async def fail_pending_before(
        self,
        created_before: datetime,
        *,
        reason: ExecutionFailureReason,
        message: str,
        now: datetime,
    ) -> int:
        return await DiscordBotExecutionModel.filter(
            status=ExecutionStatus.PENDING, created_at__lt=created_before
        ).update(
            status=ExecutionStatus.FAILED,
            failure_reason=reason.value,
            error_message=message,
            finished_at=now,
            updated_at=now,
        )

    async def retry(self, execution_id: uuid.UUID, *, attempt: int, now: datetime) -> bool:
        updated = await DiscordBotExecutionModel.filter(
            id=execution_id, status=ExecutionStatus.IN_PROGRESS, attempt=attempt
        ).update(
            attempt=attempt + 1,
            progress={
                "stage": "RETRYING",
                "done": None,
                "total": None,
                "updated_at": now.isoformat(),
            },
            updated_at=now,
        )
        return bool(updated)

    async def delete_finished_before(self, created_before: datetime) -> int:
        return await DiscordBotExecutionModel.filter(
            status__in=_FINISHED, created_at__lt=created_before
        ).delete()

    async def get(self, execution_id: uuid.UUID) -> Execution | None:
        row = await DiscordBotExecutionModel.get_or_none(id=execution_id)
        return _entity(row) if row else None

    async def search(
        self, where: ExecutionFilter, *, limit: int, offset: int
    ) -> tuple[list[Execution], int]:
        query = _filtered(where)
        total = await query.count()
        rows = await query.order_by("-created_at", "-id").offset(offset).limit(limit)
        return [_entity(row) for row in rows], total

    async def count_by_status(self, where: ExecutionFilter) -> dict[ExecutionStatus, int]:
        rows = (
            await _filtered(where).annotate(n=Count("id")).group_by("status").values("status", "n")
        )
        return {ExecutionStatus(row["status"]): int(row["n"]) for row in rows}

    async def transition(
        self, execution_id: uuid.UUID, *, from_status: ExecutionStatus, **changes: Any
    ) -> bool:
        if isinstance(changes.get("failure_reason"), ExecutionFailureReason):
            changes["failure_reason"] = changes["failure_reason"].value
        updated = await DiscordBotExecutionModel.filter(id=execution_id, status=from_status).update(
            **changes
        )
        return bool(updated)

    async def role_runs(self, where: ExecutionFilter) -> list[RoleRun]:
        scoped = ExecutionFilter(
            task_type=BotTaskType.ROLE_AUTOMATION,
            target_type=DiscordGuildType.COHORT,
            cohort_id=where.cohort_id,
            bootcamp_id=where.bootcamp_id,
            created_from=where.created_from,
            created_before=where.created_before,
            visible_cohort_ids=where.visible_cohort_ids,
            visible_bootcamp_ids=where.visible_bootcamp_ids,
        )
        # 필요한 칸만 읽는다 (매시간 실행 × 기수 수 × 최대 90일)
        rows = (
            await _filtered(scoped)
            .filter(dry_run=False, status__in=[ExecutionStatus.COMPLETED, ExecutionStatus.FAILED])
            .order_by("created_at", "id")
            .values("id", "cohort_id", "status", "result", "created_at")
        )
        return [
            RoleRun(
                id=row["id"],
                cohort_id=row["cohort_id"],
                status=ExecutionStatus(row["status"]),
                result=row["result"] if isinstance(row["result"], dict) else {},
                created_at=row["created_at"],
            )
            for row in rows
            if row["cohort_id"] is not None
        ]

    async def guild_role_runs(
        self, target_type: DiscordGuildType, *, created_from: datetime
    ) -> list[GuildRun]:
        rows = (
            await _guild_role_query(target_type)
            .filter(
                status__in=[ExecutionStatus.COMPLETED, ExecutionStatus.FAILED],
                created_at__gte=created_from,
            )
            .order_by("created_at", "id")
            .values("id", "status", "result", "created_at", guild_id="bot_task__guild_id")
        )
        return [_guild_run(row) for row in rows]

    async def latest_role_count_runs(self, target_type: DiscordGuildType) -> list[GuildRun]:
        conn = connections.get("default")
        rows = await conn.execute_query_dict(
            _LATEST_ROLE_COUNTS_SQL,
            [
                target_type.value,
                BotTaskType.ROLE_AUTOMATION.value,
                ExecutionStatus.COMPLETED.value,
            ],
        )
        return [_guild_run(row) for row in rows]

    async def cohort_runs(self, where: ExecutionFilter) -> list[CohortRun]:
        scoped = ExecutionFilter(
            target_type=DiscordGuildType.COHORT,
            cohort_id=where.cohort_id,
            bootcamp_id=where.bootcamp_id,
            created_from=where.created_from,
            created_before=where.created_before,
            visible_cohort_ids=where.visible_cohort_ids,
            visible_bootcamp_ids=where.visible_bootcamp_ids,
        )
        rows = (
            await _filtered(scoped)
            .filter(dry_run=False)
            .order_by("created_at", "id")
            .values(
                "id",
                "bot_task_id",
                "bot_task__task_type",
                "cohort_id",
                "status",
                "failure_reason",
                "scheduled_at",
                "created_at",
                "started_at",
                "progress",
            )
        )
        return [_cohort_run(row) for row in rows if row["cohort_id"] is not None]

    async def latest_role_runs(self, cohort_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, RoleRun]:
        ids = [str(i) for i in cohort_ids]
        if not ids:
            return {}
        conn = connections.get("default")
        rows = await conn.execute_query_dict(
            _LATEST_COHORT_ROLE_SQL,
            [ids, BotTaskType.ROLE_AUTOMATION.value, ExecutionStatus.COMPLETED.value],
        )
        runs: dict[uuid.UUID, RoleRun] = {}
        for row in rows:
            result = row["result"]
            if isinstance(result, str):
                result = json.loads(result)
            cohort_id = uuid.UUID(str(row["cohort_id"]))
            runs[cohort_id] = RoleRun(
                id=uuid.UUID(str(row["id"])),
                cohort_id=cohort_id,
                status=ExecutionStatus(row["status"]),
                result=result if isinstance(result, dict) else {},
                created_at=row["created_at"],
            )
        return runs

    async def has_running(self, bot_task_id: int, target_id: int | None) -> bool:
        query = DiscordBotExecutionModel.filter(bot_task_id=bot_task_id, status__in=_RUNNING)
        query = (
            query.filter(target_id=target_id)
            if target_id is not None
            else query.filter(target_id__isnull=True)
        )
        return await query.exists()

    async def set_progress(self, execution_id: uuid.UUID, progress: dict[str, Any]) -> bool:
        updated = await DiscordBotExecutionModel.filter(
            id=execution_id, status=ExecutionStatus.IN_PROGRESS
        ).update(progress=progress)
        return bool(updated)


def _progress_at(progress: object) -> datetime | None:
    updated = progress.get("updated_at") if isinstance(progress, dict) else None
    if not isinstance(updated, str):
        return None
    try:
        return datetime.fromisoformat(updated)
    except ValueError:
        return None


def _cohort_run(row: dict[str, Any]) -> CohortRun:
    progress = row["progress"]
    if isinstance(progress, str):
        progress = json.loads(progress)
    return CohortRun(
        id=row["id"],
        bot_task_id=row["bot_task_id"],
        task_type=BotTaskType(row["bot_task__task_type"]),
        cohort_id=row["cohort_id"],
        status=ExecutionStatus(row["status"]),
        failure_reason=ExecutionFailureReason(row["failure_reason"])
        if row["failure_reason"]
        else None,
        scheduled_at=row["scheduled_at"],
        created_at=row["created_at"],
        started_at=row["started_at"],
        progress_at=_progress_at(progress),
    )
