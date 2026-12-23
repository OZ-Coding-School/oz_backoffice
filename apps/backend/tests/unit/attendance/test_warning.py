"""1회 휴식 제한 초과 경고 결정 규칙 (재설계 R-3b, decisions T88)."""

import dataclasses
import uuid
from datetime import date, datetime

import pytest

from app.contexts.attendance.domain.enums import BreakKind, WarningDecision
from app.contexts.attendance.domain.state import IntervalRow
from app.contexts.attendance.domain.warning import (
    REASON_MAX_LENGTH,
    WarningTarget,
    is_outing_target,
    require_target,
    resolve_reason,
    warned_reason,
)
from app.shared.errors import BusinessRuleViolation, ConflictError, NotFoundError
from app.shared.time import KST

pytestmark = pytest.mark.unit

DAY = date(2026, 12, 22)

TARGET = WarningTarget(
    cohort_id=uuid.uuid4(),
    student_id=uuid.uuid4(),
    attend_date=DAY,
    interval=IntervalRow(
        id=uuid.uuid4(),
        kind=BreakKind.CAMERA_OFF,
        started_at=datetime(2026, 12, 22, 14, tzinfo=KST),
        start=None,
        over_limit_at=datetime(2026, 12, 22, 14, 20, tzinfo=KST),
        warning_decision=WarningDecision.PENDING,
    ),
    history_id=uuid.uuid4(),
)


def with_decision(decision: WarningDecision | None) -> WarningTarget:
    return dataclasses.replace(
        TARGET, interval=dataclasses.replace(TARGET.interval, warning_decision=decision)
    )


def resolve(
    decision: WarningDecision,
    reason: str | None = None,
    *,
    target: WarningTarget = TARGET,
    today: date = DAY,
) -> str:
    return resolve_reason(target, decision, reason, today=today, break_limit=20)


def test_warned_uses_auto_reason() -> None:
    assert resolve(WarningDecision.WARNED, "무시") == warned_reason(20)
    assert warned_reason(20) == (
        "운영진에게 사전 공유 없이 휴식 제한 기준(20분)을 초과한 것으로 확인됨."
    )


def test_no_sanction_needs_reason() -> None:
    assert resolve(WarningDecision.NO_SANCTION, "  사전 공유함 ") == "사전 공유함"
    for blank in (None, "", "   "):
        with pytest.raises(BusinessRuleViolation) as e:
            resolve(WarningDecision.NO_SANCTION, blank)
        assert e.value.code == "warning_reason_required"
    assert resolve(WarningDecision.NO_SANCTION, "가" * REASON_MAX_LENGTH)
    with pytest.raises(BusinessRuleViolation) as e:
        resolve(WarningDecision.NO_SANCTION, "가" * (REASON_MAX_LENGTH + 1))
    assert e.value.code == "warning_reason_too_long"


def test_only_once() -> None:
    """한 번 고르면 바꿀 수 없다 (T88 ①)."""
    for decided in (WarningDecision.NO_SANCTION, WarningDecision.WARNED):
        with pytest.raises(ConflictError) as e:
            resolve(WarningDecision.WARNED, target=with_decision(decided))
        assert e.value.code == "warning_already_decided"


def test_only_on_the_day() -> None:
    """그 휴식이 있었던 날 안에만 (T88 ②)."""
    with pytest.raises(BusinessRuleViolation) as e:
        resolve(WarningDecision.WARNED, today=date(2026, 12, 23))
    assert e.value.code == "warning_decision_closed"


def test_pending_cannot_be_chosen() -> None:
    with pytest.raises(BusinessRuleViolation) as e:
        resolve(WarningDecision.PENDING)
    assert e.value.code == "warning_decision_invalid"


def test_require_target() -> None:
    assert require_target(TARGET) is TARGET
    for missing in (None, with_decision(None)):
        with pytest.raises(NotFoundError) as e:
            require_target(missing)
        assert e.value.code == "warning_not_found"


@pytest.mark.parametrize(
    ("decision", "count", "expected"),
    [
        (WarningDecision.WARNED, 1, False),
        (WarningDecision.WARNED, 2, True),
        (WarningDecision.WARNED, 3, True),
        (WarningDecision.NO_SANCTION, 2, False),
    ],
)
def test_outing_target(decision: WarningDecision, count: int, expected: bool) -> None:
    assert is_outing_target(decision, count) is expected
