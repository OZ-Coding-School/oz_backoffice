"""디스코드 대시보드 — 서비스 운영 탭 (decisions G19·G20, 계획 DB-10c).

원본 ServiceDashboardService를 옮겼다.

최고 관리자만 본다(라우터 의존성). 서비스 상태는 워커 대기열·DB를 영역마다 따로 확인하고,
한 영역이 실패해도 나머지는 돌려준다.
"""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from app.contexts.discord.application.executions import ExecutionView
from app.contexts.discord.domain.dashboard import day_start, days_between
from app.contexts.discord.domain.enums import ExecutionFailureReason, ExecutionStatus
from app.contexts.discord.domain.executions import (
    ExecutionFilter,
    ExecutionRepository,
    FailureCategory,
)
from app.contexts.discord.domain.service_dashboard import (
    DatabaseProbe,
    DatabaseStatus,
    ExecutionDay,
    ExecutionNumbers,
    ExecutionStatsRepository,
    ExecutionTarget,
    QueueStatus,
    TaskQueueProbe,
    category_counts,
    execution_daily,
    execution_numbers,
    queue_status,
    reason_counts,
)
from app.contexts.discord.domain.tasks import BotTaskRepository
from app.shared.time import business_date

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class QueueState:
    status: QueueStatus
    length: int | None  # 워커가 아직 가져가지 않은 작업 수
    oldest_waiting_at: datetime | None


@dataclass(frozen=True, slots=True)
class DatabaseState:
    status: DatabaseStatus
    latency_ms: int | None
    migration_version: str | None


@dataclass(frozen=True, slots=True)
class ServiceStatus:
    generated_at: datetime
    queue: QueueState
    database: DatabaseState


@dataclass(frozen=True, slots=True)
class TargetRow:
    target: ExecutionTarget
    task_count: int  # 켜진 작업 수
    waiting: int  # 지금 대기·진행 중인 실행 수
    numbers: ExecutionNumbers


@dataclass(frozen=True, slots=True)
class ExecutionStats:
    start: date
    end: date
    totals: ExecutionNumbers
    by_reason: dict[ExecutionFailureReason, int]
    by_category: dict[FailureCategory, int]
    daily: list[ExecutionDay]
    rows: list[TargetRow]


@dataclass(frozen=True, slots=True)
class ServiceErrors:
    count: int
    by_reason: dict[ExecutionFailureReason, int]
    by_category: dict[FailureCategory, int]
    items: list[ExecutionView]


class ServiceDashboardService:
    def __init__(
        self,
        *,
        stats: ExecutionStatsRepository,
        executions: ExecutionRepository,
        tasks: BotTaskRepository,
        queue: TaskQueueProbe,
        database: DatabaseProbe,
        perf_counter: Callable[[], float] = time.perf_counter,
    ) -> None:
        self._stats = stats
        self._executions = executions
        self._tasks = tasks
        self._queue = queue
        self._database = database
        self._perf_counter = perf_counter

    # ------------------------------------------------------------------ 서비스 상태
    async def status(self, *, now: datetime) -> ServiceStatus:
        return ServiceStatus(now, await self._queue_state(now), await self._database_state())

    async def _queue_state(self, now: datetime) -> QueueState:
        try:
            length = await self._queue.length()
            oldest = await self._stats.oldest_pending_at()
        except Exception:
            # 영역마다 따로 확인한다 (한 영역의 실패로 나머지를 숨기지 않는다)
            logger.exception("서비스 상태 - 워커 대기열 확인 실패")
            return QueueState(QueueStatus.ERROR, None, None)
        return QueueState(queue_status(oldest, now), length, oldest)

    async def _database_state(self) -> DatabaseState:
        try:
            started = self._perf_counter()
            await self._database.ping()
            latency = round((self._perf_counter() - started) * 1000)
            version = await self._database.migration_version()
        except Exception:
            logger.exception("서비스 상태 - DB 확인 실패")
            return DatabaseState(DatabaseStatus.ERROR, None, None)
        return DatabaseState(DatabaseStatus.OK, latency, version)

    # ------------------------------------------------------------------ 실행 처리 현황
    async def execution_stats(self, *, days: int, now: datetime) -> ExecutionStats:
        today = business_date(now)
        start = today - timedelta(days=days - 1)
        rows = await self._stats.stats_rows(created_from=day_start(start))
        tasks = await self._stats.active_tasks_by_target()
        running = await self._stats.running_by_target()
        by_reason = reason_counts(rows)
        return ExecutionStats(
            start=start,
            end=today,
            totals=execution_numbers(rows),
            by_reason=by_reason,
            by_category=category_counts(by_reason),
            daily=execution_daily(rows, days_between(start, today)),
            rows=[
                TargetRow(
                    target=target,
                    task_count=tasks.get(target, 0),
                    waiting=running.get(target, 0),
                    numbers=execution_numbers([r for r in rows if r.target is target]),
                )
                for target in ExecutionTarget
            ],
        )

    # ------------------------------------------------------------------ 최근 오류
    async def errors(self, *, days: int, limit: int, now: datetime) -> ServiceErrors:
        created_from = day_start(business_date(now) - timedelta(days=days - 1))
        by_reason = await self._stats.failed_reason_counts(created_from=created_from)
        failed, _ = await self._executions.search(
            ExecutionFilter(status=ExecutionStatus.FAILED, created_from=created_from),
            limit=limit,
            offset=0,
        )
        tasks = {t.id: t for t in await self._tasks.list_by_ids([e.bot_task_id for e in failed])}
        return ServiceErrors(
            count=sum(by_reason.values()),
            by_reason=by_reason,
            by_category=category_counts(by_reason),
            items=[ExecutionView(e, tasks.get(e.bot_task_id)) for e in failed],
        )
