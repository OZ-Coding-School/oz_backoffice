"""디스코드 대시보드 — 과정 운영 (decisions G19·G42, 계획 DB-10a·DB-10e, 원본 DashboardService).

새 권한 없이 기존 권한으로 섹션별로 센다(G19). 호출은 `discord.*` 조회 권한 중 하나가 있으면 되고,
섹션마다 필요한 권한이 없으면 그 섹션은 None(화면에서 숨김)이다.
- 기수 단계 수·서버 미연결 기수·기수 일정: `discord.guild.read` 담당 범위
- 오늘 실행·최근 실패·명단에 없는 멤버·다음 예약 메시지·역할부여 현황·자동화 일정:
  `discord.task.read` 담당 범위
"""

import logging
import uuid
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from enum import StrEnum
from typing import Protocol

from app.contexts.access.application.permissions import (
    PermissionChecker,
    PermissionScope,
    PermissionTarget,
)
from app.contexts.discord.application.bot_tasks import TaskCohort
from app.contexts.discord.application.executions import ExecutionView
from app.contexts.discord.domain.dashboard import (
    BOOTCAMP_DASHBOARD_DAYS,
    READINESS_DAYS,
    RECENT_FAILED_HOURS,
    RECENT_FAILED_LIMIT,
    UNMATCHED_LOOKBACK_HOURS,
    AutomationKind,
    CohortEvent,
    CohortEventKind,
    CohortRun,
    OutcomeDay,
    PhaseRow,
    RoleDay,
    RoleNumbers,
    RoleRun,
    StageCounts,
    TodayNumbers,
    cohort_events,
    cohort_view_from,
    cohort_view_start,
    day_start,
    days_between,
    last_finished,
    latest_completed,
    outcome_daily,
    phase_rows,
    role_daily,
    role_events,
    role_numbers,
    role_period_end,
    stage_counts,
    today_numbers,
)
from app.contexts.discord.domain.enums import (
    BotTaskType,
    CohortStage,
    ExecutionFailureReason,
    ExecutionStatus,
)
from app.contexts.discord.domain.executions import (
    ExecutionFilter,
    ExecutionRepository,
    FailureCategory,
    failure_category,
)
from app.contexts.discord.domain.guild_template_applications import (
    LatestApplication,
    TemplateApplicationRepository,
)
from app.contexts.discord.domain.guilds import GuildInfo
from app.contexts.discord.domain.schedule import RolePhase, cohort_stage, role_phase
from app.contexts.discord.domain.tasks import (
    BotTask,
    BotTaskRepository,
    TaskTargetRepository,
    next_send_at,
    run_times_between,
    send_times_between,
)
from app.shared.errors import AppError, NotFoundError, PermissionDeniedError
from app.shared.time import business_date

logger = logging.getLogger(__name__)

GUILD_READ = "discord.guild.read"
TASK_READ = "discord.task.read"
TEMPLATE_READ = "discord.guild_template.read"
OTHER_READS = ("discord.message_template.read", TEMPLATE_READ)


@dataclass(frozen=True, slots=True)
class DashboardBootcamp:
    id: uuid.UUID
    name: str
    code: str


class DashboardCohorts(Protocol):
    """기수·과정 정보 (composition이 학사로 구현, `DiscordTaskCohortsComposer`)."""

    async def get_many(self, cohort_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, TaskCohort]: ...
    async def list_unfinished(self, today: date) -> list[TaskCohort]:
        """종강일이 오늘 이후인 기수 (보관 제외)."""
        ...

    async def get_bootcamp(self, bootcamp_id: uuid.UUID) -> DashboardBootcamp | None: ...
    async def list_by_bootcamp(self, bootcamp_id: uuid.UUID) -> list[TaskCohort]:
        """이 과정의 기수 전체 (보관 제외, 과정 대시보드 G41)."""
        ...

    async def roster_counts(self, cohort_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, int]:
        """기수별 과정-기수 명단 인원 (역할부여 명단 규칙, 과정 대시보드 G42)."""
        ...


class BotGuilds(Protocol):
    """봇이 들어간 서버 (캐시, `GuildService.bot_guilds`)."""

    async def bot_guilds(self) -> list[GuildInfo]: ...


# ------------------------------------------------------------------ 결과
@dataclass(frozen=True, slots=True)
class UnlinkedCohort:
    cohort: TaskCohort
    stage: CohortStage


@dataclass(frozen=True, slots=True)
class FailedExecutions:
    count: int
    recent: list[ExecutionView]


@dataclass(frozen=True, slots=True)
class UnmatchedCohort:
    cohort: TaskCohort
    phase: RolePhase
    unmatched_count: int
    execution_id: uuid.UUID
    executed_at: datetime


@dataclass(frozen=True, slots=True)
class NextMessage:
    task: BotTask
    cohort: TaskCohort
    send_at: datetime


@dataclass(frozen=True, slots=True)
class MessageSummary:
    next: NextMessage | None


@dataclass(frozen=True, slots=True)
class DashboardSummary:
    generated_at: datetime
    cohorts: StageCounts | None
    unlinked_cohorts: list[UnlinkedCohort] | None
    today_executions: dict[ExecutionStatus, int] | None
    failed_executions: FailedExecutions | None
    unmatched: list[UnmatchedCohort] | None
    messages: MessageSummary | None


class RoleStatsView(StrEnum):
    ALL = "ALL"  # 전체: 범위 안의 모든 과정 (행 = 과정)
    BOOTCAMP = "BOOTCAMP"  # 과정별: 한 과정의 기수 (행 = 기수)
    COHORT = "COHORT"  # 기수별: 한 기수의 역할부여 기간 (행 = 역할 단계)


@dataclass(frozen=True, slots=True)
class RoleTotals:
    cohort_count: int  # 집계에 포함된 기수 수
    active_cohort_count: int  # 그중 지금 역할부여 기간인 기수 수
    numbers: RoleNumbers


@dataclass(frozen=True, slots=True)
class BootcampRow:
    bootcamp: DashboardBootcamp
    cohorts: list[TaskCohort]
    numbers: RoleNumbers


@dataclass(frozen=True, slots=True)
class CohortRow:
    cohort: TaskCohort
    phase: RolePhase | None
    period_end: date
    numbers: RoleNumbers


@dataclass(frozen=True, slots=True)
class ActiveRoleCohort:
    cohort: TaskCohort
    phase: RolePhase


@dataclass(frozen=True, slots=True)
class RoleStats:
    view: RoleStatsView
    period_start: date
    period_end: date
    bootcamp: DashboardBootcamp | None
    cohort: TaskCohort | None
    totals: RoleTotals
    daily: list[RoleDay]
    bootcamp_rows: list[BootcampRow]
    cohort_rows: list[CohortRow]
    phase_rows: list[PhaseRow]
    active_cohorts: list[ActiveRoleCohort]


@dataclass(frozen=True, slots=True)
class UpcomingAutomation:
    kind: AutomationKind
    date: date
    at: datetime | None
    task: BotTask
    cohort: TaskCohort
    phase: RolePhase | None


@dataclass(frozen=True, slots=True)
class UpcomingCohortEvent:
    kind: CohortEventKind
    date: date
    cohort: TaskCohort


@dataclass(frozen=True, slots=True)
class Upcoming:
    today: date
    until: date
    automations: list[UpcomingAutomation] | None
    cohort_events: list[UpcomingCohortEvent] | None


# ------------------------------------------------------------------ 과정 대시보드 (G42)
class BotState(StrEnum):
    REGISTERED = "REGISTERED"  # 서버 연결 + 봇 참여
    MISSING = "MISSING"  # 연결한 서버에 봇이 없다
    UNLINKED = "UNLINKED"  # 서버 미연결
    UNKNOWN = "UNKNOWN"  # Discord 조회 실패로 확인할 수 없다


class IssueKind(StrEnum):
    FAILED = "FAILED"  # 마지막 끝난 실행이 실패
    STALE = "STALE"  # 멈춘 실행
    NOT_READY = "NOT_READY"  # 곧 실행할 작업의 기수 서버가 준비되지 않음


@dataclass(frozen=True, slots=True)
class BotRegistration:
    stages: StageCounts
    registered: int
    unlinked: int
    missing: int
    unknown: int


@dataclass(frozen=True, slots=True)
class BootcampSummary:
    bot: BotRegistration | None  # discord.guild.read
    today: TodayNumbers | None  # discord.task.read
    issue_count: int | None  # discord.task.read


@dataclass(frozen=True, slots=True)
class DashboardIssue:
    kind: IssueKind
    task: BotTask
    cohort: TaskCohort
    at: datetime  # 실패·멈춤: 실행 시각, 준비 안 됨: 다음 실행 시각
    execution_id: uuid.UUID | None
    status: ExecutionStatus | None
    failure_reason: ExecutionFailureReason | None
    bot_state: BotState | None  # 준비 안 됨의 사유


@dataclass(frozen=True, slots=True)
class TodayRow:
    task: BotTask
    cohort: TaskCohort
    runs: list[CohortRun]
    scheduled: list[datetime]  # 아직 실행하지 않은 남은 예정


@dataclass(frozen=True, slots=True)
class FailureCount:
    category: FailureCategory
    count: int


@dataclass(frozen=True, slots=True)
class OutcomeTrend:
    start: date
    end: date
    daily: list[OutcomeDay]
    failures: list[FailureCount]


@dataclass(frozen=True, slots=True)
class CohortGuild:
    guild_id: str | None
    name: str | None
    member_count: int | None
    bot_state: BotState


@dataclass(frozen=True, slots=True)
class CohortStatusRow:
    cohort: TaskCohort
    stage: CohortStage
    guild: CohortGuild | None  # discord.guild.read
    roster_count: int | None  # discord.task.read, 진행 중 기수만
    last_role_run: RoleRun | None  # discord.task.read
    role_readable: bool
    last_application: LatestApplication | None  # discord.guild_template.read
    application_readable: bool


@dataclass(frozen=True, slots=True)
class BootcampDashboard:
    generated_at: datetime
    bootcamp: DashboardBootcamp
    summary: BootcampSummary
    issues: list[DashboardIssue] | None  # discord.task.read
    today: list[TodayRow] | None  # discord.task.read
    trend: OutcomeTrend | None  # discord.task.read
    cohorts: list[CohortStatusRow]


@dataclass(frozen=True, slots=True)
class _Target:
    task: BotTask
    cohort: TaskCohort


def _denied() -> PermissionDeniedError:
    return PermissionDeniedError("대시보드를 볼 권한이 없습니다.", code="permission_denied")


def _visible(scope: PermissionScope, cohort: TaskCohort) -> bool:
    return (
        scope.is_global or cohort.id in scope.cohort_ids or cohort.bootcamp_id in scope.bootcamp_ids
    )


def _cohort_order(cohort: TaskCohort) -> tuple[str, int]:
    return cohort.bootcamp_code, cohort.cohort_number


class DashboardService:
    def __init__(
        self,
        *,
        tasks: BotTaskRepository,
        targets: TaskTargetRepository,
        executions: ExecutionRepository,
        cohorts: DashboardCohorts,
        permissions: PermissionChecker,
        applications: TemplateApplicationRepository | None = None,
        bot_guilds: BotGuilds | None = None,
    ) -> None:
        self._tasks = tasks
        self._targets = targets
        self._executions = executions
        self._cohorts = cohorts
        self._permissions = permissions
        self._applications = applications
        self._bot_guilds = bot_guilds

    # ------------------------------------------------------------------ 요약
    async def summary(self, user_id: uuid.UUID, *, now: datetime) -> DashboardSummary:
        guild_scope, task_scope = await self._scopes(user_id)
        today = business_date(now)
        cohorts: StageCounts | None = None
        unlinked: list[UnlinkedCohort] | None = None
        if not guild_scope.is_empty:
            visible = [
                c for c in await self._cohorts.list_unfinished(today) if _visible(guild_scope, c)
            ]
            cohorts = stage_counts((c.schedule for c in visible), today)
            unlinked = [
                UnlinkedCohort(c, cohort_stage(c.schedule, today))
                for c in sorted(visible, key=lambda c: (c.schedule.start_date, c.cohort_number))
                if c.discord_guild_id is None
            ]
        if task_scope.is_empty:
            return DashboardSummary(now, cohorts, unlinked, None, None, None, None)
        scoped = _scoped(ExecutionFilter(), task_scope)
        today_counts = await self._executions.count_by_status(
            replace(scoped, created_from=day_start(today))
        )
        failed, failed_count = await self._executions.search(
            replace(
                scoped,
                status=ExecutionStatus.FAILED,
                created_from=now - timedelta(hours=RECENT_FAILED_HOURS),
            ),
            limit=RECENT_FAILED_LIMIT,
            offset=0,
        )
        tasks = {t.id: t for t in await self._tasks.list_by_ids([e.bot_task_id for e in failed])}
        return DashboardSummary(
            generated_at=now,
            cohorts=cohorts,
            unlinked_cohorts=unlinked,
            today_executions=today_counts,
            failed_executions=FailedExecutions(
                failed_count, [ExecutionView(e, tasks.get(e.bot_task_id)) for e in failed]
            ),
            unmatched=await self._unmatched(scoped, now=now, today=today),
            messages=MessageSummary(await self._next_message(task_scope, now=now)),
        )

    async def _unmatched(
        self, scoped: ExecutionFilter, *, now: datetime, today: date
    ) -> list[UnmatchedCohort]:
        runs = await self._executions.role_runs(
            replace(scoped, created_from=now - timedelta(hours=UNMATCHED_LOOKBACK_HOURS))
        )
        latest = latest_completed(runs)
        cohorts = await self._cohorts.get_many(latest)
        items: list[UnmatchedCohort] = []
        for cohort_id, run in latest.items():
            cohort = cohorts.get(cohort_id)
            phase = role_phase(cohort.schedule, today) if cohort else None
            count = run.count("unmatched_count")
            if cohort is None or phase is None or count <= 0:
                continue
            items.append(UnmatchedCohort(cohort, phase, count, run.id, run.created_at))
        return sorted(items, key=lambda item: -item.unmatched_count)

    async def _next_message(self, scope: PermissionScope, *, now: datetime) -> NextMessage | None:
        best: NextMessage | None = None
        for target in await self._targets_of(scope, (BotTaskType.RESERVATION_MESSAGE,)):
            if target.task.send_immediately:
                continue
            at = next_send_at(target.task, target.cohort.schedule, now=now)
            if at is not None and (best is None or at < best.send_at):
                best = NextMessage(target.task, target.cohort, at)
        return best

    # ------------------------------------------------------------------ 과정 대시보드 (G42)
    async def bootcamp_dashboard(
        self, user_id: uuid.UUID, bootcamp_id: uuid.UUID, *, now: datetime
    ) -> BootcampDashboard:
        """선택한 과정의 종료 전 기수(준비·모집/베이스캠프·진행 중)만 본다."""
        guild_scope, task_scope = await self._scopes(user_id)
        template_scope = await self._permissions.scope_of(user_id, TEMPLATE_READ)
        bootcamp = await self._cohorts.get_bootcamp(bootcamp_id)
        if bootcamp is None:
            raise NotFoundError("과정을 찾을 수 없습니다.", code="bootcamp_not_found")
        all_cohorts = await self._cohorts.list_by_bootcamp(bootcamp_id)
        scopes = (guild_scope, task_scope, template_scope)
        covered = any(s.is_global or bootcamp_id in s.bootcamp_ids for s in scopes)
        if not covered and not any(_visible(s, c) for s in scopes for c in all_cohorts):
            raise _denied()
        today = business_date(now)
        cohorts = sorted(
            (c for c in all_cohorts if cohort_stage(c.schedule, today) is not CohortStage.FINISHED),
            key=lambda c: (_STAGE_RANK[cohort_stage(c.schedule, today)], c.schedule.start_date),
        )
        guild_cohorts = [c for c in cohorts if _visible(guild_scope, c)]
        task_cohorts = [c for c in cohorts if _visible(task_scope, c)]
        template_ids = {c.id for c in cohorts if _visible(template_scope, c)}
        shown = [
            c for c in cohorts if c in guild_cohorts or c in task_cohorts or c.id in template_ids
        ]

        discord = await self._discord() if guild_cohorts or task_cohorts else None
        states = {c.id: _bot_state(c, discord) for c in cohorts}

        bot: BotRegistration | None = None
        if not guild_scope.is_empty:
            guild_states = [states[c.id] for c in guild_cohorts]
            bot = BotRegistration(
                stages=stage_counts((c.schedule for c in guild_cohorts), today),
                registered=guild_states.count(BotState.REGISTERED),
                unlinked=guild_states.count(BotState.UNLINKED),
                missing=guild_states.count(BotState.MISSING),
                unknown=guild_states.count(BotState.UNKNOWN),
            )

        issues: list[DashboardIssue] | None = None
        today_rows: list[TodayRow] | None = None
        trend: OutcomeTrend | None = None
        today_counts: TodayNumbers | None = None
        latest_roles: dict[uuid.UUID, RoleRun] = {}
        rosters: dict[uuid.UUID, int] = {}
        task_ids = {c.id for c in task_cohorts}
        if not task_scope.is_empty:
            start = today - timedelta(days=BOOTCAMP_DASHBOARD_DAYS - 1)
            where = _scoped(
                ExecutionFilter(bootcamp_id=bootcamp_id, created_from=day_start(start)), task_scope
            )
            runs = [r for r in await self._executions.cohort_runs(where) if r.cohort_id in task_ids]
            targets = [
                t
                for t in await self._targets_of(
                    task_scope, (BotTaskType.RESERVATION_MESSAGE, BotTaskType.ROLE_AUTOMATION)
                )
                if t.cohort.id in task_ids
            ]
            tasks: dict[int, BotTask] = {
                t.id: t
                for t in await self._tasks.list_by_ids(list({r.bot_task_id for r in runs}))
                if t.id is not None
            }
            tasks.update({t.task.id: t.task for t in targets if t.task.id is not None})
            by_id = {c.id: c for c in task_cohorts}
            issues = _issues(runs, targets, tasks, by_id, states, now=now)
            today_rows = _today_rows(runs, targets, tasks, by_id, now=now, today=today)
            today_counts = today_numbers(
                (r for r in runs if r.day == today), sum(len(r.scheduled) for r in today_rows)
            )
            finished = [r for r in runs if r.status in _ENDED]
            trend = OutcomeTrend(
                start=start,
                end=today,
                daily=outcome_daily(finished, days_between(start, today)),
                failures=_failure_counts(finished),
            )
            latest_roles = await self._executions.latest_role_runs(task_ids)
            in_progress = [
                c.id
                for c in task_cohorts
                if cohort_stage(c.schedule, today) is CohortStage.IN_PROGRESS
            ]
            rosters = await self._cohorts.roster_counts(in_progress)
            for cohort_id in in_progress:
                rosters.setdefault(cohort_id, 0)
        applications: dict[uuid.UUID, LatestApplication] = {}
        if template_ids and self._applications is not None:
            applications = await self._applications.latest_by_cohorts(template_ids)
        guild_ids = {c.id for c in guild_cohorts}
        rows = [
            CohortStatusRow(
                cohort=c,
                stage=cohort_stage(c.schedule, today),
                guild=_cohort_guild(c, states[c.id], discord) if c.id in guild_ids else None,
                roster_count=rosters.get(c.id),
                last_role_run=latest_roles.get(c.id),
                role_readable=c.id in task_ids,
                last_application=applications.get(c.id),
                application_readable=c.id in template_ids,
            )
            for c in shown
        ]
        return BootcampDashboard(
            generated_at=now,
            bootcamp=bootcamp,
            summary=BootcampSummary(
                bot=bot,
                today=today_counts,
                issue_count=len(issues) if issues is not None else None,
            ),
            issues=issues,
            today=today_rows,
            trend=trend,
            cohorts=rows,
        )

    async def _discord(self) -> dict[str, GuildInfo] | None:
        if self._bot_guilds is None:
            return None
        try:
            return {g.id: g for g in await self._bot_guilds.bot_guilds()}
        except AppError as e:  # 봇 토큰 없음·Discord 장애: 봇 상태를 확인할 수 없음으로 둔다
            logger.warning("과정 대시보드 Discord 서버 정보 조회 실패 - %s", e.code)
            return None

    # ------------------------------------------------------------------ 역할부여 현황
    async def role_stats_all(self, user_id: uuid.UUID, *, days: int, now: datetime) -> RoleStats:
        scope = await self._task_scope(user_id)
        today = business_date(now)
        start = today - timedelta(days=days - 1)
        runs, cohorts = await self._load_runs(
            _scoped(ExecutionFilter(created_from=day_start(start)), scope)
        )
        by_bootcamp: dict[uuid.UUID, list[RoleRun]] = defaultdict(list)
        for run in runs:
            by_bootcamp[cohorts[run.cohort_id].bootcamp_id].append(run)
        rows: list[BootcampRow] = []
        for bootcamp_runs in by_bootcamp.values():
            ordered = _ordered({run.cohort_id for run in bootcamp_runs}, cohorts)
            first = ordered[0]
            rows.append(
                BootcampRow(
                    bootcamp=DashboardBootcamp(
                        first.bootcamp_id, first.bootcamp_name, first.bootcamp_code
                    ),
                    cohorts=ordered,
                    numbers=role_numbers(bootcamp_runs),
                )
            )
        rows.sort(key=lambda row: row.bootcamp.code)
        return await self._stats(
            scope,
            RoleStatsView.ALL,
            runs,
            cohorts,
            start=start,
            end=today,
            today=today,
            bootcamp_rows=rows,
        )

    async def role_stats_bootcamp(
        self, user_id: uuid.UUID, bootcamp_id: uuid.UUID, *, days: int, now: datetime
    ) -> RoleStats:
        scope = await self._task_scope(user_id)
        bootcamp = await self._cohorts.get_bootcamp(bootcamp_id)
        if bootcamp is None:
            raise NotFoundError("과정을 찾을 수 없습니다.", code="bootcamp_not_found")
        today = business_date(now)
        start = today - timedelta(days=days - 1)
        runs, cohorts = await self._load_runs(
            _scoped(ExecutionFilter(bootcamp_id=bootcamp_id, created_from=day_start(start)), scope)
        )
        by_cohort: dict[uuid.UUID, list[RoleRun]] = defaultdict(list)
        for run in runs:
            by_cohort[run.cohort_id].append(run)
        rows = [
            CohortRow(
                cohort=cohort,
                phase=role_phase(cohort.schedule, today),
                period_end=role_period_end(cohort.schedule),
                numbers=role_numbers(by_cohort[cohort.id]),
            )
            for cohort in _ordered(set(by_cohort), cohorts)
        ]
        return await self._stats(
            scope,
            RoleStatsView.BOOTCAMP,
            runs,
            cohorts,
            start=start,
            end=today,
            today=today,
            bootcamp=bootcamp,
            cohort_rows=rows,
        )

    async def role_stats_cohort(
        self, user_id: uuid.UUID, cohort_id: uuid.UUID, *, now: datetime
    ) -> RoleStats:
        scope = await self._task_scope(user_id)
        cohort = (await self._cohorts.get_many([cohort_id])).get(cohort_id)
        if cohort is None:
            raise NotFoundError("기수를 찾을 수 없습니다.", code="cohort_not_found")
        if not await self._permissions.has(user_id, TASK_READ, PermissionTarget.cohort(cohort_id)):
            raise _denied()
        today = business_date(now)
        schedule = cohort.schedule
        runs, cohorts = await self._load_runs(
            ExecutionFilter(cohort_id=cohort_id, created_from=day_start(cohort_view_from(schedule)))
        )
        cohorts.setdefault(cohort.id, cohort)
        start = cohort_view_start(schedule, runs, today)
        return await self._stats(
            scope,
            RoleStatsView.COHORT,
            runs,
            cohorts,
            start=start,
            end=role_period_end(schedule),
            today=today,
            cohort=cohort,
            phase_rows=phase_rows(schedule, start, runs, today),
        )

    async def _load_runs(
        self, where: ExecutionFilter
    ) -> tuple[list[RoleRun], dict[uuid.UUID, TaskCohort]]:
        runs = await self._executions.role_runs(where)
        cohorts = await self._cohorts.get_many({run.cohort_id for run in runs})
        return [run for run in runs if run.cohort_id in cohorts], cohorts

    async def _stats(
        self,
        scope: PermissionScope,
        view: RoleStatsView,
        runs: list[RoleRun],
        cohorts: dict[uuid.UUID, TaskCohort],
        *,
        start: date,
        end: date,
        today: date,
        bootcamp: DashboardBootcamp | None = None,
        cohort: TaskCohort | None = None,
        bootcamp_rows: list[BootcampRow] | None = None,
        cohort_rows: list[CohortRow] | None = None,
        phase_rows: list[PhaseRow] | None = None,
    ) -> RoleStats:
        counted = {run.cohort_id for run in runs} | ({cohort.id} if cohort else set())
        active = sum(1 for c in counted if role_phase(cohorts[c].schedule, today) is not None)
        return RoleStats(
            view=view,
            period_start=start,
            period_end=end,
            bootcamp=bootcamp,
            cohort=cohort,
            totals=RoleTotals(len(counted), active, role_numbers(runs)),
            daily=role_daily(runs, days_between(start, min(end, today))),
            bootcamp_rows=bootcamp_rows or [],
            cohort_rows=cohort_rows or [],
            phase_rows=phase_rows or [],
            active_cohorts=await self._active_role_cohorts(scope, today),
        )

    async def _active_role_cohorts(
        self, scope: PermissionScope, today: date
    ) -> list[ActiveRoleCohort]:
        """켜진 역할부여 작업의 켜진 대상 기수 중 지금 역할부여 기간인 기수.

        기수별 보기의 기본 선택에 쓴다."""
        seen: dict[uuid.UUID, ActiveRoleCohort] = {}
        for target in await self._targets_of(scope, (BotTaskType.ROLE_AUTOMATION,)):
            cohort = target.cohort
            phase = role_phase(cohort.schedule, today)
            if phase is not None and cohort.id not in seen:
                seen[cohort.id] = ActiveRoleCohort(cohort, phase)
        return sorted(seen.values(), key=lambda item: _cohort_order(item.cohort))

    # ------------------------------------------------------------------ 일정
    async def upcoming(
        self,
        user_id: uuid.UUID,
        *,
        days: int,
        now: datetime,
        bootcamp_id: uuid.UUID | None = None,
        cohort_id: uuid.UUID | None = None,
    ) -> Upcoming:
        """bootcamp_id·cohort_id가 있으면 그 과정·기수의 일정만 (G41)."""
        guild_scope, task_scope = await self._scopes(user_id)

        def wanted(cohort: TaskCohort) -> bool:
            if bootcamp_id is not None and cohort.bootcamp_id != bootcamp_id:
                return False
            return cohort_id is None or cohort.id == cohort_id

        today = business_date(now)
        until = today + timedelta(days=days)
        automations: list[UpcomingAutomation] | None = None
        events: list[UpcomingCohortEvent] | None = None
        if not task_scope.is_empty:
            automations = [
                a
                for a in await self._automations(task_scope, now=now, today=today, until=until)
                if wanted(a.cohort)
            ]
        if not guild_scope.is_empty:
            visible = {
                c.id: c
                for c in await self._cohorts.list_unfinished(today)
                if _visible(guild_scope, c) and wanted(c)
            }
            events = _events(
                cohort_events(((c.id, c.schedule) for c in visible.values()), today, until),
                visible,
            )
        return Upcoming(today, until, automations, events)

    async def _automations(
        self, scope: PermissionScope, *, now: datetime, today: date, until: date
    ) -> list[UpcomingAutomation]:
        end = day_start(until + timedelta(days=1))
        items: list[UpcomingAutomation] = []
        types = (BotTaskType.RESERVATION_MESSAGE, BotTaskType.ROLE_AUTOMATION)
        for target in await self._targets_of(scope, types):
            task, cohort = target.task, target.cohort
            if task.is_message:
                if task.send_immediately:
                    continue
                for at in send_times_between(task, cohort.schedule, start=now, end=end):
                    items.append(
                        UpcomingAutomation(
                            AutomationKind.MESSAGE, business_date(at), at, task, cohort, None
                        )
                    )
                continue
            today_phase = role_phase(cohort.schedule, today)
            if today_phase is not None:
                next_at = next_send_at(task, cohort.schedule, now=now)
                today_at = next_at if next_at and business_date(next_at) == today else None
                items.append(
                    UpcomingAutomation(
                        AutomationKind.ROLE_AUTOMATION, today, today_at, task, cohort, today_phase
                    )
                )
            for event in role_events(cohort.schedule, today, until):
                items.append(
                    UpcomingAutomation(event.kind, event.date, None, task, cohort, event.phase)
                )
        return sorted(
            items,
            key=lambda item: (
                item.date,
                item.at is None,
                item.at or now,
                *_cohort_order(item.cohort),
            ),
        )

    # ------------------------------------------------------------------ 내부
    async def _scopes(self, user_id: uuid.UUID) -> tuple[PermissionScope, PermissionScope]:
        """(서버 조회 범위, 작업 조회 범위). 디스코드 조회 권한이 하나도 없으면 403."""
        guild_scope = await self._permissions.scope_of(user_id, GUILD_READ)
        task_scope = await self._permissions.scope_of(user_id, TASK_READ)
        if guild_scope.is_empty and task_scope.is_empty:
            for code in OTHER_READS:
                if not (await self._permissions.scope_of(user_id, code)).is_empty:
                    break
            else:
                raise _denied()
        return guild_scope, task_scope

    async def _task_scope(self, user_id: uuid.UUID) -> PermissionScope:
        scope = await self._permissions.scope_of(user_id, TASK_READ)
        if scope.is_empty:
            raise _denied()
        return scope

    async def _targets_of(
        self, scope: PermissionScope, types: Sequence[BotTaskType]
    ) -> list[_Target]:
        """켜진 기수 대상 작업의 켜진 대상 기수 중 범위 안."""
        tasks = {
            t.id: t
            for t in await self._tasks.list_active()
            if t.task_type in types and not t.is_guild_task and t.id is not None
        }
        targets = [t for t in await self._targets.list_by_tasks(list(tasks)) if t.is_active]
        cohorts = await self._cohorts.get_many({t.cohort_id for t in targets})
        visible: list[_Target] = []
        for target in targets:
            cohort = cohorts.get(target.cohort_id)
            if cohort is not None and _visible(scope, cohort):
                visible.append(_Target(tasks[target.bot_task_id], cohort))
        return visible


def _scoped(where: ExecutionFilter, scope: PermissionScope) -> ExecutionFilter:
    if scope.is_global:
        return where
    return replace(
        where, visible_cohort_ids=scope.cohort_ids, visible_bootcamp_ids=scope.bootcamp_ids
    )


def _ordered(
    cohort_ids: Iterable[uuid.UUID], cohorts: dict[uuid.UUID, TaskCohort]
) -> list[TaskCohort]:
    """최근 기수 먼저."""
    return sorted((cohorts[i] for i in cohort_ids), key=lambda c: (-c.cohort_number, str(c.id)))


def _events(
    events: list[CohortEvent], cohorts: dict[uuid.UUID, TaskCohort]
) -> list[UpcomingCohortEvent]:
    order = list(CohortEventKind)
    items = [UpcomingCohortEvent(e.kind, e.date, cohorts[e.cohort_id]) for e in events]
    return sorted(
        items, key=lambda item: (item.date, order.index(item.kind), *_cohort_order(item.cohort))
    )


_STAGE_RANK = {
    CohortStage.IN_PROGRESS: 0,
    CohortStage.RECRUITING: 1,
    CohortStage.PREPARING: 2,
    CohortStage.FINISHED: 3,
}
_ENDED = (ExecutionStatus.COMPLETED, ExecutionStatus.FAILED)
_ISSUE_ORDER = list(IssueKind)


def _bot_state(cohort: TaskCohort, discord: dict[str, GuildInfo] | None) -> BotState:
    if cohort.discord_guild_id is None:
        return BotState.UNLINKED
    if discord is None:
        return BotState.UNKNOWN
    return BotState.REGISTERED if cohort.discord_guild_id in discord else BotState.MISSING


def _cohort_guild(
    cohort: TaskCohort, state: BotState, discord: dict[str, GuildInfo] | None
) -> CohortGuild:
    info = discord.get(cohort.discord_guild_id) if discord and cohort.discord_guild_id else None
    return CohortGuild(
        guild_id=cohort.discord_guild_id,
        name=info.name if info else None,
        member_count=info.approximate_member_count if info else None,
        bot_state=state,
    )


def _issues(
    runs: list[CohortRun],
    targets: list[_Target],
    tasks: dict[int, BotTask],
    cohorts: dict[uuid.UUID, TaskCohort],
    states: dict[uuid.UUID, BotState],
    *,
    now: datetime,
) -> list[DashboardIssue]:
    """확인할 문제 (G42): 마지막 끝난 실행 실패(켜진 대상만) · 멈춘 실행 · 서버 준비 안 됨."""
    issues: list[DashboardIssue] = []
    latest = last_finished(runs)
    for target in targets:
        task, cohort = target.task, target.cohort
        if task.id is None:
            continue
        last = latest.get((task.id, cohort.id))
        if last is not None and last.status is ExecutionStatus.FAILED:
            issues.append(
                DashboardIssue(
                    IssueKind.FAILED,
                    task,
                    cohort,
                    last.at,
                    last.id,
                    last.status,
                    last.failure_reason,
                    None,
                )
            )
        state = states.get(cohort.id)
        if state in (BotState.UNLINKED, BotState.MISSING) and not task.send_immediately:
            at = next_send_at(task, cohort.schedule, now=now)
            if at is not None and at <= now + timedelta(days=READINESS_DAYS):
                issues.append(
                    DashboardIssue(IssueKind.NOT_READY, task, cohort, at, None, None, None, state)
                )
    for run in runs:
        run_task = tasks.get(run.bot_task_id)
        run_cohort = cohorts.get(run.cohort_id)
        if run_task is not None and run_cohort is not None and run.is_stale(now):
            issues.append(
                DashboardIssue(
                    IssueKind.STALE, run_task, run_cohort, run.at, run.id, run.status, None, None
                )
            )
    return sorted(
        issues, key=lambda i: (_ISSUE_ORDER.index(i.kind), i.at, *_cohort_order(i.cohort))
    )


def _today_rows(
    runs: list[CohortRun],
    targets: list[_Target],
    tasks: dict[int, BotTask],
    cohorts: dict[uuid.UUID, TaskCohort],
    *,
    now: datetime,
    today: date,
) -> list[TodayRow]:
    """오늘 실행 (G42): (작업, 기수)마다 오늘 실행과 남은 예정 시각."""
    end = day_start(today + timedelta(days=1))
    done: dict[tuple[int, uuid.UUID], list[CohortRun]] = defaultdict(list)
    for run in runs:
        if run.day == today:
            done[run.key].append(run)
    planned: dict[tuple[int, uuid.UUID], list[datetime]] = {}
    for target in targets:
        task = target.task
        if task.id is None or task.send_immediately:
            continue
        times = run_times_between(
            task, target.cohort.schedule, start=now, end=end - timedelta(seconds=1)
        )
        if times:
            planned[(task.id, target.cohort.id)] = times
    rows: list[TodayRow] = []
    for key in {*done, *planned}:
        row_task, row_cohort = tasks.get(key[0]), cohorts.get(key[1])
        if row_task is None or row_cohort is None:
            continue
        rows.append(TodayRow(row_task, row_cohort, done.get(key, []), planned.get(key, [])))

    def first(row: TodayRow) -> datetime:
        times = [r.at for r in row.runs] + row.scheduled
        return min(times)

    return sorted(rows, key=lambda r: (first(r), *_cohort_order(r.cohort), r.task.id or 0))


def _failure_counts(runs: list[CohortRun]) -> list[FailureCount]:
    counts: dict[FailureCategory, int] = defaultdict(int)
    for run in runs:
        if run.status is ExecutionStatus.FAILED:
            counts[failure_category(run.failure_reason) or FailureCategory.UNKNOWN] += 1
    order = list(FailureCategory)
    return [FailureCount(c, counts[c]) for c in sorted(counts, key=order.index)]
