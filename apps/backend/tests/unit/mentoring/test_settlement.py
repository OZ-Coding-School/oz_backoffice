"""정산 계산·상태 (M16·M29·M30·A55·A120)."""

from datetime import UTC, date, datetime

import pytest

from app.contexts.mentoring.domain.enums import (
    MentoringSettlementPolicy,
    MentoringSettlementStatus,
    PayUnit,
    SettlementItemType,
)
from app.contexts.mentoring.domain.settlement import (
    MentoringSettlement,
    SettlementItem,
    billable_minutes,
    next_month,
    no_show_amount,
    session_amount,
)
from app.shared.errors import BusinessRuleViolation
from app.shared.ids import new_id

pytestmark = pytest.mark.unit


def test_billable_minutes_by_policy() -> None:
    actual = MentoringSettlementPolicy.ACTUAL_DURATION
    request = MentoringSettlementPolicy.STUDENT_REQUEST
    assert billable_minutes(actual, requested=60, recorded=90) == 90
    assert billable_minutes(request, requested=60, recorded=90) == 60
    assert billable_minutes(actual, requested=60, recorded=None) == 0


def test_amount_rounds_and_units() -> None:
    """기존 툴과 같이 반올림 (A120, 0.5는 올림)."""
    assert session_amount(PayUnit.HOURLY, 30000, 90) == 45000
    assert session_amount(PayUnit.HOURLY, 33333, 30) == 16667  # 16666.5 → 반올림
    assert session_amount(PayUnit.HOURLY, 10001, 1) == 167  # 166.68 → 반올림
    assert session_amount(PayUnit.HOURLY, 10002, 1) == 167  # 166.7
    assert session_amount(PayUnit.HOURLY, 9990, 1) == 167  # 166.5 → 올림
    assert session_amount(PayUnit.HOURLY, 9989, 1) == 166  # 166.48
    assert session_amount(PayUnit.PER_SESSION, 50000, 30) == 50000
    with pytest.raises(BusinessRuleViolation):
        session_amount(PayUnit.MONTHLY, 1, 1)


def test_no_show_amount_fixed_or_half_rate() -> None:
    """노쇼: 계약의 고정 금액, 없으면 단가의 절반 (A120)."""
    assert no_show_amount(10000, 30000) == 10000
    assert no_show_amount(0, 30000) == 0
    assert no_show_amount(None, 30000) == 15000
    assert no_show_amount(None, 33333) == 16667  # 16666.5 → 반올림


def test_total_rounds_hourly_once_per_rate() -> None:
    """정산서 총액: 같은 시급의 분을 모아 한 번에 반올림, 회당·노쇼는 그대로 (A120)."""
    settlement = MentoringSettlement(
        mentor_id=new_id(), cohort_id=new_id(), settlement_month=date(2026, 11, 1)
    )

    def item(kind: SettlementItemType, unit: PayUnit, rate: int, minutes: int) -> SettlementItem:
        amount = rate if kind is SettlementItemType.NO_SHOW else session_amount(unit, rate, minutes)
        return SettlementItem(
            session_id=new_id(),
            cohort_id=settlement.cohort_id,
            item_type=kind,
            settlement_policy=MentoringSettlementPolicy.ACTUAL_DURATION,
            billable_minutes=minutes,
            pay_unit=unit,
            pay_rate=rate,
            amount=amount,
        )

    session, hourly = SettlementItemType.SESSION, PayUnit.HOURLY
    settlement.replace_items([item(session, hourly, 33333, 30) for _ in range(3)])
    # 세션마다 반올림하면 16667 × 3 = 50001, 모아서 반올림하면 round(49999.5) = 50000
    assert sum(i.amount for i in settlement.items) == 50001
    assert settlement.total_amount == 50000
    settlement.replace_items(
        [
            item(session, hourly, 33333, 30),
            item(session, hourly, 40000, 30),  # 다른 시급은 따로 반올림
            item(session, PayUnit.PER_SESSION, 50000, 60),
            item(SettlementItemType.NO_SHOW, hourly, 16667, 0),
        ]
    )
    assert settlement.total_amount == 16667 + 20000 + 50000 + 16667


def test_stored_totals_until_recomputed() -> None:
    """저장된 합계(목록·마감 스냅샷)를 쓰고, 다시 집계하면 명세로 새로 계산한다."""
    from app.contexts.mentoring.domain.settlement import SettlementTotals

    settlement = MentoringSettlement(
        mentor_id=new_id(),
        cohort_id=new_id(),
        settlement_month=date(2026, 11, 1),
        stored_totals=SettlementTotals(session_count=5, total_minutes=330, total_amount=295000),
    )
    assert (settlement.session_count, settlement.total_minutes, settlement.total_amount) == (
        5,
        330,
        295000,
    )
    settlement.replace_items([])
    assert (settlement.session_count, settlement.total_minutes, settlement.total_amount) == (
        0,
        0,
        0,
    )


def test_months() -> None:
    assert next_month(date(2026, 12, 15)) == date(2027, 1, 1)
    assert next_month(date(2026, 11, 1)) == date(2026, 12, 1)


def test_settlement_totals_and_close() -> None:
    settlement = MentoringSettlement(
        mentor_id=new_id(), cohort_id=new_id(), settlement_month=date(2026, 11, 20)
    )
    assert settlement.settlement_month == date(2026, 11, 1)

    def item(amount: int, minutes: int, kind: SettlementItemType) -> SettlementItem:
        return SettlementItem(
            session_id=new_id(),
            cohort_id=settlement.cohort_id,
            item_type=kind,
            settlement_policy=MentoringSettlementPolicy.ACTUAL_DURATION,
            billable_minutes=minutes,
            pay_unit=PayUnit.HOURLY,
            pay_rate=30000,
            amount=amount,
        )

    settlement.replace_items(
        [item(30000, 60, SettlementItemType.SESSION), item(10000, 0, SettlementItemType.NO_SHOW)]
    )
    assert (settlement.session_count, settlement.total_minutes, settlement.total_amount) == (
        2,
        60,
        40000,
    )
    now = datetime(2026, 12, 3, tzinfo=UTC)
    settlement.close(now)
    assert (settlement.status, settlement.closed_at) == (MentoringSettlementStatus.CLOSED, now)
    with pytest.raises(BusinessRuleViolation) as closed:
        settlement.replace_items([])
    assert closed.value.code == "settlement_closed"
    # 다시 열기 (A121): DRAFT로 되돌리고 다시 집계할 수 있다
    settlement.reopen()
    assert (settlement.status, settlement.closed_at) == (MentoringSettlementStatus.DRAFT, None)
    settlement.replace_items([])
    with pytest.raises(BusinessRuleViolation) as not_closed:
        settlement.reopen()
    assert not_closed.value.code == "settlement_not_closed"
    settlement.close(now)
    with pytest.raises(BusinessRuleViolation):
        settlement.close(now)
