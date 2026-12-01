"""멘토링 정산 (decisions M16·M29·M30·A55·A120).

- 단위: 멘토 × 월(KST, 세션 시작 월) × 기수. DRAFT에서 집계하고 CLOSED로 마감한다.
- 명세(세션 단위)에 정산 시점 단가·정산 기준을 스냅샷한다. 세션은 한 번만 정산된다(DB 유니크).
- 정산 시간: 근거 계약의 정산 기준이 실제 진행이면 기록한 진행 시간, 신청 시간이면 신청 시간.
- 금액(A120, 기존 멘토링 툴과 같은 계산): 시급 세션은 정산서에서 **같은 시급끼리 분을 모아
  한 번에 반올림**(round(분 / 60 × 시급))하고, 회당 단가·노쇼 금액은 그대로 더한다. 명세의 세션별
  금액은 참고용(세션마다 반올림)이다.
- 노쇼: 계약의 노쇼 고정 금액, 비어 있으면 계약 단가의 절반(반올림).
"""

import uuid
from dataclasses import dataclass, field
from datetime import date, datetime

from app.contexts.mentoring.domain.enums import (
    MentoringSettlementPolicy,
    MentoringSettlementStatus,
    PayUnit,
    SettlementItemType,
)
from app.shared.domain import AggregateRoot, Entity
from app.shared.errors import BusinessRuleViolation


def _rule(condition: bool, message: str, code: str) -> None:
    if not condition:
        raise BusinessRuleViolation(message, code=code)


def billable_minutes(
    policy: MentoringSettlementPolicy, *, requested: int, recorded: int | None
) -> int:
    if policy is MentoringSettlementPolicy.STUDENT_REQUEST:
        return requested
    return recorded or 0


def _round_half_up(numerator: int, denominator: int) -> int:
    """양수 나눗셈의 반올림 (기존 툴의 Math.round와 같게, 0.5는 올림)."""
    return (2 * numerator + denominator) // (2 * denominator)


def hourly_amount(pay_rate: int, minutes: int) -> int:
    """시급 × 분 / 60 을 원 단위로 반올림."""
    return _round_half_up(pay_rate * minutes, 60)


def session_amount(pay_unit: PayUnit, pay_rate: int, minutes: int) -> int:
    """명세 한 줄의 참고 금액. 정산서 총액은 `MentoringSettlement.total_amount`가 따로 계산한다."""
    _rule(
        pay_unit in (PayUnit.HOURLY, PayUnit.PER_SESSION),
        "멘토링 정산은 시급·회당 단가만 씁니다.",
        "invalid_pay_unit",
    )
    if pay_unit is PayUnit.PER_SESSION:
        return pay_rate
    return hourly_amount(pay_rate, minutes)


def no_show_amount(fixed: int | None, pay_rate: int) -> int:
    """노쇼 지급액: 계약의 노쇼 고정 금액, 없으면 단가의 절반 (A120)."""
    return fixed if fixed is not None else _round_half_up(pay_rate, 2)


def month_start(value: date) -> date:
    return value.replace(day=1)


def next_month(value: date) -> date:
    first = month_start(value)
    return (
        first.replace(year=first.year + 1, month=1)
        if first.month == 12
        else first.replace(month=first.month + 1)
    )


@dataclass(kw_only=True, eq=False)
class SettlementItem(Entity):
    session_id: uuid.UUID
    cohort_id: uuid.UUID
    item_type: SettlementItemType
    settlement_policy: MentoringSettlementPolicy
    billable_minutes: int
    pay_unit: PayUnit
    pay_rate: int
    amount: int
    session_starts_at: datetime | None = None  # 조회용 (저장하지 않음)
    created_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class SettlementTotals:
    """저장된 합계. 명세를 불러오지 않은 조회(목록)와 마감 스냅샷에 쓴다."""

    session_count: int
    total_minutes: int
    total_amount: int


@dataclass(kw_only=True, eq=False)
class MentoringSettlement(AggregateRoot):
    mentor_id: uuid.UUID
    cohort_id: uuid.UUID
    settlement_month: date
    status: MentoringSettlementStatus = MentoringSettlementStatus.DRAFT
    items: list[SettlementItem] = field(default_factory=list)
    # 저장된 합계: 있으면 이 값을 쓰고, 다시 집계(replace_items)하면 명세로 새로 계산한다
    stored_totals: SettlementTotals | None = None
    closed_at: datetime | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None

    def __post_init__(self) -> None:
        self.settlement_month = month_start(self.settlement_month)

    @property
    def session_count(self) -> int:
        if self.stored_totals is not None:
            return self.stored_totals.session_count
        return len(self.items)

    @property
    def total_minutes(self) -> int:
        if self.stored_totals is not None:
            return self.stored_totals.total_minutes
        return sum(i.billable_minutes for i in self.items)

    @property
    def total_amount(self) -> int:
        """시급 세션은 같은 시급끼리 분을 모아 한 번에 반올림, 나머지(회당·노쇼)는 그대로 더한다."""
        if self.stored_totals is not None:
            return self.stored_totals.total_amount
        hourly_minutes: dict[int, int] = {}
        fixed = 0
        for item in self.items:
            if item.item_type is SettlementItemType.SESSION and item.pay_unit is PayUnit.HOURLY:
                hourly_minutes[item.pay_rate] = (
                    hourly_minutes.get(item.pay_rate, 0) + item.billable_minutes
                )
            else:
                fixed += item.amount
        return fixed + sum(hourly_amount(rate, m) for rate, m in hourly_minutes.items())

    @property
    def is_closed(self) -> bool:
        return self.status is MentoringSettlementStatus.CLOSED

    def replace_items(self, items: list[SettlementItem]) -> None:
        """다시 집계: DRAFT만 새로 계산한다."""
        _rule(not self.is_closed, "마감한 정산은 바꿀 수 없습니다.", "settlement_closed")
        self.items = list(items)
        self.stored_totals = None  # 새 명세로 계산

    def close(self, now: datetime) -> None:
        _rule(not self.is_closed, "이미 마감한 정산입니다.", "settlement_closed")
        self.status = MentoringSettlementStatus.CLOSED
        self.closed_at = now

    def reopen(self) -> None:
        """다시 열기 (A121): 마감한 정산을 DRAFT로 되돌려 다시 집계·마감한다."""
        _rule(self.is_closed, "마감한 정산만 다시 열 수 있습니다.", "settlement_not_closed")
        self.status = MentoringSettlementStatus.DRAFT
        self.closed_at = None
