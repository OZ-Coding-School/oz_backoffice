"""디스코드 대시보드 — 수료생·취업지원 탭 (decisions G9·G11·G19, 계획 DB-10b).

원본 AlumniDashboardService를 옮겼다.

수료생·취업지원 서버는 데이터 범위 전체만 본다(G9). 섹션은 `discord.guild.read` 전체 범위가 없으면
None이고, 호출은 `discord.*` 조회 권한 중 하나가 있으면 된다(G19, 과정 운영 탭과 같음).
서버 이름·인원·봇 참여는 서버 목록과 같은 Discord 캐시(5분)를 쓰고, Discord 조회가 실패해도
나머지는 돌려준다(이름·인원·봇 참여가 None).
"""

import logging
import uuid
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Protocol

from app.contexts.access.application.permissions import PermissionChecker
from app.contexts.discord.application.dashboard import OTHER_READS, TASK_READ
from app.contexts.discord.application.executions import ExecutionView
from app.contexts.discord.domain.alumni_dashboard import (
    CourseCounts,
    InactiveReason,
    RoleChangeDay,
    RoleChangeTotals,
    course_counts,
    inactive_reason,
    issue_counts,
    latest_completed,
    role_change_daily,
    role_change_totals,
    role_counts,
    task_by_guild,
)
from app.contexts.discord.domain.dashboard import (
    RECENT_FAILED_HOURS,
    RECENT_FAILED_LIMIT,
    UNMATCHED_LOOKBACK_HOURS,
    day_start,
    days_between,
)
from app.contexts.discord.domain.enums import DiscordGuildType, ExecutionStatus
from app.contexts.discord.domain.executions import ExecutionFilter, ExecutionRepository
from app.contexts.discord.domain.guilds import (
    ConnectedGuild,
    ConnectedGuildRepository,
    GuildInfo,
)
from app.contexts.discord.domain.tasks import BotTask, BotTaskRepository, next_runs
from app.shared.errors import AppError, PermissionDeniedError
from app.shared.time import business_date

logger = logging.getLogger(__name__)

GUILD_READ = "discord.guild.read"
ALUMNI, INTERNSHIP = DiscordGuildType.ALUMNI, DiscordGuildType.INTERNSHIP


class BotGuilds(Protocol):
    """봇이 들어간 서버 (캐시, `GuildService.bot_guilds`)."""

    async def bot_guilds(self) -> list[GuildInfo]: ...


class BootcampNames(Protocol):
    """과정 코드 → 과정 이름 (composition이 학사로 구현)."""

    async def bootcamp_names(self, codes: set[str]) -> dict[str, str]: ...


# ------------------------------------------------------------------ 결과
@dataclass(frozen=True, slots=True)
class GuildSnapshot:
    guild_id: str  # Discord 서버 ID
    name: str | None
    member_count: int | None
    presence_count: int | None
    bot_in_guild: bool | None  # Discord 조회 실패면 None


@dataclass(frozen=True, slots=True)
class AlumniGuild:
    guild: GuildSnapshot
    task: BotTask | None
    next_run_at: datetime | None  # 작업·대상이 켜져 있을 때만


@dataclass(frozen=True, slots=True)
class NextRun:
    task: BotTask
    guild_id: str
    scheduled_at: datetime


@dataclass(frozen=True, slots=True)
class MemberIssue:
    guild_id: str
    execution_id: uuid.UUID
    executed_at: datetime
    unmatched_count: int
    invalid_nickname_count: int
    grant_failed_count: int


@dataclass(frozen=True, slots=True)
class InactiveGuild:
    guild_id: str
    reason: InactiveReason


@dataclass(frozen=True, slots=True)
class AlumniSection:
    guilds: list[AlumniGuild]
    today_executions: dict[ExecutionStatus, int]
    next_run: NextRun | None
    failed_count: int
    failed_recent: list[ExecutionView]
    member_issues: list[MemberIssue]
    inactive: list[InactiveGuild]


@dataclass(frozen=True, slots=True)
class AlumniSummary:
    generated_at: datetime
    alumni: AlumniSection | None
    internship: list[GuildSnapshot] | None


@dataclass(frozen=True, slots=True)
class AlumniCourseStatus:
    counts: CourseCounts
    course_name: str | None


@dataclass(frozen=True, slots=True)
class AlumniGuildStatus:
    guild_id: str
    name: str | None
    execution_id: uuid.UUID | None
    executed_at: datetime | None
    role_counts: dict[str, int | None] | None
    course_counts: list[AlumniCourseStatus] | None


def _denied() -> PermissionDeniedError:
    return PermissionDeniedError("대시보드를 볼 권한이 없습니다.", code="permission_denied")


def _snapshot(guild_id: str, discord: dict[str, GuildInfo] | None) -> GuildSnapshot:
    info = discord.get(guild_id) if discord is not None else None
    return GuildSnapshot(
        guild_id=guild_id,
        name=info.name if info else None,
        member_count=info.approximate_member_count if info else None,
        presence_count=info.approximate_presence_count if info else None,
        bot_in_guild=None if discord is None else info is not None,
    )


class AlumniDashboardService:
    def __init__(
        self,
        *,
        guilds: ConnectedGuildRepository,
        tasks: BotTaskRepository,
        executions: ExecutionRepository,
        bot_guilds: BotGuilds,
        bootcamps: BootcampNames,
        permissions: PermissionChecker,
    ) -> None:
        self._guilds = guilds
        self._tasks = tasks
        self._executions = executions
        self._bot_guilds = bot_guilds
        self._bootcamps = bootcamps
        self._permissions = permissions

    # ------------------------------------------------------------------ 요약
    async def summary(self, user_id: uuid.UUID, *, now: datetime) -> AlumniSummary:
        if not await self._can_read(user_id):
            return AlumniSummary(now, None, None)
        alumni = await self._guilds.list_by_type(ALUMNI)
        internship = await self._guilds.list_by_type(INTERNSHIP)
        discord = await self._discord() if alumni or internship else None
        return AlumniSummary(
            generated_at=now,
            alumni=await self._alumni_section(alumni, discord, now=now),
            internship=[_snapshot(g.discord_guild_id, discord) for g in internship],
        )

    async def _alumni_section(
        self, records: list[ConnectedGuild], discord: dict[str, GuildInfo] | None, *, now: datetime
    ) -> AlumniSection:
        tasks = task_by_guild(await self._tasks.list_guild_tasks(ALUMNI))
        guilds: list[AlumniGuild] = []
        inactive: list[InactiveGuild] = []
        next_run: NextRun | None = None
        for record in records:
            snapshot = _snapshot(record.discord_guild_id, discord)
            task = tasks.get(record.id)
            upcoming = None
            if task is not None and task.is_active and task.guild_target_active:
                upcoming = next(iter(next_runs(task, now=now, count=1)), None)
                if upcoming is not None and (next_run is None or upcoming < next_run.scheduled_at):
                    next_run = NextRun(task, record.discord_guild_id, upcoming)
            guilds.append(AlumniGuild(snapshot, task, upcoming))
            if (reason := inactive_reason(snapshot.bot_in_guild, task)) is not None:
                inactive.append(InactiveGuild(record.discord_guild_id, reason))

        where = ExecutionFilter(target_type=ALUMNI)
        today = business_date(now)
        counts = await self._executions.count_by_status(
            replace(where, created_from=day_start(today))
        )
        failed, failed_count = await self._executions.search(
            replace(
                where,
                status=ExecutionStatus.FAILED,
                created_from=now - timedelta(hours=RECENT_FAILED_HOURS),
            ),
            limit=RECENT_FAILED_LIMIT,
            offset=0,
        )
        failed_tasks = {
            t.id: t for t in await self._tasks.list_by_ids([e.bot_task_id for e in failed])
        }
        return AlumniSection(
            guilds=guilds,
            today_executions=counts,
            next_run=next_run,
            failed_count=failed_count,
            failed_recent=[ExecutionView(e, failed_tasks.get(e.bot_task_id)) for e in failed],
            member_issues=await self._member_issues(records, now=now),
            inactive=inactive,
        )

    async def _member_issues(
        self, records: list[ConnectedGuild], *, now: datetime
    ) -> list[MemberIssue]:
        discord_ids = {r.id: r.discord_guild_id for r in records}
        runs = await self._executions.guild_role_runs(
            ALUMNI, created_from=now - timedelta(hours=UNMATCHED_LOOKBACK_HOURS)
        )
        issues: list[MemberIssue] = []
        for guild_id, run in latest_completed(runs).items():
            counts = issue_counts(run)
            if counts is None or guild_id not in discord_ids:
                continue
            issues.append(
                MemberIssue(
                    guild_id=discord_ids[guild_id],
                    execution_id=run.id,
                    executed_at=run.created_at,
                    **counts,
                )
            )
        return issues

    # ------------------------------------------------------------------ 수료생 현황
    async def status(self, user_id: uuid.UUID) -> list[AlumniGuildStatus] | None:
        if not await self._can_read(user_id):
            return None
        records = await self._guilds.list_by_type(ALUMNI)
        runs = {run.guild_id: run for run in await self._executions.latest_role_count_runs(ALUMNI)}
        courses = {run.guild_id: course_counts(run.result) for run in runs.values()}
        names = await self._bootcamps.bootcamp_names(
            {c.course_code for items in courses.values() for c in items}
        )
        discord = await self._discord() if records else None
        result: list[AlumniGuildStatus] = []
        for record in records:
            name = _snapshot(record.discord_guild_id, discord).name
            run = runs.get(record.id)
            if run is None:
                result.append(
                    AlumniGuildStatus(record.discord_guild_id, name, None, None, None, None)
                )
                continue
            result.append(
                AlumniGuildStatus(
                    guild_id=record.discord_guild_id,
                    name=name,
                    execution_id=run.id,
                    executed_at=run.created_at,
                    role_counts=role_counts(run.result),
                    course_counts=[
                        AlumniCourseStatus(c, names.get(c.course_code)) for c in courses[record.id]
                    ],
                )
            )
        return result

    # ------------------------------------------------------------------ 역할 변경 추이
    async def role_change_stats(
        self, user_id: uuid.UUID, *, days: int, now: datetime
    ) -> tuple[RoleChangeTotals, list[RoleChangeDay]] | None:
        if not await self._can_read(user_id):
            return None
        today = business_date(now)
        start = today - timedelta(days=days - 1)
        runs = await self._executions.guild_role_runs(ALUMNI, created_from=day_start(start))
        return role_change_totals(runs), role_change_daily(runs, days_between(start, today))

    # ------------------------------------------------------------------ 내부
    async def _can_read(self, user_id: uuid.UUID) -> bool:
        """수료생·취업지원 섹션을 볼 수 있는지 (서버 조회 전체 범위).

        디스코드 조회 권한이 하나도 없으면 403."""
        guild_scope = await self._permissions.scope_of(user_id, GUILD_READ)
        if guild_scope.is_global:
            return True
        if not guild_scope.is_empty:
            return False
        for code in (TASK_READ, *OTHER_READS):
            if not (await self._permissions.scope_of(user_id, code)).is_empty:
                return False
        raise _denied()

    async def _discord(self) -> dict[str, GuildInfo] | None:
        try:
            return {g.id: g for g in await self._bot_guilds.bot_guilds()}
        except AppError as e:  # 봇 토큰 없음·Discord 장애: 이름·인원·봇 참여만 비운다
            logger.warning("대시보드 Discord 서버 정보 조회 실패 - %s", e.code)
            return None
