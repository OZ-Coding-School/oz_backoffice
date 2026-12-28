"""휴가 신청 규칙 (VA-1, decisions V4·V5·V7·V12)."""

import uuid
from datetime import date

import pytest

from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.attendance.domain.vacation import (
    REASON_MAX_LENGTH,
    UnitPeriod,
    VacationRequest,
    VacationStatus,
    VacationWindow,
    check_new_request,
    clean_reason,
    earned_on,
    training_days,
    unit_periods,
)
from app.shared.errors import BusinessRuleViolation, ConflictError

pytestmark = pytest.mark.unit

COHORT, STUDENT = uuid.uuid4(), uuid.uuid4()
SETTINGS = AttendanceSettings(cohort_id=COHORT)  # 기본값: 월~금, 휴강일 없음 (V12)


def _spans(opening: date, closing: date) -> list[tuple[date, date]]:
    return [(p.start, p.end) for p in unit_periods(opening, closing)]


def test_unit_periods_same_day_next_month() -> None:
    assert _spans(date(2026, 5, 15), date(2026, 7, 20)) == [
        (date(2026, 5, 15), date(2026, 6, 14)),
        (date(2026, 6, 15), date(2026, 7, 14)),
        (date(2026, 7, 15), date(2026, 7, 20)),  # 남은 1개월 미만도 하나
    ]


def test_unit_periods_first_of_month() -> None:
    assert _spans(date(2026, 1, 1), date(2026, 3, 31)) == [
        (date(2026, 1, 1), date(2026, 1, 31)),
        (date(2026, 2, 1), date(2026, 2, 28)),
        (date(2026, 3, 1), date(2026, 3, 31)),
    ]


@pytest.mark.parametrize(
    ("year", "feb_end"), [(2026, date(2026, 2, 28)), (2028, date(2028, 2, 29))]
)
def test_unit_periods_missing_day_uses_month_end(year: int, feb_end: date) -> None:
    assert _spans(date(year, 1, 31), date(year, 6, 30))[:4] == [
        (date(year, 1, 31), feb_end),
        (date(year, 3, 1), date(year, 3, 30)),
        (date(year, 3, 31), date(year, 4, 30)),  # 4월 31일이 없어 4월 말일
        (date(year, 5, 1), date(year, 5, 30)),
    ]


def test_unit_periods_30th_opening() -> None:
    assert _spans(date(2026, 1, 30), date(2026, 3, 31))[:2] == [
        (date(2026, 1, 30), date(2026, 2, 28)),
        (date(2026, 3, 1), date(2026, 3, 29)),
    ]


def test_unit_periods_closing_on_period_end_and_empty() -> None:
    assert _spans(date(2026, 5, 15), date(2026, 6, 14)) == [(date(2026, 5, 15), date(2026, 6, 14))]
    assert unit_periods(date(2026, 5, 15), date(2026, 5, 14)) == []


def test_earned_on_counts_periods_ended_before_day() -> None:
    periods = [
        UnitPeriod(1, date(2026, 5, 15), date(2026, 6, 14)),
        UnitPeriod(2, date(2026, 6, 15), date(2026, 7, 14)),
    ]
    assert earned_on(periods, date(2026, 6, 14)) == 0  # 첫 단위기간에는 없음
    assert earned_on(periods, date(2026, 6, 15)) == 1
    assert earned_on(periods, date(2026, 7, 15)) == 2


def test_training_days_skip_weekend_holiday_and_closed_day() -> None:
    settings = AttendanceSettings(cohort_id=COHORT, closed_days=(date(2026, 6, 17),))
    days = training_days(date(2026, 6, 13), date(2026, 6, 19), settings, {date(2026, 6, 16)})
    assert days == [date(2026, 6, 15), date(2026, 6, 18), date(2026, 6, 19)]


def test_clean_reason() -> None:
    assert clean_reason("  ") is None
    assert clean_reason(None) is None
    assert clean_reason(" 병원 ") == "병원"
    assert clean_reason("가" * REASON_MAX_LENGTH) == "가" * REASON_MAX_LENGTH
    with pytest.raises(BusinessRuleViolation) as error:
        clean_reason("가" * (REASON_MAX_LENGTH + 1))
    assert error.value.code == "vacation_reason_too_long"


# 5/15(금) 개강, 단위기간 5/15~6/14, 6/15~7/14, 7/15~8/14 …
WINDOW = VacationWindow(
    opening=date(2026, 5, 15), closing=date(2026, 10, 30), today=date(2026, 7, 16)
)


def _request(
    start: date, end: date, status: VacationStatus = VacationStatus.APPROVED
) -> VacationRequest:
    return VacationRequest(
        id=uuid.uuid4(),
        cohort_id=COHORT,
        student_id=STUDENT,
        applicant_id=uuid.uuid4(),
        status=status,
        start_date=start,
        end_date=end,
        reason=None,
        signature_image_key="sig",
    )


def _check(start: date, end: date, active: list[VacationRequest] | None = None) -> list[date]:
    return check_new_request(
        window=WINDOW,
        start=start,
        end=end,
        settings=SETTINGS,
        public_holidays=set(),
        active_requests=active or [],
    )


def _error_code(start: date, end: date, active: list[VacationRequest] | None = None) -> str:
    with pytest.raises((BusinessRuleViolation, ConflictError)) as error:
        _check(start, end, active)
    return error.value.code


def test_check_uses_earned_vacation_across_period_boundary() -> None:
    # 7/16 기준 생긴 휴가 2개(6/14·7/14에 끝난 단위기간). 7/16(목)~7/17(금) 이틀 가능
    assert _check(date(2026, 7, 16), date(2026, 7, 17)) == [date(2026, 7, 16), date(2026, 7, 17)]
    # 이미 하나를 썼으면 셋째 날이 모자란다
    assert _error_code(date(2026, 7, 16), date(2026, 7, 20)) == "vacation_not_earned"


def test_check_cannot_use_in_advance() -> None:
    used = [
        _request(date(2026, 6, 15), date(2026, 6, 15)),
        _request(date(2026, 7, 15), date(2026, 7, 15)),
    ]
    # 휴가 2개를 다 썼다. 8/14(금)에는 아직 셋째가 없고, 8/17(월)에는 생긴다
    assert _error_code(date(2026, 8, 14), date(2026, 8, 14), used) == "vacation_not_earned"
    assert _check(date(2026, 8, 17), date(2026, 8, 17), used) == [date(2026, 8, 17)]


def test_check_counts_pending_but_not_canceled_or_rejected() -> None:
    pending = [_request(date(2026, 7, 20), date(2026, 7, 21), VacationStatus.PENDING)]
    assert _error_code(date(2026, 7, 22), date(2026, 7, 22), pending) == "vacation_not_earned"
    gone = [
        _request(date(2026, 7, 20), date(2026, 7, 21), VacationStatus.CANCELED),
        _request(date(2026, 7, 16), date(2026, 7, 17), VacationStatus.REJECTED),
    ]
    assert _check(date(2026, 7, 16), date(2026, 7, 17), gone) == [
        date(2026, 7, 16),
        date(2026, 7, 17),
    ]


def test_check_overlap_with_active_request() -> None:
    active = [_request(date(2026, 7, 17), date(2026, 7, 20), VacationStatus.PENDING)]
    assert _error_code(date(2026, 7, 20), date(2026, 7, 20), active) == "vacation_overlap"
    assert _error_code(date(2026, 7, 16), date(2026, 7, 17), active) == "vacation_overlap"
    assert _check(date(2026, 7, 16), date(2026, 7, 16), active) == [date(2026, 7, 16)]


def test_check_dates() -> None:
    assert _error_code(date(2026, 7, 17), date(2026, 7, 16)) == "vacation_range_invalid"
    assert _error_code(date(2026, 7, 14), date(2026, 7, 15)) == "vacation_start_too_early"
    assert _check(date(2026, 7, 15), date(2026, 7, 15)) == [date(2026, 7, 15)]  # 어제는 된다
    assert _error_code(date(2026, 10, 30), date(2026, 11, 2)) == "vacation_after_cohort_end"
    assert _error_code(date(2026, 7, 18), date(2026, 7, 19)) == "vacation_no_training_day"


def test_first_selectable_not_before_opening() -> None:
    window = VacationWindow(
        opening=date(2026, 5, 15), closing=date(2026, 10, 30), today=date(2026, 5, 15)
    )
    assert window.first_selectable == date(2026, 5, 15)
    assert WINDOW.first_selectable == date(2026, 7, 15)
