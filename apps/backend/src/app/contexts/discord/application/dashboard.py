"""디스코드 대시보드 — 과정 운영 탭 (decisions G19, 계획 DB-10a, 원본 DashboardService).

새 권한 없이 기존 권한으로 섹션별로 센다(G19). 호출은 `discord.*` 조회 권한 중 하나가 있으면 되고,
섹션마다 필요한 권한이 없으면 그 섹션은 None(화면에서 숨김)이다.
- 기수 단계 수·서버 미연결 기수·기수 일정: `discord.guild.read` 담당 범위
- 오늘 실행·최근 실패·명단에 없는 멤버·다음 예약 메시지·역할부여 현황·자동화 일정:
  `discord.task.read` 담당 범위
"""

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
    RECENT_FAILED_HOURS,
    RECENT_FAILED_LIMIT,
    UNMATCHED_LOOKBACK_HOURS,
    AutomationKind,
    CohortEvent,
    CohortEventKind,
    MessageDay,
    MessageNumbers,
    MessageRun,
    MessageTaskNumbers,
    PhaseRow,
    RoleDay,
    RoleNumbers,
    RoleRun,
    StageCounts,
    cohort_events,
    cohort_view_from,
    cohort_view_start,
    day_start,
    days_between,
    latest_completed,
    message_by_task,
    message_daily,
    message_numbers,
    phase_rows,
    role_daily,
    role_events,
    role_numbers,
    role_period_end,
    stage_counts,
)
from app.contexts.discord.domain.enums import (
    BotTaskType,
    CohortStage,
    ExecutionStatus,
)
from app.contexts.discord.domain.executions import ExecutionFilter, ExecutionRepository
from app.contexts.discord.domain.schedule import RolePhase, cohort_stage, role_phase
from app.contexts.discord.domain.tasks import (
    BotTask,
    BotTaskRepository,
    TaskTargetRepository,
    next_send_at,
    send_times_between,
)
from app.shared.errors import NotFoundError, PermissionDeniedError
from app.shared.time import business_date

GUILD_READ = "discord.guild.read"
TASK_READ = "discord.task.read"
OTHER_READS = ("discord.message_template.read", "discord.guild_template.read")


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


# ------------------------------------------------------------------ 과정 대시보드 (G41)
@dataclass(frozen=True, slots=True)
class NextAutomation:
    task: BotTask
    at: datetime


@dataclass(frozen=True, slots=True)
class BootcampSummary:
    cohorts: StageCounts | None  # discord.guild.read
    unlinked_count: int | None  # discord.guild.read — 종료 안 된 기수 중 서버 미연결
    today_executions: dict[ExecutionStatus, int] | None  # discord.task.read
    unmatched_count: int | None  # discord.task.read — 역할부여 기간 기수의 명단에 없는 멤버 합


@dataclass(frozen=True, slots=True)
class BootcampCohortRow:
    cohort: TaskCohort
    stage: CohortStage
    discord_guild_id: str | None  # discord.guild.read 범위 밖이면 None
    role: RoleNumbers | None  # discord.task.read 범위 밖이면 None (이하 같음)
    next_automation: NextAutomation | None
    failed_executions: int | None  # 기간 안 실패한 실행 (역할부여 + 예약 메시지)


@dataclass(frozen=True, slots=True)
class MessageTaskStats:
    task: BotTask
    numbers: MessageTaskNumbers


@dataclass(frozen=True, slots=True)
class MessageStats:
    totals: MessageNumbers
    daily: list[MessageDay]
    tasks: list[MessageTaskStats]


@dataclass(frozen=True, slots=True)
class BootcampDashboard:
    generated_at: datetime
    bootcamp: DashboardBootcamp
    period_start: date
    period_end: date
    summary: BootcampSummary
    cohorts: list[BootcampCohortRow]
    messages: MessageStats | None  # discord.task.read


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
    ) -> None:
        self._tasks = tasks
        self._targets = targets
        self._executions = executions
        self._cohorts = cohorts
        self._permissions = permissions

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

    # ------------------------------------------------------------------ 과정 대시보드 (G41)
    async def bootcamp_dashboard(
        self, user_id: uuid.UUID, bootcamp_id: uuid.UUID, *, days: int, now: datetime
    ) -> BootcampDashboard:
        guild_scope, task_scope = await self._scopes(user_id)
        bootcamp = await self._cohorts.get_bootcamp(bootcamp_id)
        if bootcamp is None:
            raise NotFoundError("과정을 찾을 수 없습니다.", code="bootcamp_not_found")
        cohorts = await self._cohorts.list_by_bootcamp(bootcamp_id)
        guild_cohorts = [c for c in cohorts if _visible(guild_scope, c)]
        task_cohorts = [c for c in cohorts if _visible(task_scope, c)]
        covered = bootcamp_id in guild_scope.bootcamp_ids or bootcamp_id in task_scope.bootcamp_ids
        visible = guild_scope.is_global or task_scope.is_global or covered
        if not (visible or guild_cohorts or task_cohorts):  # 이 과정에 볼 수 있는 기수가 없다
            raise _denied()
        today = business_date(now)
        start = today - timedelta(days=days - 1)

        stage_numbers: StageCounts | None = None
        unlinked: int | None = None
        if not guild_scope.is_empty:
            unfinished = [
                c
                for c in guild_cohorts
                if cohort_stage(c.schedule, today) is not CohortStage.FINISHED
            ]
            stage_numbers = stage_counts((c.schedule for c in unfinished), today)
            unlinked = sum(1 for c in unfinished if c.discord_guild_id is None)

        today_counts: dict[ExecutionStatus, int] | None = None
        unmatched: int | None = None
        messages: MessageStats | None = None
        role_by: dict[uuid.UUID, list[RoleRun]] = defaultdict(list)
        message_by: dict[uuid.UUID, list[MessageRun]] = defaultdict(list)
        next_by: dict[uuid.UUID, NextAutomation] = {}
        if not task_scope.is_empty:
            scoped = _scoped(ExecutionFilter(bootcamp_id=bootcamp_id), task_scope)
            today_counts = await self._executions.count_by_status(
                replace(scoped, created_from=day_start(today))
            )
            unmatched = sum(
                u.unmatched_count for u in await self._unmatched(scoped, now=now, today=today)
            )
            period = replace(scoped, created_from=day_start(start))
            for role_run in await self._executions.role_runs(period):
                role_by[role_run.cohort_id].append(role_run)
            message_runs = await self._executions.message_runs(period)
            for message_run in message_runs:
                message_by[message_run.cohort_id].append(message_run)
            next_by = await self._next_automations(task_scope, bootcamp_id, now=now)
            messages = await self._message_stats(message_runs, start=start, today=today)

        task_ids = {c.id for c in task_cohorts}
        rows: list[BootcampCohortRow] = []
        for cohort in sorted(
            {c.id: c for c in [*guild_cohorts, *task_cohorts]}.values(),
            key=lambda c: (-c.cohort_number, str(c.id)),
        ):
            readable = cohort.id in task_ids
            role_runs = role_by.get(cohort.id, [])
            failed = sum(1 for r in role_runs if r.status is ExecutionStatus.FAILED) + sum(
                1 for m in message_by.get(cohort.id, []) if m.status is ExecutionStatus.FAILED
            )
            rows.append(
                BootcampCohortRow(
                    cohort=cohort,
                    stage=cohort_stage(cohort.schedule, today),
                    discord_guild_id=cohort.discord_guild_id
                    if _visible(guild_scope, cohort)
                    else None,
                    role=role_numbers(role_runs) if readable else None,
                    next_automation=next_by.get(cohort.id) if readable else None,
                    failed_executions=failed if readable else None,
                )
            )
        return BootcampDashboard(
            generated_at=now,
            bootcamp=bootcamp,
            period_start=start,
            period_end=today,
            summary=BootcampSummary(stage_numbers, unlinked, today_counts, unmatched),
            cohorts=rows,
            messages=messages,
        )

    async def _next_automations(
        self, scope: PermissionScope, bootcamp_id: uuid.UUID, *, now: datetime
    ) -> dict[uuid.UUID, NextAutomation]:
        """기수마다 가장 먼저 실행할 켜진 작업 (즉시 발송 메시지는 뺀다)."""
        types = (BotTaskType.RESERVATION_MESSAGE, BotTaskType.ROLE_AUTOMATION)
        best: dict[uuid.UUID, NextAutomation] = {}
        for target in await self._targets_of(scope, types):
            if target.cohort.bootcamp_id != bootcamp_id or target.task.send_immediately:
                continue
            at = next_send_at(target.task, target.cohort.schedule, now=now)
            current = best.get(target.cohort.id)
            if at is not None and (current is None or at < current.at):
                best[target.cohort.id] = NextAutomation(target.task, at)
        return best

    async def _message_stats(
        self, runs: list[MessageRun], *, start: date, today: date
    ) -> MessageStats:
        by_task = message_by_task(runs)
        tasks = {t.id: t for t in await self._tasks.list_by_ids([n.bot_task_id for n in by_task])}
        return MessageStats(
            totals=message_numbers(runs),
            daily=message_daily(runs, days_between(start, today)),
            tasks=[
                MessageTaskStats(tasks[n.bot_task_id], n) for n in by_task if n.bot_task_id in tasks
            ],
        )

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
