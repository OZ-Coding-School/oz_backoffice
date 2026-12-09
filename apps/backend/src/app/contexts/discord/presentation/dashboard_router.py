"""디스코드 대시보드 — 과정 운영 탭 API (decisions G19, 계획 DB-10a).

GET /admin/discord/dashboard/summary                                     요약
GET /admin/discord/dashboard/role-automation-stats                 역할부여: 전체 (행 = 과정)
GET /admin/discord/dashboard/role-automation-stats/bootcamps/{id}        과정별 (행 = 기수)
GET /admin/discord/dashboard/role-automation-stats/cohorts/{id}          기수별 (행 = 역할 단계)
GET /admin/discord/dashboard/alumni/summary                              수료생·취업지원 요약
GET /admin/discord/dashboard/alumni/status                               수료생 현황 (역할별 인원)
GET /admin/discord/dashboard/alumni/role-change-stats                    역할 변경 추이
GET /admin/discord/dashboard/service/status                              서비스 상태 (최고 관리자)
GET /admin/discord/dashboard/service/execution-stats            실행 처리 현황 (최고 관리자)
GET /admin/discord/dashboard/service/errors                              최근 오류 (최고 관리자)
GET /admin/discord/dashboard/upcoming                                    다가오는 일정
GET /admin/discord/dashboard/bootcamps/{id}                              과정 대시보드 (G41)

섹션마다 필요한 권한이 없으면 그 섹션은 null이다(G19). 숫자는 모두 담당 범위 안에서만 센다.
"""

import uuid
from datetime import date, datetime, timedelta
from typing import Annotated, cast

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field

from app.contexts.access.application.permissions import PermissionChecker
from app.contexts.access.presentation.dependencies import (
    ApprovedUser,
    SuperAdmin,
    get_permission_checker,
    get_user_queries,
    require_permission,
)
from app.contexts.discord.application.alumni_dashboard import (
    AlumniDashboardService,
    AlumniSection,
    BootcampNames,
    GuildSnapshot,
)
from app.contexts.discord.application.bot_tasks import TaskCohort
from app.contexts.discord.application.dashboard import (
    BootcampDashboard,
    DashboardBootcamp,
    DashboardCohorts,
    DashboardService,
    RoleStats,
    RoleStatsView,
)
from app.contexts.discord.application.guilds import GuildService
from app.contexts.discord.application.service_dashboard import ServiceDashboardService
from app.contexts.discord.domain.alumni_dashboard import InactiveReason
from app.contexts.discord.domain.dashboard import (
    BOOTCAMP_DASHBOARD_DAYS,
    ROLE_STATS_DAYS,
    UPCOMING_DAYS,
    AutomationKind,
    CohortEventKind,
    PeriodState,
    RoleDay,
    RoleNumbers,
)
from app.contexts.discord.domain.enums import (
    BotTaskType,
    CohortStage,
    ExecutionFailureReason,
    ExecutionStatus,
)
from app.contexts.discord.domain.executions import FailureCategory
from app.contexts.discord.domain.schedule import RolePhase
from app.contexts.discord.domain.service_dashboard import (
    ERROR_DAYS,
    ERROR_LIMIT,
    EXECUTION_STATS_DAYS,
    DatabaseStatus,
    ExecutionNumbers,
    ExecutionTarget,
    QueueStatus,
    TaskQueueProbe,
)
from app.contexts.discord.domain.tasks import BotTask
from app.contexts.discord.infrastructure.executions import (
    TortoiseExecutionRepository,
    TortoiseExecutionStatsRepository,
)
from app.contexts.discord.infrastructure.repositories import TortoiseConnectedGuildRepository
from app.contexts.discord.infrastructure.service_probes import (
    RedisTaskQueueProbe,
    TortoiseDatabaseProbe,
)
from app.contexts.discord.infrastructure.tasks import (
    TortoiseBotTaskRepository,
    TortoiseTaskTargetRepository,
)
from app.contexts.discord.presentation.execution_router import (
    DiscordExecutionResponse,
    DiscordExecutionStatusCounts,
    _responses,
)
from app.contexts.discord.presentation.guild_router import get_guild_service
from app.contexts.identity.application.auth_service import UserQueries
from app.contexts.identity.domain.entities import User
from app.core.clock import Clock
from app.core.config import Settings
from app.core.dependencies import get_app_settings, get_clock
from app.shared.time import business_date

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
    bootcamp_id: Annotated[uuid.UUID | None, Query(description="이 과정의 일정만 (G41)")] = None,
    cohort_id: Annotated[uuid.UUID | None, Query(description="이 기수의 일정만 (G41)")] = None,
) -> DashboardUpcomingResponse:
    upcoming = await service.upcoming(
        user.id, days=days, now=clock.now(), bootcamp_id=bootcamp_id, cohort_id=cohort_id
    )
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


# ------------------------------------------------------------------ 과정 대시보드 (G41)
class BootcampSummaryResponse(BaseModel):
    cohorts: CohortStageCounts | None = Field(description="discord.guild.read — 종료 안 된 기수")
    unlinked_count: int | None = Field(
        description="discord.guild.read — 종료 안 된 기수 중 서버 미연결 수"
    )
    today_executions: DiscordExecutionStatusCounts | None = Field(
        description="discord.task.read — 이 과정 기수 대상 오늘 만든 실행"
    )
    unmatched_count: int | None = Field(
        description="discord.task.read — 역할부여 기간 기수의 명단에 없는 멤버 합"
    )


class NextAutomationResponse(BaseModel):
    task: DashboardTaskRef
    at: datetime


class BootcampCohortRowResponse(BaseModel):
    cohort: DashboardCohortRef
    stage: CohortStage
    start_date: date
    end_date: date
    discord_guild_id: str | None = Field(
        description="discord.guild.read 범위 밖이거나 미연결이면 null"
    )
    role: RoleStatsNumbers | None = Field(
        description="discord.task.read — 기간 안 역할부여 집계 (범위 밖이면 null)"
    )
    next_automation: NextAutomationResponse | None = Field(
        description="discord.task.read — 가장 먼저 실행할 켜진 작업 (없으면 null)"
    )
    failed_executions: int | None = Field(
        description="discord.task.read — 기간 안 실패한 실행 (역할부여 + 예약 메시지)"
    )


class MessageNumbersResponse(BaseModel):
    executions: int
    completed: int
    failed: int


class MessageDayResponse(BaseModel):
    date: date
    completed: int
    failed: int


class MessageTaskStatsResponse(MessageNumbersResponse):
    task: DashboardTaskRef
    last_executed_at: datetime
    last_status: ExecutionStatus
    last_failure_reason: ExecutionFailureReason | None = Field(
        description="기간 안 마지막 실패 실행의 사유 (실패가 없으면 null)"
    )


class MessageStatsResponse(BaseModel):
    totals: MessageNumbersResponse
    daily: list[MessageDayResponse]
    tasks: list[MessageTaskStatsResponse] = Field(description="마지막 실행이 최근인 작업 먼저")


class BootcampDashboardResponse(BaseModel):
    generated_at: datetime
    bootcamp: DashboardBootcampRef
    period_start: date
    period_end: date
    summary: BootcampSummaryResponse
    cohorts: list[BootcampCohortRowResponse] = Field(
        description="이 과정의 기수 (보관 제외, 최근 기수 먼저). 종료 기수 포함 — 화면에서 거른다"
    )
    messages: MessageStatsResponse | None = Field(
        description="discord.task.read — 기간 안 끝난 예약 메시지 실행"
    )


def _status_numbers(counts: dict[ExecutionStatus, int]) -> DiscordExecutionStatusCounts:
    return DiscordExecutionStatusCounts(
        total=sum(counts.values()),
        pending=counts.get(ExecutionStatus.PENDING, 0),
        in_progress=counts.get(ExecutionStatus.IN_PROGRESS, 0),
        completed=counts.get(ExecutionStatus.COMPLETED, 0),
        failed=counts.get(ExecutionStatus.FAILED, 0),
        canceled=counts.get(ExecutionStatus.CANCELED, 0),
    )


def _bootcamp_dashboard(board: BootcampDashboard) -> BootcampDashboardResponse:
    summary = board.summary
    messages = board.messages
    return BootcampDashboardResponse(
        generated_at=board.generated_at,
        bootcamp=_bootcamp(board.bootcamp),
        period_start=board.period_start,
        period_end=board.period_end,
        summary=BootcampSummaryResponse(
            cohorts=CohortStageCounts(
                total=summary.cohorts.total,
                preparing=summary.cohorts.preparing,
                recruiting=summary.cohorts.recruiting,
                in_progress=summary.cohorts.in_progress,
            )
            if summary.cohorts
            else None,
            unlinked_count=summary.unlinked_count,
            today_executions=_status_numbers(summary.today_executions)
            if summary.today_executions is not None
            else None,
            unmatched_count=summary.unmatched_count,
        ),
        cohorts=[
            BootcampCohortRowResponse(
                cohort=_cohort(row.cohort),
                stage=row.stage,
                start_date=row.cohort.schedule.start_date,
                end_date=row.cohort.schedule.end_date,
                discord_guild_id=row.discord_guild_id,
                role=RoleStatsNumbers.model_validate(_numbers(row.role)) if row.role else None,
                next_automation=NextAutomationResponse(
                    task=_task(row.next_automation.task), at=row.next_automation.at
                )
                if row.next_automation
                else None,
                failed_executions=row.failed_executions,
            )
            for row in board.cohorts
        ],
        messages=MessageStatsResponse(
            totals=MessageNumbersResponse(
                executions=messages.totals.executions,
                completed=messages.totals.completed,
                failed=messages.totals.failed,
            ),
            daily=[
                MessageDayResponse(date=d.date, completed=d.completed, failed=d.failed)
                for d in messages.daily
            ],
            tasks=[
                MessageTaskStatsResponse(
                    task=_task(t.task),
                    executions=t.numbers.numbers.executions,
                    completed=t.numbers.numbers.completed,
                    failed=t.numbers.numbers.failed,
                    last_executed_at=t.numbers.last_executed_at,
                    last_status=t.numbers.last_status,
                    last_failure_reason=t.numbers.last_failure_reason,
                )
                for t in messages.tasks
            ],
        )
        if messages is not None
        else None,
    )


@router.get("/bootcamps/{bootcamp_id}", response_model=BootcampDashboardResponse)
async def get_bootcamp_dashboard(
    bootcamp_id: uuid.UUID,
    user: ApprovedUser,
    service: ServiceDep,
    clock: ClockDep,
    days: Annotated[
        int, Query(ge=1, le=90, description="기간 (오늘 포함 최근 N일, 화면은 7·14·30)")
    ] = BOOTCAMP_DASHBOARD_DAYS,
) -> BootcampDashboardResponse:
    """과정 대시보드 — 요약·기수별 현황·예약 메시지 성공·실패 (섹션별 권한, 없으면 null)."""
    board = await service.bootcamp_dashboard(user.id, bootcamp_id, days=days, now=clock.now())
    return _bootcamp_dashboard(board)


# ------------------------------------------------------------------ 수료생·취업지원 (DB-10b)
def get_alumni_dashboard_service(
    request: Request,
    checker: Annotated[PermissionChecker, Depends(get_permission_checker)],
    guilds: Annotated[GuildService, Depends(get_guild_service)],
) -> AlumniDashboardService:
    return AlumniDashboardService(
        guilds=TortoiseConnectedGuildRepository(),
        tasks=TortoiseBotTaskRepository(),
        executions=TortoiseExecutionRepository(),
        bot_guilds=guilds,
        bootcamps=cast("BootcampNames", request.app.state.discord_task_cohorts),
        permissions=checker,
    )


AlumniServiceDep = Annotated[AlumniDashboardService, Depends(get_alumni_dashboard_service)]


class GuildInfoResponse(BaseModel):
    """연결된 서버의 Discord 정보 (서버 목록과 같은 캐시).

    Discord 조회가 실패하면 이름·인원·봇 참여가 null."""

    guild_id: str
    name: str | None
    member_count: int | None
    presence_count: int | None
    bot_in_guild: bool | None = Field(description="봇이 서버에 있는지 (Discord 조회 실패면 null)")


class AlumniGuildTaskResponse(BaseModel):
    """그 서버를 대상으로 하는 작업 (켜진 것 먼저, 그다음 먼저 만든 것)."""

    id: int
    name: str
    is_active: bool = Field(description="작업 사용")
    target_active: bool = Field(description="대상 서버 사용")
    next_run_at: datetime | None = Field(description="다음 실행 (작업·대상이 켜져 있을 때만)")


class AlumniGuildResponse(GuildInfoResponse):
    task: AlumniGuildTaskResponse | None


class AlumniNextRunResponse(BaseModel):
    task: DashboardTaskRef
    guild_id: str
    scheduled_at: datetime


class AlumniFailedExecutionsResponse(BaseModel):
    count: int = Field(description="최근 24시간 실패한 실행 수 (만료·타임아웃 포함)")
    recent: list[DiscordExecutionResponse] = Field(description="최근 실패 5건 (최신순)")


class AlumniMemberIssueResponse(BaseModel):
    """서버별 마지막 완료 실행(dry run 제외, 48시간 안)에서 확인이 필요한 멤버 수.

    셋 다 0인 서버는 넣지 않는다."""

    guild_id: str
    execution_id: uuid.UUID
    executed_at: datetime
    unmatched_count: int = Field(description="취업운영시트에 없음")
    invalid_nickname_count: int = Field(description="닉네임 규칙 미준수")
    grant_failed_count: int = Field(description="역할 변경 실패")


class AlumniInactiveResponse(BaseModel):
    guild_id: str
    reason: InactiveReason = Field(
        description="서버마다 하나 (봇 없음 → 작업 없음 → 작업 꺼짐 → 대상 꺼짐 순)"
    )


class AlumniSectionResponse(BaseModel):
    guilds: list[AlumniGuildResponse] = Field(description="연결된 수료생 서버 (연결한 순)")
    today_executions: DiscordExecutionStatusCounts = Field(description="오늘 만든 수료생 서버 실행")
    next_run: AlumniNextRunResponse | None
    failed_executions: AlumniFailedExecutionsResponse
    member_issues: list[AlumniMemberIssueResponse]
    inactive: list[AlumniInactiveResponse]


class AlumniSummaryResponse(BaseModel):
    generated_at: datetime
    alumni: AlumniSectionResponse | None = Field(description="discord.guild.read 데이터 범위 전체")


def _guild_info(snapshot: GuildSnapshot) -> dict[str, object]:
    return {
        "guild_id": snapshot.guild_id,
        "name": snapshot.name,
        "member_count": snapshot.member_count,
        "presence_count": snapshot.presence_count,
        "bot_in_guild": snapshot.bot_in_guild,
    }


def _status_counts(counts: dict[ExecutionStatus, int]) -> DiscordExecutionStatusCounts:
    return DiscordExecutionStatusCounts(
        total=sum(counts.values()),
        pending=counts.get(ExecutionStatus.PENDING, 0),
        in_progress=counts.get(ExecutionStatus.IN_PROGRESS, 0),
        completed=counts.get(ExecutionStatus.COMPLETED, 0),
        failed=counts.get(ExecutionStatus.FAILED, 0),
        canceled=counts.get(ExecutionStatus.CANCELED, 0),
    )


async def _alumni_section(
    section: AlumniSection, request: Request, users: UserQueries
) -> AlumniSectionResponse:
    return AlumniSectionResponse(
        guilds=[
            AlumniGuildResponse.model_validate(
                {
                    **_guild_info(g.guild),
                    "task": AlumniGuildTaskResponse(
                        id=g.task.id or 0,
                        name=g.task.name,
                        is_active=g.task.is_active,
                        target_active=g.task.guild_target_active,
                        next_run_at=g.next_run_at,
                    )
                    if g.task
                    else None,
                }
            )
            for g in section.guilds
        ],
        today_executions=_status_counts(section.today_executions),
        next_run=AlumniNextRunResponse(
            task=_task(section.next_run.task),
            guild_id=section.next_run.guild_id,
            scheduled_at=section.next_run.scheduled_at,
        )
        if section.next_run
        else None,
        failed_executions=AlumniFailedExecutionsResponse(
            count=section.failed_count,
            recent=await _responses(section.failed_recent, request, users, include_members=False),
        ),
        member_issues=[
            AlumniMemberIssueResponse(
                guild_id=i.guild_id,
                execution_id=i.execution_id,
                executed_at=i.executed_at,
                unmatched_count=i.unmatched_count,
                invalid_nickname_count=i.invalid_nickname_count,
                grant_failed_count=i.grant_failed_count,
            )
            for i in section.member_issues
        ],
        inactive=[
            AlumniInactiveResponse(guild_id=i.guild_id, reason=i.reason) for i in section.inactive
        ],
    )


@router.get("/alumni/summary", response_model=AlumniSummaryResponse)
async def get_alumni_summary(
    user: ApprovedUser,
    service: AlumniServiceDep,
    clock: ClockDep,
    request: Request,
    users: UsersDep,
) -> AlumniSummaryResponse:
    summary = await service.summary(user.id, now=clock.now())
    return AlumniSummaryResponse(
        generated_at=summary.generated_at,
        alumni=await _alumni_section(summary.alumni, request, users) if summary.alumni else None,
    )


class AlumniRoleCountsResponse(BaseModel):
    graduate: int | None = Field(description="수료생")
    in_progress: int | None = Field(description="집중반")
    finished: int | None = Field(description="도약반")
    waiting: int | None = Field(description="대기 (상태 역할이 없는 멤버, G11)")


class AlumniCourseCountsResponse(BaseModel):
    course_code: str
    course_name: str | None = Field(description="과정 코드로 찾은 과정 이름 (없으면 null)")
    graduate: int | None
    in_progress: int | None
    finished: int | None


class AlumniGuildStatusResponse(BaseModel):
    guild_id: str
    name: str | None
    execution_id: uuid.UUID | None = Field(
        description="역할별 인원을 보고한 마지막 완료 실행 (dry run 제외, 없으면 null)"
    )
    executed_at: datetime | None
    role_counts: AlumniRoleCountsResponse | None
    course_counts: list[AlumniCourseCountsResponse] | None


class AlumniStatusResponse(BaseModel):
    guilds: list[AlumniGuildStatusResponse] | None = Field(
        description="discord.guild.read 데이터 범위 전체"
    )


@router.get("/alumni/status", response_model=AlumniStatusResponse)
async def get_alumni_status(user: ApprovedUser, service: AlumniServiceDep) -> AlumniStatusResponse:
    statuses = await service.status(user.id)
    if statuses is None:
        return AlumniStatusResponse(guilds=None)
    return AlumniStatusResponse(
        guilds=[
            AlumniGuildStatusResponse(
                guild_id=s.guild_id,
                name=s.name,
                execution_id=s.execution_id,
                executed_at=s.executed_at,
                role_counts=AlumniRoleCountsResponse.model_validate(s.role_counts)
                if s.role_counts is not None
                else None,
                course_counts=[
                    AlumniCourseCountsResponse(
                        course_code=c.counts.course_code,
                        course_name=c.course_name,
                        graduate=c.counts.graduate,
                        in_progress=c.counts.in_progress,
                        finished=c.counts.finished,
                    )
                    for c in s.course_counts
                ]
                if s.course_counts is not None
                else None,
            )
            for s in statuses
        ]
    )


class StatsPeriod(BaseModel):
    start: date
    end: date


class AlumniRoleChangeTotalsResponse(BaseModel):
    runs: int = Field(description="끝난(완료·실패) 실행 수")
    changed: int = Field(description="완료 실행의 역할 변경(granted_count) 합")
    failed_runs: int
    unmatched_latest: int | None = Field(
        description="서버별 마지막 완료 실행의 시트에 없는 멤버 합 (없으면 null)"
    )


class AlumniRoleChangeDayResponse(BaseModel):
    date: date
    runs: int
    changed: int
    failed: bool = Field(description="그날 실패한 실행이 있는지")
    unmatched: int | None = Field(
        description="그날 서버별 마지막 완료 실행의 시트에 없는 멤버 합 (없으면 null)"
    )


class AlumniRoleChangeStatsResponse(BaseModel):
    period: StatsPeriod
    totals: AlumniRoleChangeTotalsResponse | None = Field(
        description="discord.guild.read 데이터 범위 전체"
    )
    daily: list[AlumniRoleChangeDayResponse] | None = Field(
        description="기간 시작일부터 오늘까지 하루씩"
    )


@router.get("/alumni/role-change-stats", response_model=AlumniRoleChangeStatsResponse)
async def get_alumni_role_change_stats(
    user: ApprovedUser,
    service: AlumniServiceDep,
    clock: ClockDep,
    days: StatsDays = ROLE_STATS_DAYS,
) -> AlumniRoleChangeStatsResponse:
    now = clock.now()
    today = business_date(now)
    period = StatsPeriod(start=today - timedelta(days=days - 1), end=today)
    stats = await service.role_change_stats(user.id, days=days, now=now)
    if stats is None:
        return AlumniRoleChangeStatsResponse(period=period, totals=None, daily=None)
    totals, daily = stats
    return AlumniRoleChangeStatsResponse(
        period=period,
        totals=AlumniRoleChangeTotalsResponse(
            runs=totals.runs,
            changed=totals.changed,
            failed_runs=totals.failed_runs,
            unmatched_latest=totals.unmatched_latest,
        ),
        daily=[
            AlumniRoleChangeDayResponse(
                date=d.date, runs=d.runs, changed=d.changed, failed=d.failed, unmatched=d.unmatched
            )
            for d in daily
        ],
    )


# ------------------------------------------------- 서비스 운영 (DB-10c, 최고 관리자만)
def get_task_queue_probe(
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> TaskQueueProbe:
    return RedisTaskQueueProbe(settings.taskiq_redis_url)


def get_service_dashboard_service(
    queue: Annotated[TaskQueueProbe, Depends(get_task_queue_probe)],
) -> ServiceDashboardService:
    return ServiceDashboardService(
        stats=TortoiseExecutionStatsRepository(),
        executions=TortoiseExecutionRepository(),
        tasks=TortoiseBotTaskRepository(),
        queue=queue,
        database=TortoiseDatabaseProbe(),
    )


ServiceOpsDep = Annotated[ServiceDashboardService, Depends(get_service_dashboard_service)]


class QueueStatusResponse(BaseModel):
    status: QueueStatus = Field(description="WARN: 10분 넘게 기다린 실행이 있음, ERROR: 확인 실패")
    length: int | None = Field(description="워커가 아직 가져가지 않은 작업 수 (taskiq 대기열)")
    oldest_waiting_at: datetime | None = Field(
        description="가장 오래된 대기(PENDING) 실행의 생성 시각 (없으면 null)"
    )


class DatabaseStatusResponse(BaseModel):
    status: DatabaseStatus
    latency_ms: int | None
    migration_version: str | None = Field(description="aerich 테이블의 마지막 마이그레이션")


class ServiceStatusResponse(BaseModel):
    generated_at: datetime
    queue: QueueStatusResponse
    database: DatabaseStatusResponse


@router.get("/service/status", response_model=ServiceStatusResponse)
async def get_service_status(
    _: SuperAdmin, service: ServiceOpsDep, clock: ClockDep
) -> ServiceStatusResponse:
    status = await service.status(now=clock.now())
    return ServiceStatusResponse(
        generated_at=status.generated_at,
        queue=QueueStatusResponse(
            status=status.queue.status,
            length=status.queue.length,
            oldest_waiting_at=status.queue.oldest_waiting_at,
        ),
        database=DatabaseStatusResponse(
            status=status.database.status,
            latency_ms=status.database.latency_ms,
            migration_version=status.database.migration_version,
        ),
    )


class ExecutionStatsNumbers(BaseModel):
    total: int
    completed: int
    failed: int = Field(description="FAILED 전체 (타임아웃·만료 포함)")
    timed_out: int = Field(description="그중 타임아웃 (분류 TIMEOUT)")
    expired: int = Field(description="그중 만료 (분류 EXPIRED)")
    canceled: int = Field(description="운영진이 취소한 실행")
    retried: int = Field(description="멈춘 뒤 다시 실행한 실행 (attempt ≥ 2)")
    avg_seconds: int | None = Field(description="평균 처리 시간 (시작·끝이 모두 있는 실행만)")
    max_seconds: int | None


def _execution_numbers(numbers: ExecutionNumbers) -> dict[str, object]:
    return {
        "total": numbers.total,
        "completed": numbers.completed,
        "failed": numbers.failed,
        "timed_out": numbers.timed_out,
        "expired": numbers.expired,
        "canceled": numbers.canceled,
        "retried": numbers.retried,
        "avg_seconds": numbers.avg_seconds,
        "max_seconds": numbers.max_seconds,
    }


class ExecutionStatsTotals(ExecutionStatsNumbers):
    by_reason: dict[ExecutionFailureReason, int] = Field(description="실패 사유 코드별 건수")
    by_category: dict[FailureCategory, int] = Field(description="실패 사유 분류별 건수")


class ExecutionStatsDay(BaseModel):
    date: date
    total: int
    failed: int
    timed_out: int
    max_seconds: int | None


class ExecutionStatsRow(ExecutionStatsNumbers):
    target: ExecutionTarget = Field(
        description="COHORT = 과정-기수 작업, GUILD = 수료생·취업지원 작업"
    )
    task_count: int = Field(description="켜진 작업 수")
    waiting: int = Field(description="지금 대기·진행 중(PENDING·IN_PROGRESS)인 실행 수")


class ExecutionStatsResponse(BaseModel):
    period: StatsPeriod
    totals: ExecutionStatsTotals
    daily: list[ExecutionStatsDay]
    rows: list[ExecutionStatsRow]


@router.get("/service/execution-stats", response_model=ExecutionStatsResponse)
async def get_execution_stats(
    _: SuperAdmin,
    service: ServiceOpsDep,
    clock: ClockDep,
    days: StatsDays = EXECUTION_STATS_DAYS,
) -> ExecutionStatsResponse:
    stats = await service.execution_stats(days=days, now=clock.now())
    return ExecutionStatsResponse(
        period=StatsPeriod(start=stats.start, end=stats.end),
        totals=ExecutionStatsTotals.model_validate(
            {
                **_execution_numbers(stats.totals),
                "by_reason": stats.by_reason,
                "by_category": stats.by_category,
            }
        ),
        daily=[
            ExecutionStatsDay(
                date=d.date,
                total=d.total,
                failed=d.failed,
                timed_out=d.timed_out,
                max_seconds=d.max_seconds,
            )
            for d in stats.daily
        ],
        rows=[
            ExecutionStatsRow.model_validate(
                {
                    **_execution_numbers(r.numbers),
                    "target": r.target,
                    "task_count": r.task_count,
                    "waiting": r.waiting,
                }
            )
            for r in stats.rows
        ],
    )


class ServiceErrorsResponse(BaseModel):
    count: int = Field(description="기간 안 실패한 실행 수 (기수·서버 합계, 만료·타임아웃 포함)")
    by_reason: dict[ExecutionFailureReason, int] = Field(description="실패 사유 코드별 건수")
    by_category: dict[FailureCategory, int] = Field(description="실패 사유 분류별 건수")
    items: list[DiscordExecutionResponse] = Field(description="최신순 limit건")


@router.get("/service/errors", response_model=ServiceErrorsResponse)
async def get_service_errors(
    _: SuperAdmin,
    service: ServiceOpsDep,
    clock: ClockDep,
    request: Request,
    users: UsersDep,
    days: Annotated[int, Query(ge=1, le=30, description="최근 N일 (오늘 포함)")] = ERROR_DAYS,
    limit: Annotated[int, Query(ge=1, le=50)] = ERROR_LIMIT,
) -> ServiceErrorsResponse:
    errors = await service.errors(days=days, limit=limit, now=clock.now())
    return ServiceErrorsResponse(
        count=errors.count,
        by_reason=errors.by_reason,
        by_category=errors.by_category,
        items=await _responses(errors.items, request, users, include_members=False),
    )
