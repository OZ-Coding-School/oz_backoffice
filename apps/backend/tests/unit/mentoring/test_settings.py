from datetime import date
from typing import Any

import pytest

from app.contexts.mentoring.domain.settings import (
    BlockDays,
    CohortMentoringSettings,
    MentoringBlockTime,
    MentoringHoliday,
)
from app.shared.errors import BusinessRuleViolation
from app.shared.ids import new_id

pytestmark = pytest.mark.unit


def settings(**overrides: Any) -> CohortMentoringSettings:
    values: dict[str, Any] = {"cohort_id": new_id(), "allow_1_on_1": True}
    values.update(overrides)
    return CohortMentoringSettings(**values)


def test_valid_settings_and_change() -> None:
    current = settings(allowed_duration=60, min_lead_hours=6)
    changed = current.changed({"max_pending_requests": 3, "allow_team_mentoring": True})
    assert (changed.id, changed.max_pending_requests) == (current.id, 3)
    with pytest.raises(BusinessRuleViolation) as exc:
        current.changed({"cohort_id": new_id()})
    assert exc.value.code == "invalid_settings_field"


@pytest.mark.parametrize(
    ("overrides", "code"),
    [
        ({"allow_1_on_1": False}, "mentoring_mode_required"),
        ({"allowed_duration": 45}, "invalid_allowed_duration"),
        ({"allowed_duration": 90}, "invalid_allowed_duration"),
        ({"min_lead_hours": 48}, "invalid_min_lead_hours"),
        ({"min_lead_hours": 0}, "invalid_min_lead_hours"),
        ({"max_pending_requests": 0}, "invalid_max_pending_requests"),
        ({"max_pending_requests": 4}, "invalid_max_pending_requests"),
    ],
)
def test_settings_rules(overrides: dict[str, Any], code: str) -> None:
    with pytest.raises(BusinessRuleViolation) as exc:
        settings(**overrides)
    assert exc.value.code == code


def block(start: date, end: date, t1: int, t2: int, **kw: Any) -> MentoringBlockTime:
    """시각은 시 단위."""
    return MentoringBlockTime(
        cohort_id=new_id(),
        period_start=start,
        period_end=end,
        start_minute=t1 * 60,
        end_minute=t2 * 60,
        **kw,
    )


NOV = (date(2026, 11, 1), date(2026, 11, 30))


def test_block_validation_and_reason() -> None:
    assert block(*NOV, 9, 18, reason="  ").reason is None
    assert block(*NOV, 22, 24).end_minute == 1440  # 24:00까지 (A131)
    for args, code in (
        ((date(2026, 12, 1), date(2026, 11, 1), 9, 18), "invalid_block_period"),
        ((*NOV, 18, 9), "invalid_block_time"),
        ((*NOV, 9, 9), "invalid_block_time"),
        ((*NOV, 23, 25), "invalid_block_time"),  # 자정을 넘기면 두 개로 나눈다
    ):
        with pytest.raises(BusinessRuleViolation) as exc:
            block(*args)
        assert exc.value.code == code
    with pytest.raises(BusinessRuleViolation) as half:
        MentoringBlockTime(
            cohort_id=new_id(),
            period_start=NOV[0],
            period_end=NOV[1],
            start_minute=15,
            end_minute=60,
        )
    assert half.value.code == "invalid_block_time"  # 30분 단위
    with pytest.raises(BusinessRuleViolation) as reason:
        block(*NOV, 9, 18, reason="가" * 201)
    assert reason.value.code == "invalid_block_reason"


@pytest.mark.parametrize(
    ("days", "business", "expected"),
    [
        (BlockDays.EVERYDAY, True, True),
        (BlockDays.EVERYDAY, False, True),
        (BlockDays.WEEKDAY, True, True),
        (BlockDays.WEEKDAY, False, False),
        (BlockDays.WEEKEND_HOLIDAY, False, True),
        (BlockDays.WEEKEND_HOLIDAY, True, False),
    ],
)
def test_block_applies_by_days(days: BlockDays, business: bool, expected: bool) -> None:
    b = block(*NOV, 9, 18, days=days)
    assert b.applies_on(date(2026, 11, 2), is_business_day=business) is expected
    assert not b.applies_on(date(2026, 12, 1), is_business_day=business)  # 기간 밖


def test_holiday_name() -> None:
    assert MentoringHoliday(holiday_date=date(2026, 11, 20), name=" 휴무 ").name == "휴무"
    with pytest.raises(BusinessRuleViolation):
        MentoringHoliday(holiday_date=date(2026, 11, 20), name=" ")
