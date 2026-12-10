"""판정 구분과 상태 (AT-5b, decisions T20)."""

import uuid
from datetime import date, datetime, timedelta

import pytest

from app.contexts.attendance.domain.enums import AdminBasis, LogCategory, LogStatus
from app.contexts.attendance.domain.judgement import (
    break_category,
    break_status,
    entry_category,
    minutes,
    status_of,
)
from app.contexts.attendance.domain.schedule import DaySchedule
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.shared.time import KST

pytestmark = pytest.mark.unit

SCHEDULE = DaySchedule.of(AttendanceSettings(cohort_id=uuid.uuid4()), date(2026, 12, 10))


def kst(hour: int, minute: int, second: int = 0) -> datetime:
    return datetime(2026, 12, 10, hour, minute, second, tzinfo=KST)


def test_entry_category_boundary() -> None:
    assert entry_category(SCHEDULE, kst(10, 20)) is LogCategory.NORMAL_ENTRY  # 10:10 + 유예 10분
    assert entry_category(SCHEDULE, kst(10, 20, 1)) is LogCategory.LATE_ENTRY


@pytest.mark.parametrize(
    ("category", "status"),
    [
        (LogCategory.NORMAL_ENTRY, LogStatus.NORMAL),
        (LogCategory.LATE_ENTRY, LogStatus.CHECK_REQUIRED),
        (LogCategory.NO_ENTRY, LogStatus.CHECK_REQUIRED),
        (LogCategory.NORMAL_EXIT, LogStatus.NORMAL),
        (LogCategory.EARLY_EXIT, LogStatus.CHECK_REQUIRED),
        (LogCategory.NORMAL_BREAK, LogStatus.NORMAL),
    ],
)
def test_status_of(category: LogCategory, status: LogStatus) -> None:
    assert status_of(category) is status


def test_status_of_rejects_break_over() -> None:
    with pytest.raises(ValueError, match="break_status"):
        status_of(LogCategory.BREAK_OVER_LIMIT)


@pytest.mark.parametrize(
    ("over_break", "over_daily", "basis", "category", "status"),
    [
        (False, False, AdminBasis.DAILY_TOTAL, LogCategory.NORMAL_BREAK, LogStatus.NORMAL),
        (
            True,
            False,
            AdminBasis.DAILY_TOTAL,
            LogCategory.BREAK_OVER_LIMIT,
            LogStatus.CHECK_REQUIRED,
        ),
        (
            True,
            False,
            AdminBasis.PER_BREAK,
            LogCategory.BREAK_OVER_LIMIT,
            LogStatus.ACTION_REQUIRED,
        ),
        (
            False,
            True,
            AdminBasis.DAILY_TOTAL,
            LogCategory.DAILY_BREAK_OVER_LIMIT,
            LogStatus.ACTION_REQUIRED,
        ),
        (
            False,
            True,
            AdminBasis.PER_BREAK,
            LogCategory.DAILY_BREAK_OVER_LIMIT,
            LogStatus.CHECK_REQUIRED,
        ),
        (
            True,
            True,
            AdminBasis.PER_BREAK,
            LogCategory.DAILY_BREAK_OVER_LIMIT,
            LogStatus.ACTION_REQUIRED,
        ),
    ],
)
def test_break_category_and_status(
    over_break: bool,
    over_daily: bool,
    basis: AdminBasis,
    category: LogCategory,
    status: LogStatus,
) -> None:
    assert break_category(over_break=over_break, over_daily=over_daily) is category
    assert break_status(over_break=over_break, over_daily=over_daily, basis=basis) is status


def test_minutes_round_up() -> None:
    assert minutes(timedelta()) == 0
    assert minutes(timedelta(seconds=1)) == 1
    assert minutes(timedelta(minutes=20)) == 20
    assert minutes(timedelta(minutes=20, seconds=1)) == 21
