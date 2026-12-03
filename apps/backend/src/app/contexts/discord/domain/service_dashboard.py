"""디스코드 대시보드 — 서비스 운영 집계 (decisions G19·G20, 계획 DB-10c, 원본 service_dashboard).

- 서비스 상태는 워커 대기열과 DB만 본다(G20: 봇·스케줄러·Discord 연결 상태 칸 없음).
  대기열은 10분 넘게 기다린 실행이 있으면 주의(원본 기준).
- 실행 처리 현황·최근 오류는 기수·서버 실행을 합쳐 생성 시각 기준으로 센다(수동 실행·dry run 포함).
"""

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from enum import StrEnum
from typing import Protocol

from app.contexts.discord.domain.enums import ExecutionFailureReason, ExecutionStatus
from app.contexts.discord.domain.executions import FailureCategory, failure_category
from app.shared.time import KST

QUEUE_WARN_AFTER = timedelta(minutes=10)  # 가장 오래된 대기 실행이 이만큼 넘게 기다리면 주의
EXECUTION_STATS_DAYS = 30  # 실행 처리 현황 기본 기간 (1~90일)
ERROR_DAYS = 7  # 최근 오류 기본 기간 (1~30일)
ERROR_LIMIT = 20  # 최근 오류 기본 건수 (1~50건)

_S = ExecutionStatus


class ExecutionTarget(StrEnum):
    COHORT = "COHORT"  # 과정-기수 작업
    GUILD = "GUILD"  # 수료생·취업지원 작업


class QueueStatus(StrEnum):
    OK = "OK"
    WARN = "WARN"  # 10분 넘게 기다린 실행이 있음
    ERROR = "ERROR"  # 대기열·DB를 확인하지 못함


class DatabaseStatus(StrEnum):
    OK = "OK"
    ERROR = "ERROR"


def queue_status(oldest_waiting_at: datetime | None, now: datetime) -> QueueStatus:
    late = oldest_waiting_at is not None and now - oldest_waiting_at > QUEUE_WARN_AFTER
    return QueueStatus.WARN if late else QueueStatus.OK


@dataclass(frozen=True, slots=True)
class StatsRow:
    """실행 처리 현황용 실행 하나 (필요한 칸만)."""

    target: ExecutionTarget
    status: ExecutionStatus
    failure_reason: ExecutionFailureReason | None
    attempt: int
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime

    @property
    def day(self) -> date:
        return self.created_at.astimezone(KST).date()

    @property
    def seconds(self) -> float | None:
        if self.started_at is None or self.finished_at is None:
            return None
        return max((self.finished_at - self.started_at).total_seconds(), 0.0)

    @property
    def category(self) -> FailureCategory:
        """FAILED 실행의 분류 (사유가 없으면 UNKNOWN)."""
        return failure_category(self.failure_reason) or FailureCategory.UNKNOWN


@dataclass(frozen=True, slots=True)
class ExecutionNumbers:
    total: int
    completed: int
    failed: int  # FAILED 전체 (타임아웃·만료 포함)
    timed_out: int  # 그중 분류 TIMEOUT
    expired: int  # 그중 분류 EXPIRED
    canceled: int
    retried: int  # 멈춘 뒤 다시 실행한 실행 (attempt ≥ 2)
    avg_seconds: int | None  # 처리 시간 (시작·끝이 모두 있는 실행만)
    max_seconds: int | None


def execution_numbers(rows: Sequence[StatsRow]) -> ExecutionNumbers:
    durations = [s for row in rows if (s := row.seconds) is not None]
    failed = [row for row in rows if row.status is _S.FAILED]
    return ExecutionNumbers(
        total=len(rows),
        completed=sum(1 for row in rows if row.status is _S.COMPLETED),
        failed=len(failed),
        timed_out=sum(1 for row in failed if row.category is FailureCategory.TIMEOUT),
        expired=sum(1 for row in failed if row.category is FailureCategory.EXPIRED),
        canceled=sum(1 for row in rows if row.status is _S.CANCELED),
        retried=sum(1 for row in rows if row.attempt >= 2),
        avg_seconds=round(sum(durations) / len(durations)) if durations else None,
        max_seconds=round(max(durations)) if durations else None,
    )


def reason_counts(rows: Iterable[StatsRow]) -> dict[ExecutionFailureReason, int]:
    """FAILED 실행의 사유 코드별 건수 (사유가 없으면 UNKNOWN)."""
    counts: dict[ExecutionFailureReason, int] = defaultdict(int)
    for row in rows:
        if row.status is _S.FAILED:
            counts[row.failure_reason or ExecutionFailureReason.UNKNOWN] += 1
    return dict(counts)


def category_counts(
    by_reason: dict[ExecutionFailureReason, int],
) -> dict[FailureCategory, int]:
    """사유 코드별 건수 → 분류별 건수 (있는 분류만)."""
    counts: dict[FailureCategory, int] = defaultdict(int)
    for reason, count in by_reason.items():
        counts[failure_category(reason) or FailureCategory.UNKNOWN] += count
    return dict(counts)


@dataclass(frozen=True, slots=True)
class ExecutionDay:
    date: date
    total: int
    failed: int
    timed_out: int
    max_seconds: int | None


def execution_daily(rows: Sequence[StatsRow], days: Sequence[date]) -> list[ExecutionDay]:
    by_day: dict[date, list[StatsRow]] = defaultdict(list)
    for row in rows:
        by_day[row.day].append(row)
    result: list[ExecutionDay] = []
    for day in days:
        numbers = execution_numbers(by_day.get(day, []))
        result.append(
            ExecutionDay(
                date=day,
                total=numbers.total,
                failed=numbers.failed,
                timed_out=numbers.timed_out,
                max_seconds=numbers.max_seconds,
            )
        )
    return result


# ------------------------------------------------------------------ 포트
class ExecutionStatsRepository(Protocol):
    async def stats_rows(self, *, created_from: datetime) -> list[StatsRow]:
        """기간 안 모든 실행 (수동 실행·dry run 포함)."""
        ...

    async def failed_reason_counts(
        self, *, created_from: datetime
    ) -> dict[ExecutionFailureReason, int]: ...
    async def oldest_pending_at(self) -> datetime | None:
        """가장 오래된 대기(PENDING) 실행의 생성 시각."""
        ...

    async def running_by_target(self) -> dict[ExecutionTarget, int]:
        """지금 대기·진행 중인 실행 수."""
        ...

    async def active_tasks_by_target(self) -> dict[ExecutionTarget, int]:
        """켜진 작업 수."""
        ...


class TaskQueueProbe(Protocol):
    async def length(self) -> int:
        """워커가 아직 가져가지 않은 작업 수 (taskiq 대기열)."""
        ...


class DatabaseProbe(Protocol):
    async def ping(self) -> None: ...
    async def migration_version(self) -> str | None:
        """마지막으로 적용한 마이그레이션."""
        ...
