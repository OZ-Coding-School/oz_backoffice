"""디스코드 대시보드 — 과정 운영 탭 API (decisions G19, 계획 DB-10a).

GET /admin/discord/dashboard/summary                                     요약
GET /admin/discord/dashboard/role-automation-stats                 역할부여: 전체 (행 = 과정)
GET /admin/discord/dashboard/role-automation-stats/bootcamps/{id}        과정별 (행 = 기수)
GET /admin/discord/dashboard/role-automation-stats/cohorts/{id}          기수별 (행 = 역할 단계)
GET /admin/discord/dashboard/upcoming                                    다가오는 일정

섹션마다 필요한 권한이 없으면 그 섹션은 null이다(G19). 숫자는 모두 담당 범위 안에서만 센다.
"""

import uuid
from datetime import date, datetime
from typing import Annotated, cast

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field

from app.contexts.access.application.permissions import PermissionChecker
from app.contexts.access.presentation.dependencies import (
    ApprovedUser,
    get_permission_checker,
    get_user_queries,
    require_permission,
)
from app.contexts.discord.application.bot_tasks import TaskCohort
from app.contexts.discord.application.dashboard import (
    DashboardBootcamp,
    DashboardCohorts,
    DashboardService,
    RoleStats,
    RoleStatsView,
)
from app.contexts.discord.domain.dashboard import (
    ROLE_STATS_DAYS,
    UPCOMING_DAYS,
    AutomationKind,
    CohortEventKind,
    PeriodState,
    RoleDay,
    RoleNumbers,
)
from app.contexts.discord.domain.enums import BotTaskType, CohortStage, ExecutionStatus
from app.contexts.discord.domain.schedule import RolePhase
from app.contexts.discord.domain.tasks import BotTask
from app.contexts.discord.infrastructure.executions import TortoiseExecutionRepository
from app.contexts.discord.infrastructure.tasks import (
    TortoiseBotTaskRepository,
    TortoiseTaskTargetRepository,
)
from app.contexts.discord.presentation.execution_router import (
    DiscordExecutionResponse,
    DiscordExecutionStatusCounts,
    _responses,
)
from app.contexts.identity.application.auth_service import UserQueries
from app.contexts.identity.domain.entities import User
from app.core.clock import Clock
from app.core.dependencies import get_clock

router = APIRouter(prefix="/admin/discord/dashboard", tags=["admin-discord"])

TaskReader = Annotated[User, Depends(require_permission("discord.task.read", any_scope=True))]
ClockDep = Annotated[Clock, Depends(get_clock)]
UsersDep = Annotated[UserQueries, Depends(get_user_queries)]


def get_dashboard_service(
    request: Request, checker: Annotated[PermissionChecker, Depends(get_permission_checker)]
) -> DashboardService:
    return DashboardService(
        tasks=TortoiseBotTaskRepository(),
        targets=TortoiseTaskTargetRepository(),
        executions=TortoiseExecutionRepository(),
        cohorts=cast("DashboardCohorts", request.app.state.discord_task_cohorts),
        permissions=checker,
    )


ServiceDep = Annotated[DashboardService, Depends(get_dashboard_service)]


# ------------------------------------------------------------------ 공통
class DashboardBootcampRef(BaseModel):
    id: uuid.UUID
    name: str
    code: str


class DashboardCohortRef(BaseModel):
    id: uuid.UUID
    bootcamp_id: uuid.UUID
    bootcamp_name: str
    bootcamp_code: str
    cohort_number: int


class DashboardTaskRef(BaseModel):
    id: int
    name: str
    task_type: BotTaskType
    cron_expression: str | None


def _cohort(cohort: TaskCohort) -> DashboardCohortRef:
    return DashboardCohortRef(
        id=cohort.id,
        bootcamp_id=cohort.bootcamp_id,
        bootcamp_name=cohort.bootcamp_name,
        bootcamp_code=cohort.bootcamp_code,
        cohort_number=cohort.cohort_number,
    )


def _bootcamp(bootcamp: DashboardBootcamp) -> DashboardBootcampRef:
    return DashboardBootcampRef(id=bootcamp.id, name=bootcamp.name, code=bootcamp.code)


def _task(task: BotTask) -> DashboardTaskRef:
    return DashboardTaskRef(
        id=task.id or 0,
        name=task.name,
        task_type=task.task_type,
        cron_expression=task.cron_expression,
    )


# ------------------------------------------------------------------ 요약
class CohortStageCounts(BaseModel):
    """종료되지 않은 기수 수 (G5)."""

    total: int
    preparing: int
    recruiting: int = Field(description="모집/베이스캠프")
    in_progress: int


class UnlinkedCohortResponse(DashboardCohortRef):
    stage: CohortStage
    start_date: date


class FailedExecutionsResponse(BaseModel):
    count: int = Field(description="최근 24시간 실패한 실행 수")
    recent: list[DiscordExecutionResponse] = Field(description="최근 실패 5건 (최신순)")


class UnmatchedCohortResponse(BaseModel):
    """역할부여 기간인 기수의 최근 완료 실행에서 명단에 없는 멤버 수 (닉네임은 실행 상세)."""

    cohort: DashboardCohortRef
    phase: RolePhase
    unmatched_count: int
    execution_id: uuid.UUID
    executed_at: datetime


class NextMessageResponse(BaseModel):
    task: DashboardTaskRef
    cohort: DashboardCohortRef
    send_at: datetime


class MessageSummaryResponse(BaseModel):
    next: NextMessageResponse | None = Field(description="가장 먼저 보낼 예약 메시지 (없으면 null)")


class DashboardSummaryResponse(BaseModel):
    generated_at: datetime
    cohorts: CohortStageCounts | None = Field(description="discord.guild.read")
    unlinked_cohorts: list[UnlinkedCohortResponse] | None = Field(
        description="discord.guild.read — 종료되지 않았는데 서버가 연결되지 않은 기수 (개강일순)"
    )
    today_executions: DiscordExecutionStatusCounts | None = Field(
        description="discord.task.read — 오늘 만든 실행"
    )
    failed_executions: FailedExecutionsResponse | None = Field(description="discord.task.read")
    unmatched: list[UnmatchedCohortResponse] | None = Field(
        description="discord.task.read — 명단에 없는 멤버가 있는 기수만 (많은 순)"
    )
    messages: MessageSummaryResponse | None = Field(description="discord.task.read")


@router.get("/summary", response_model=DashboardSummaryResponse)
async def get_summary(
    user: ApprovedUser,
    service: ServiceDep,
    clock: ClockDep,
    request: Request,
    users: UsersDep,
) -> DashboardSummaryResponse:
    summary = await service.summary(user.id, now=clock.now())
    counts = summary.today_executions
    failed = summary.failed_executions
    return DashboardSummaryResponse(
        generated_at=summary.generated_at,
        cohorts=CohortStageCounts(
            total=summary.cohorts.total,
            preparing=summary.cohorts.preparing,
            recruiting=summary.cohorts.recruiting,
            in_progress=summary.cohorts.in_progress,
        )
        if summary.cohorts
        else None,
        unlinked_cohorts=[
            UnlinkedCohortResponse(
                **_cohort(u.cohort).model_dump(),
                stage=u.stage,
                start_date=u.cohort.schedule.start_date,
            )
            for u in summary.unlinked_cohorts
        ]
        if summary.unlinked_cohorts is not None
        else None,
        today_executions=DiscordExecutionStatusCounts(
            total=sum(counts.values()),
            pending=counts.get(ExecutionStatus.PENDING, 0),
            in_progress=counts.get(ExecutionStatus.IN_PROGRESS, 0),
            completed=counts.get(ExecutionStatus.COMPLETED, 0),
            failed=counts.get(ExecutionStatus.FAILED, 0),
            canceled=counts.get(ExecutionStatus.CANCELED, 0),
        )
        if counts is not None
        else None,
        failed_executions=FailedExecutionsResponse(
            count=failed.count,
            recent=await _responses(failed.recent, request, users, include_members=False),
        )
        if failed is not None
        else None,
        unmatched=[
            UnmatchedCohortResponse(
                cohort=_cohort(u.cohort),
                phase=u.phase,
                unmatched_count=u.unmatched_count,
                execution_id=u.execution_id,
                executed_at=u.executed_at,
            )
            for u in summary.unmatched
        ]
        if summary.unmatched is not None
        else None,
        messages=MessageSummaryResponse(
            next=NextMessageResponse(
                task=_task(summary.messages.next.task),
                cohort=_cohort(summary.messages.next.cohort),
                send_at=summary.messages.next.send_at,
            )
            if summary.messages.next
            else None
        )
        if summary.messages is not None
        else None,
    )


# ------------------------------------------------------------------ 역할부여 현황
class RoleStatsNumbers(BaseModel):
    """역할부여 집계 (dry run 제외, 완료·실패한 기수 대상 실행만, 원본 실행 결과 형식).

    - executions·granted·failed_executions: 기간 합계
    - target_count·matched_count·unmatched_count: 기수별 마지막 완료 실행 값의 합
      (완료 실행이 없으면 null)
    """

    executions: int
    granted: int
    failed_executions: int
    target_count: int | None
    matched_count: int | None
    unmatched_count: int | None
    last_executed_at: datetime | None
    last_status: ExecutionStatus | None = Field(description="마지막 실행 상태 (COMPLETED·FAILED)")


def _numbers(numbers: RoleNumbers) -> dict[str, object]:
    return {
        "executions": numbers.executions,
        "granted": numbers.granted,
        "failed_executions": numbers.failed_executions,
        "target_count": numbers.target_count,
        "matched_count": numbers.matched_count,
        "unmatched_count": numbers.unmatched_count,
        "last_executed_at": numbers.last_executed_at,
        "last_status": numbers.last_status,
    }


class RoleStatsTotals(RoleStatsNumbers):
    cohort_count: int = Field(description="집계에 포함된 기수 수")
    active_cohort_count: int = Field(description="그중 지금 역할부여 기간인 기수 수")


class RoleStatsDay(BaseModel):
    date: date
    executions: int
    granted: int
    failed_executions: int
    unmatched_count: int | None = Field(
        description="그날 기수별 마지막 완료 실행의 명단에 없는 멤버 합 (없으면 null)"
    )


class RoleStatsBootcampRow(RoleStatsNumbers):
    bootcamp: DashboardBootcampRef
    cohorts: list[DashboardCohortRef] = Field(description="실행이 있는 기수 (최근 기수 먼저)")


class RoleStatsCohortRow(RoleStatsNumbers):
    cohort: DashboardCohortRef
    phase: RolePhase | None = Field(description="오늘 역할부여 단계 (기간이 아니면 null)")
    period_end: date = Field(description="역할부여 기간 마지막 날 (개강 후 14일째)")


class RoleStatsPhaseRow(RoleStatsNumbers):
    phase: RolePhase
    start_date: date
    end_date: date
    state: PeriodState


class ActiveRoleCohortResponse(BaseModel):
    """지금 역할부여 기간인 기수 (기수별 보기의 기본 선택)."""

    cohort: DashboardCohortRef
    phase: RolePhase


class RoleAutomationStatsResponse(BaseModel):
    view: RoleStatsView
    period_start: date
    period_end: date = Field(
        description="전체·과정별 = 오늘, 기수별 = 역할부여 기간 마지막 날 (미래일 수 있음)"
    )
    bootcamp: DashboardBootcampRef | None = Field(description="과정별 보기의 과정")
    cohort: DashboardCohortRef | None = Field(description="기수별 보기의 기수")
    totals: RoleStatsTotals
    daily: list[RoleStatsDay] = Field(
        description="period_start부터 오늘(또는 period_end 중 이른 날)까지 하루씩"
    )
    bootcamp_rows: list[RoleStatsBootcampRow] = Field(description="전체 보기: 과정별 행")
    cohort_rows: list[RoleStatsCohortRow] = Field(description="과정별 보기: 기수별 행")
    phase_rows: list[RoleStatsPhaseRow] = Field(description="기수별 보기: 역할 단계별 행")
    active_cohorts: list[ActiveRoleCohortResponse]


def _day(day: RoleDay) -> RoleStatsDay:
    return RoleStatsDay(
        date=day.date,
        executions=day.executions,
        granted=day.granted,
        failed_executions=day.failed_executions,
        unmatched_count=day.unmatched_count,
    )


def _stats(stats: RoleStats) -> RoleAutomationStatsResponse:
    return RoleAutomationStatsResponse(
        view=stats.view,
        period_start=stats.period_start,
        period_end=stats.period_end,
        bootcamp=_bootcamp(stats.bootcamp) if stats.bootcamp else None,
        cohort=_cohort(stats.cohort) if stats.cohort else None,
        totals=RoleStatsTotals.model_validate(
            {
                **_numbers(stats.totals.numbers),
                "cohort_count": stats.totals.cohort_count,
                "active_cohort_count": stats.totals.active_cohort_count,
            }
        ),
        daily=[_day(d) for d in stats.daily],
        bootcamp_rows=[
            RoleStatsBootcampRow.model_validate(
                {
                    **_numbers(row.numbers),
                    "bootcamp": _bootcamp(row.bootcamp),
                    "cohorts": [_cohort(c) for c in row.cohorts],
                }
            )
            for row in stats.bootcamp_rows
        ],
        cohort_rows=[
            RoleStatsCohortRow.model_validate(
                {
                    **_numbers(row.numbers),
                    "cohort": _cohort(row.cohort),
                    "phase": row.phase,
                    "period_end": row.period_end,
                }
            )
            for row in stats.cohort_rows
        ],
        phase_rows=[
            RoleStatsPhaseRow.model_validate(
                {
                    **_numbers(row.numbers),
                    "phase": row.phase,
                    "start_date": row.start_date,
                    "end_date": row.end_date,
                    "state": row.state,
                }
            )
            for row in stats.phase_rows
        ],
        active_cohorts=[
            ActiveRoleCohortResponse(cohort=_cohort(a.cohort), phase=a.phase)
            for a in stats.active_cohorts
        ],
    )


StatsDays = Annotated[
    int, Query(ge=1, le=90, description="전체·과정별 집계 기간 (오늘 포함 최근 N일)")
]


@router.get("/role-automation-stats", response_model=RoleAutomationStatsResponse)
async def get_role_stats(
    user: TaskReader, service: ServiceDep, clock: ClockDep, days: StatsDays = ROLE_STATS_DAYS
) -> RoleAutomationStatsResponse:
    return _stats(await service.role_stats_all(user.id, days=days, now=clock.now()))


@router.get(
    "/role-automation-stats/bootcamps/{bootcamp_id}", response_model=RoleAutomationStatsResponse
)
async def get_bootcamp_role_stats(
    bootcamp_id: uuid.UUID,
    user: TaskReader,
    service: ServiceDep,
    clock: ClockDep,
    days: StatsDays = ROLE_STATS_DAYS,
) -> RoleAutomationStatsResponse:
    stats = await service.role_stats_bootcamp(user.id, bootcamp_id, days=days, now=clock.now())
    return _stats(stats)


@router.get(
    "/role-automation-stats/cohorts/{cohort_id}", response_model=RoleAutomationStatsResponse
)
async def get_cohort_role_stats(
    cohort_id: uuid.UUID, user: TaskReader, service: ServiceDep, clock: ClockDep
) -> RoleAutomationStatsResponse:
    return _stats(await service.role_stats_cohort(user.id, cohort_id, now=clock.now()))


# ------------------------------------------------------------------ 일정
class UpcomingAutomationResponse(BaseModel):
    kind: AutomationKind
    date: date
    at: datetime | None = Field(description="메시지: 발송 시각, 오늘 역할부여: 오늘 다음 실행")
    task: DashboardTaskRef
    cohort: DashboardCohortRef
    phase: RolePhase | None = Field(description="역할부여: 그날의 역할 단계")


class UpcomingCohortEventResponse(BaseModel):
    kind: CohortEventKind
    date: date
    cohort: DashboardCohortRef


class DashboardUpcomingResponse(BaseModel):
    today: date
    until: date = Field(description="마지막 날 (오늘 + days)")
    automations: list[UpcomingAutomationResponse] | None = Field(
        description="discord.task.read — 켜진 작업·대상 기수만, 날짜·시각순"
    )
    cohort_events: list[UpcomingCohortEventResponse] | None = Field(
        description="discord.guild.read — 날짜순"
    )


@router.get("/upcoming", response_model=DashboardUpcomingResponse)
async def get_upcoming(
    user: ApprovedUser,
    service: ServiceDep,
    clock: ClockDep,
    days: Annotated[
        int, Query(ge=1, le=14, description="오늘 다음 날부터 며칠 앞까지 볼지")
    ] = UPCOMING_DAYS,
) -> DashboardUpcomingResponse:
    upcoming = await service.upcoming(user.id, days=days, now=clock.now())
    return DashboardUpcomingResponse(
        today=upcoming.today,
        until=upcoming.until,
        automations=[
            UpcomingAutomationResponse(
                kind=a.kind,
                date=a.date,
                at=a.at,
                task=_task(a.task),
                cohort=_cohort(a.cohort),
                phase=a.phase,
            )
            for a in upcoming.automations
        ]
        if upcoming.automations is not None
        else None,
        cohort_events=[
            UpcomingCohortEventResponse(kind=e.kind, date=e.date, cohort=_cohort(e.cohort))
            for e in upcoming.cohort_events
        ]
        if upcoming.cohort_events is not None
        else None,
    )
