"""서비스 운영 대시보드 집계 (DB-10c, 원본 service_dashboard 규칙)."""

from datetime import UTC, date, datetime, timedelta

import pytest

from app.contexts.discord.domain.enums import ExecutionFailureReason, ExecutionStatus
from app.contexts.discord.domain.executions import FailureCategory
from app.contexts.discord.domain.service_dashboard import (
    ExecutionTarget,
    QueueStatus,
    StatsRow,
    category_counts,
    execution_daily,
    execution_numbers,
    queue_status,
    reason_counts,
)

pytestmark = pytest.mark.unit

NOW = datetime(2026, 11, 5, 3, tzinfo=UTC)
R = ExecutionFailureReason


def _row(
    status: ExecutionStatus,
    *,
    reason: ExecutionFailureReason | None = None,
    seconds: int | None = None,
    attempt: int = 1,
    days_ago: int = 0,
) -> StatsRow:
    created = NOW - timedelta(days=days_ago)
    return StatsRow(
        target=ExecutionTarget.COHORT,
        status=status,
        failure_reason=reason,
        attempt=attempt,
        started_at=created if seconds is not None else None,
        finished_at=created + timedelta(seconds=seconds) if seconds is not None else None,
        created_at=created,
    )


def test_queue_status_warns_after_ten_minutes() -> None:
    assert queue_status(None, NOW) is QueueStatus.OK
    assert queue_status(NOW - timedelta(minutes=10), NOW) is QueueStatus.OK
    assert queue_status(NOW - timedelta(minutes=10, seconds=1), NOW) is QueueStatus.WARN


def test_execution_numbers() -> None:
    rows = [
        _row(ExecutionStatus.COMPLETED, seconds=10, attempt=2),
        _row(ExecutionStatus.FAILED, reason=R.TIMEOUT_NO_REPORT, seconds=31),
        _row(ExecutionStatus.FAILED, reason=R.EXPIRED_UNCLAIMED),
        _row(ExecutionStatus.FAILED),
        _row(ExecutionStatus.CANCELED),
        _row(ExecutionStatus.PENDING),
    ]
    numbers = execution_numbers(rows)
    assert (numbers.total, numbers.completed, numbers.failed, numbers.canceled) == (6, 1, 3, 1)
    assert (numbers.timed_out, numbers.expired, numbers.retried) == (1, 1, 1)
    assert (numbers.avg_seconds, numbers.max_seconds) == (20, 31)  # 20.5는 짝수 쪽으로
    empty = execution_numbers([])
    assert (empty.total, empty.avg_seconds, empty.max_seconds) == (0, None, None)
    by_reason = reason_counts(rows)
    assert by_reason == {R.TIMEOUT_NO_REPORT: 1, R.EXPIRED_UNCLAIMED: 1, R.UNKNOWN: 1}
    assert category_counts(by_reason) == {
        FailureCategory.TIMEOUT: 1,
        FailureCategory.EXPIRED: 1,
        FailureCategory.UNKNOWN: 1,
    }


def test_execution_daily() -> None:
    rows = [
        _row(ExecutionStatus.FAILED, reason=R.TIMEOUT_NO_REPORT, seconds=5, days_ago=1),
        _row(ExecutionStatus.COMPLETED),
    ]
    days = execution_daily(rows, [date(2026, 11, d) for d in (4, 5)])
    assert [(d.total, d.failed, d.timed_out, d.max_seconds) for d in days] == [
        (1, 1, 1, 5),
        (1, 0, 0, None),
    ]
