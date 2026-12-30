"""수강생 내 출결현황 단위기간 요약 (decisions V23)."""

from datetime import date

import pytest

from app.contexts.attendance.domain.hrd_sync import HrdDayValues
from app.contexts.attendance.domain.my_attendance import (
    current_period,
    is_recognized,
    period_stats,
    total_stats,
)
from app.contexts.attendance.domain.vacation import UnitPeriod

pytestmark = pytest.mark.unit

P1 = UnitPeriod(number=1, start=date(2026, 12, 1), end=date(2026, 12, 31))
P2 = UnitPeriod(number=2, start=date(2027, 1, 1), end=date(2027, 1, 31))


def v(code: str | None, name: str | None = None) -> HrdDayValues:
    return HrdDayValues(600, 1130, code, name)


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        (v("01", "출석"), True),
        (v("03", "지각"), True),
        (v("04", "외출"), True),
        (v("05", "조퇴"), True),
        (v(None, "휴가"), True),
        (v("02", "결석"), False),
        (v("99", "중도탈락미출석"), False),
        (v(None, "공가"), False),
        (v(None, None), False),
    ],
)
def test_recognized_codes(values: HrdDayValues, expected: bool) -> None:
    assert is_recognized(values) is expected


def test_period_stats_counts_before_today_and_accumulates_absence() -> None:
    hrd = {
        date(2026, 12, 1): v("03"),
        date(2026, 12, 2): v("05"),
        date(2026, 12, 3): v("04"),
        date(2026, 12, 4): v("03"),
        date(2026, 12, 7): v("02"),
        date(2026, 12, 8): v(None, "휴가"),
        date(2026, 12, 9): v("01"),
        date(2026, 12, 10): v("02"),  # 오늘: 퇴실 전에는 02라 세지 않는다
        date(2026, 11, 30): v("03"),  # 기간 밖
    }
    stats = period_stats(P1, hrd, today=date(2026, 12, 10), training_days=20)
    assert (stats.recognized_days, stats.late, stats.early_leave, stats.outing) == (6, 2, 1, 1)
    # 지각·조퇴·외출 4회 → 누적 결석 1, HRD 결석 1
    assert (stats.hrd_absent, stats.accumulated_absent, stats.absent) == (1, 1, 2)
    # (6 − 1) ÷ 20 = 250‰
    assert stats.rate_permille == 250


def test_rate_floors_and_no_training_day() -> None:
    hrd = {date(2026, 12, 1): v("01"), date(2026, 12, 2): v("01")}
    assert period_stats(P1, hrd, today=date(2027, 1, 1), training_days=3).rate_permille == 666
    assert period_stats(P1, {}, today=date(2027, 1, 1), training_days=0).rate_permille is None


def test_total_sums_period_accumulation() -> None:
    late2 = {date(2026, 12, 1): v("03"), date(2026, 12, 2): v("03")}
    late2_next = {date(2027, 1, 4): v("03"), date(2027, 1, 5): v("03")}
    today = date(2027, 2, 1)
    first = period_stats(P1, late2, today=today, training_days=20)
    second = period_stats(P2, late2_next, today=today, training_days=19)
    total = total_stats([first, second], training_days=39)
    # 단위기간마다 지각 2회라 누적 결석은 0 (합쳐서 4회여도 다시 세지 않는다)
    assert (total.late, total.accumulated_absent, total.recognized_days) == (4, 0, 4)
    assert total.training_days == 39


def test_current_period() -> None:
    periods = [P1, P2]
    assert current_period(periods, date(2027, 1, 13)) == P2
    assert current_period(periods, date(2026, 11, 1)) == P1
    assert current_period(periods, date(2027, 3, 1)) == P2
    assert current_period([], date(2027, 1, 1)) is None
