"""휴가 신청 규칙 (VA-1·VA-2, decisions V4·V5·V7·V13)."""

import uuid
from datetime import UTC, date, datetime

import pytest

from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.attendance.domain.vacation import (
    REASON_MAX_LENGTH,
    SelectableState,
    UnitPeriod,
    VacationDay,
    VacationDayStatus,
    VacationRequest,
    VacationStatus,
    VacationWindow,
    available_now,
    check_new_request,
    clean_reason,
    earned_on,
    next_earn_date,
    training_days,
    unit_periods,
    vacation_balance,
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
NOW = datetime(2026, 7, 16, 1, 0, tzinfo=UTC)
TODAY = date(2026, 7, 16)
USER = uuid.uuid4()


def _request(
    start: date,
    end: date,
    status: VacationStatus = VacationStatus.APPROVED,
    *,
    hrd_processed: bool = False,
) -> VacationRequest:
    return VacationRequest(
        id=uuid.uuid4(),
        cohort_id=COHORT,
        student_id=STUDENT,
        applicant_id=USER,
        status=status,
        start_date=start,
        end_date=end,
        reason=None,
        signature_image_key="sig",
        hrd_processed_at=NOW if hrd_processed else None,
        days=[
            VacationDay(
                day=d,
                status=VacationDayStatus.ACTIVE
                if status in (VacationStatus.PENDING, VacationStatus.APPROVED)
                else VacationDayStatus(status.value),
            )
            for d in training_days(start, end, SETTINGS, set())
        ],
    )


def _check(start: date, end: date, existing: list[VacationRequest] | None = None) -> list[date]:
    return check_new_request(
        window=WINDOW,
        start=start,
        end=end,
        settings=SETTINGS,
        public_holidays=set(),
        existing=existing or [],
    )


def _error_code(start: date, end: date, existing: list[VacationRequest] | None = None) -> str:
    with pytest.raises((BusinessRuleViolation, ConflictError)) as error:
        _check(start, end, existing)
    return error.value.code


def test_check_uses_earned_vacation_across_period_boundary() -> None:
    # 7/16 기준 생긴 휴가 2개(6/14·7/14에 끝난 단위기간). 7/16(목)~7/17(금) 이틀 가능
    assert _check(date(2026, 7, 16), date(2026, 7, 17)) == [date(2026, 7, 16), date(2026, 7, 17)]
    # 셋째 날이 모자란다
    assert _error_code(date(2026, 7, 16), date(2026, 7, 20)) == "vacation_not_earned"


def test_check_cannot_use_in_advance() -> None:
    used = [
        _request(date(2026, 6, 15), date(2026, 6, 15)),
        _request(date(2026, 7, 15), date(2026, 7, 15)),
    ]
    # 휴가 2개를 다 썼다. 8/14(금)에는 아직 셋째가 없고, 8/17(월)에는 생긴다
    assert _error_code(date(2026, 8, 14), date(2026, 8, 14), used) == "vacation_not_earned"
    assert _check(date(2026, 8, 17), date(2026, 8, 17), used) == [date(2026, 8, 17)]


def test_check_earlier_day_must_not_break_later_vacation() -> None:
    # 8/17·8/18에 휴가 3개 중 2개를 이미 썼다(8/17 기준 생긴 휴가 3개)
    later = [_request(date(2026, 8, 17), date(2026, 8, 18), VacationStatus.PENDING)]
    assert _check(date(2026, 7, 16), date(2026, 7, 16), later) == [date(2026, 7, 16)]
    # 7/16·7/17을 더 쓰면 8/18까지 4개가 되어 모자란다
    assert _error_code(date(2026, 7, 16), date(2026, 7, 17), later) == "vacation_not_earned"


def test_check_counts_pending_but_not_canceled_or_rejected() -> None:
    pending = [_request(date(2026, 7, 20), date(2026, 7, 21), VacationStatus.PENDING)]
    assert _error_code(date(2026, 7, 16), date(2026, 7, 16), pending) == "vacation_not_earned"
    gone = [
        _request(date(2026, 7, 20), date(2026, 7, 21), VacationStatus.CANCELED),
        _request(date(2026, 7, 16), date(2026, 7, 17), VacationStatus.REJECTED),
    ]
    assert _check(date(2026, 7, 16), date(2026, 7, 17), gone) == [
        date(2026, 7, 16),
        date(2026, 7, 17),
    ]


def test_check_overlap_is_per_training_day() -> None:
    active = [_request(date(2026, 7, 20), date(2026, 7, 20), VacationStatus.PENDING)]
    assert _error_code(date(2026, 7, 20), date(2026, 7, 20), active) == "vacation_overlap"
    assert _error_code(date(2026, 7, 17), date(2026, 7, 20), active) == "vacation_overlap"
    # 7/17(금)~7/19(일)은 훈련일 7/17만 쓰므로 겹치지 않는다
    assert _check(date(2026, 7, 17), date(2026, 7, 19), active) == [date(2026, 7, 17)]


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


def _cancel_code(request: VacationRequest, days: list[date]) -> str:
    with pytest.raises(BusinessRuleViolation) as error:
        request.cancel_days(days, by=USER, now=NOW, today=TODAY)
    return error.value.code


def test_cancel_some_days_keeps_request_and_frees_date() -> None:
    request = _request(date(2026, 7, 16), date(2026, 7, 17), VacationStatus.PENDING)
    cancellation = request.cancel_days([date(2026, 7, 17)], by=USER, now=NOW, today=TODAY)
    assert request.status is VacationStatus.PENDING
    assert request.active_days == [date(2026, 7, 16)]
    assert not cancellation.requires_hrd
    assert request.charged_days() == [date(2026, 7, 16)]  # 바로 돌아온다
    assert _check(date(2026, 7, 17), date(2026, 7, 17), [request]) == [date(2026, 7, 17)]


def test_cancel_all_days_marks_request_canceled() -> None:
    request = _request(date(2026, 7, 16), date(2026, 7, 17))
    request.cancel_days([date(2026, 7, 16), date(2026, 7, 17)], by=USER, now=NOW, today=TODAY)
    assert request.status is VacationStatus.CANCELED
    assert request.canceled_at == NOW
    assert _cancel_code(request, [date(2026, 7, 16)]) == "vacation_not_cancelable"


def test_cancel_after_hrd_processing_waits_for_refund() -> None:
    request = _request(date(2026, 7, 16), date(2026, 7, 17), hrd_processed=True)
    cancellation = request.cancel_days([date(2026, 7, 17)], by=USER, now=NOW, today=TODAY)
    assert cancellation.requires_hrd
    assert cancellation.refund_pending
    assert request.refund_pending_days() == [date(2026, 7, 17)]
    assert request.charged_days() == [date(2026, 7, 16), date(2026, 7, 17)]
    # 날짜는 비지만 휴가 수는 아직 돌아오지 않았다 (생긴 휴가 2개)
    assert _error_code(date(2026, 7, 17), date(2026, 7, 17), [request]) == "vacation_not_earned"
    cancellation.hrd_processed_at = NOW
    assert request.charged_days() == [date(2026, 7, 16)]
    assert _check(date(2026, 7, 17), date(2026, 7, 17), [request]) == [date(2026, 7, 17)]


def test_cancel_approved_before_hrd_processing_refunds_now() -> None:
    request = _request(date(2026, 7, 16), date(2026, 7, 17))
    assert not request.cancel_days([date(2026, 7, 16)], by=USER, now=NOW, today=TODAY).requires_hrd


def test_cancel_rules() -> None:
    request = _request(date(2026, 7, 15), date(2026, 7, 17), VacationStatus.PENDING)
    assert _cancel_code(request, []) == "vacation_cancel_empty"
    assert _cancel_code(request, [date(2026, 7, 15)]) == "vacation_cancel_too_late"  # 어제
    assert _cancel_code(request, [date(2026, 7, 18)]) == "vacation_day_not_active"  # 토요일
    request.cancel_days([date(2026, 7, 16)], by=USER, now=NOW, today=TODAY)  # 당일은 된다
    assert _cancel_code(request, [date(2026, 7, 16)]) == "vacation_day_not_active"
    rejected = _request(date(2026, 7, 16), date(2026, 7, 16), VacationStatus.REJECTED)
    assert _cancel_code(rejected, [date(2026, 7, 16)]) == "vacation_not_cancelable"


def test_balance() -> None:
    window = VacationWindow(
        opening=date(2026, 5, 15), closing=date(2026, 8, 20), today=date(2026, 7, 16)
    )
    processed = _request(date(2026, 7, 20), date(2026, 7, 20), hrd_processed=True)
    processed.cancel_days([date(2026, 7, 20)], by=USER, now=NOW, today=TODAY)  # 반납 대기
    existing = [
        _request(date(2026, 7, 17), date(2026, 7, 17), VacationStatus.PENDING),
        processed,
    ]
    balance = vacation_balance(
        window=window, settings=SETTINGS, public_holidays=set(), existing=existing
    )
    # 단위기간 5/15~6/14, 6/15~7/14, 7/15~8/14, 8/15~8/20 → 과정 전체 휴가 3개
    assert [p.number for p in balance.periods] == [1, 2, 3, 4]
    assert (balance.total_count, balance.earned_count) == (3, 2)
    assert (balance.used_count, balance.pending_count, balance.refund_pending_count) == (1, 1, 1)
    assert balance.remaining_count == 1
    # 사용 = 승인 0 + 반납 대기 1, 미사용 = 생긴 2 − 사용 중 1 − 반납 대기 1 (V20)
    assert (balance.approved_count, balance.unused_count) == (1, 0)
    assert balance.next_earn_date == date(2026, 8, 15)  # 7/15~8/14 단위기간이 끝난 다음 날
    states = {s.day: s.state for s in balance.selectable_days}
    assert balance.selectable_days[0].day == date(2026, 7, 15)  # 어제부터
    assert states[date(2026, 7, 17)] is SelectableState.OCCUPIED
    assert states[date(2026, 7, 16)] is SelectableState.NOT_EARNED  # 7/17·7/20까지 2개
    assert states[date(2026, 7, 20)] is SelectableState.NOT_EARNED  # 반납 대기로 막힘
    assert states[date(2026, 8, 17)] is SelectableState.AVAILABLE
    assert date(2026, 7, 18) not in states  # 훈련일만


def test_next_earn_date() -> None:
    periods = unit_periods(date(2026, 5, 15), date(2026, 8, 20))
    assert next_earn_date(periods, date(2026, 5, 1)) == date(2026, 6, 15)  # 개강 전
    assert next_earn_date(periods, date(2026, 6, 14)) == date(2026, 6, 15)  # 단위기간 끝날
    assert next_earn_date(periods, date(2026, 6, 15)) == date(2026, 7, 15)
    assert next_earn_date(periods, date(2026, 8, 14)) == date(2026, 8, 15)
    # 마지막 단위기간(8/15~8/20)이 끝나며 생기는 휴가는 기수 안에서 쓸 수 없다
    assert next_earn_date(periods, date(2026, 8, 15)) is None
    assert next_earn_date([], date(2026, 8, 15)) is None


def test_balance_approved_and_unused_count() -> None:
    window = VacationWindow(
        opening=date(2026, 5, 15), closing=date(2026, 8, 20), today=date(2026, 8, 16)
    )
    approved = _request(date(2026, 8, 17), date(2026, 8, 17), VacationStatus.APPROVED)
    balance = vacation_balance(
        window=window, settings=SETTINGS, public_holidays=set(), existing=[approved]
    )
    assert (balance.approved_count, balance.pending_count, balance.unused_count) == (1, 0, 2)
    assert balance.next_earn_date is None


def test_available_now_counts_pending_and_refund_waiting() -> None:
    # 7/16 기준 생긴 휴가 2개
    assert available_now(window=WINDOW, existing=[]) == 2
    processed = _request(date(2026, 7, 20), date(2026, 7, 20), hrd_processed=True)
    processed.cancel_days([date(2026, 7, 20)], by=USER, now=NOW, today=TODAY)  # 반납 대기
    pending = _request(date(2026, 7, 17), date(2026, 7, 17), VacationStatus.PENDING)
    rejected = _request(date(2026, 7, 21), date(2026, 7, 21), VacationStatus.REJECTED)
    assert available_now(window=WINDOW, existing=[pending, processed, rejected]) == 0
    # 미리 쓴 휴가가 있어도 0 아래로 내려가지 않는다
    extra = _request(date(2026, 7, 22), date(2026, 7, 22))
    assert available_now(window=WINDOW, existing=[pending, processed, extra]) == 0


STAFF = uuid.uuid4()


def _code(action: object) -> str:
    assert callable(action)
    with pytest.raises((BusinessRuleViolation, ConflictError)) as error:
        action()
    return error.value.code


def test_approve_keeps_canceled_days_out() -> None:
    request = _request(date(2026, 7, 16), date(2026, 7, 17), VacationStatus.PENDING)
    request.cancel_days([date(2026, 7, 17)], by=USER, now=NOW, today=TODAY)
    request.approve(by=STAFF, now=NOW)
    assert (request.status, request.decided_by, request.decided_at) == (
        VacationStatus.APPROVED,
        STAFF,
        NOW,
    )
    assert request.active_days == [date(2026, 7, 16)]
    assert request.hrd_pending
    assert _code(lambda: request.approve(by=STAFF, now=NOW)) == "vacation_not_pending"
    assert _code(lambda: request.reject(by=STAFF, now=NOW, reason="x")) == "vacation_not_pending"


def test_reject_needs_reason_and_rejects_active_days() -> None:
    request = _request(date(2026, 7, 16), date(2026, 7, 17), VacationStatus.PENDING)
    request.cancel_days([date(2026, 7, 17)], by=USER, now=NOW, today=TODAY)
    assert (
        _code(lambda: request.reject(by=STAFF, now=NOW, reason="  "))
        == "vacation_reject_reason_required"
    )
    assert (
        _code(lambda: request.reject(by=STAFF, now=NOW, reason="가" * 301))
        == "vacation_reject_reason_too_long"
    )
    request.reject(by=STAFF, now=NOW, reason=" 날짜 확인 ")
    assert (request.status, request.reject_reason) == (VacationStatus.REJECTED, "날짜 확인")
    assert [d.status for d in request.days] == [
        VacationDayStatus.REJECTED,
        VacationDayStatus.CANCELED,  # 이미 취소한 날은 그대로
    ]
    assert request.charged_days() == []


def test_mark_hrd_processed_once_on_approved() -> None:
    pending = _request(date(2026, 7, 16), date(2026, 7, 16), VacationStatus.PENDING)
    assert _code(lambda: pending.mark_hrd_processed(by=STAFF, now=NOW)) == "vacation_not_approved"
    approved = _request(date(2026, 7, 16), date(2026, 7, 16))
    approved.mark_hrd_processed(by=STAFF, now=NOW)
    assert (approved.hrd_processed_at, approved.hrd_processed_by) == (NOW, STAFF)
    assert not approved.hrd_pending
    assert (
        _code(lambda: approved.mark_hrd_processed(by=STAFF, now=NOW))
        == "vacation_hrd_already_processed"
    )


def test_cancellation_hrd_processing_refunds() -> None:
    request = _request(date(2026, 7, 16), date(2026, 7, 17), hrd_processed=True)
    refund = request.cancel_days([date(2026, 7, 16)], by=USER, now=NOW, today=TODAY)
    assert request.hrd_pending
    refund.mark_hrd_processed(by=STAFF, now=NOW)
    assert not request.hrd_pending
    assert request.charged_days() == [date(2026, 7, 17)]
    assert (
        _code(lambda: refund.mark_hrd_processed(by=STAFF, now=NOW))
        == "vacation_hrd_already_processed"
    )
    pending = _request(date(2026, 7, 16), date(2026, 7, 16), VacationStatus.PENDING)
    free = pending.cancel_days([date(2026, 7, 16)], by=USER, now=NOW, today=TODAY)
    assert (
        _code(lambda: free.mark_hrd_processed(by=STAFF, now=NOW)) == "vacation_cancellation_no_hrd"
    )
    assert pending.cancellation(free.id) is free


def test_staff_cancel_needs_reason() -> None:
    request = _request(date(2026, 7, 16), date(2026, 7, 17))
    assert (
        _code(
            lambda: request.cancel_days(
                [date(2026, 7, 16)], by=STAFF, now=NOW, today=TODAY, by_staff=True
            )
        )
        == "vacation_cancel_reason_required"
    )
    cancellation = request.cancel_days(
        [date(2026, 7, 16)],
        by=STAFF,
        now=NOW,
        today=TODAY,
        by_staff=True,
        staff_reason=" 전화로 요청 ",
    )
    assert (cancellation.reason, cancellation.canceled_by) == ("전화로 요청", STAFF)
    # 수강생 취소는 사유를 받지 않는다
    assert request.cancel_days([date(2026, 7, 17)], by=USER, now=NOW, today=TODAY).reason is None
