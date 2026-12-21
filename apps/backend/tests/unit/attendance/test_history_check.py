"""히스토리 확인 규칙 (AT-12a·AT-13c-1, decisions T54 ④·T56·T60·T61)."""

import dataclasses
import uuid
from datetime import date, datetime, timedelta

import pytest

from app.contexts.attendance.domain.enums import (
    BreakKind,
    CheckAction,
    CheckResult,
    CheckStatus,
    HistoryType,
)
from app.contexts.attendance.domain.history_check import (
    CheckPlan,
    HistoryRecord,
    check,
    daily_break_exceeded,
    renumber,
)
from app.contexts.attendance.domain.schedule import DaySchedule
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.attendance.domain.state import IntervalRow
from app.shared.errors import BusinessRuleViolation, ConflictError
from app.shared.time import KST

pytestmark = pytest.mark.unit

DAY = date(2026, 12, 10)  # 기본 10:00~18:50 · 점심 11:50~12:50, 하루 휴식 80분
SCHEDULE = DaySchedule.of(AttendanceSettings(cohort_id=uuid.uuid4()), DAY)
ACTOR = uuid.uuid4()
NOW = datetime(2026, 12, 11, 9, 0, tzinfo=KST)


def kst(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, 10, hour, minute, tzinfo=KST)


def interval(
    start: datetime,
    minutes: int,
    kind: BreakKind = BreakKind.CAMERA_OFF,
    *,
    counted: bool = False,
    open_: bool = False,
) -> IntervalRow:
    return IntervalRow(
        id=uuid.uuid4(),
        kind=kind,
        started_at=start,
        start=None,
        ended_at=None if open_ else start + timedelta(minutes=minutes),
        minutes=minutes,
        counted_as_break=counted,
    )


def history(
    type_: HistoryType = HistoryType.REENTRY,
    *,
    needs_check: bool = True,
    row: IntervalRow | None = None,
    **values: object,
) -> HistoryRecord:
    base: dict[str, object] = {
        "id": uuid.uuid4(),
        "cohort_id": uuid.uuid4(),
        "student_id": uuid.uuid4(),
        "attend_date": DAY,
        "type": type_,
        "occurred_at": kst(11),
        "interval": row,
        "needs_check": needs_check,
        "check_status": CheckStatus.PENDING if needs_check else None,
    }
    return HistoryRecord(**(base | values))  # type: ignore[arg-type]  # 테스트용 키워드


def _check(
    record: HistoryRecord,
    memo: str = "확인",
    *,
    action: CheckAction = CheckAction.NO_ACTION,
    warning: bool = False,
    actor: uuid.UUID = ACTOR,
    now: datetime = NOW,
) -> CheckPlan:
    return check(record, memo=memo, action=action, warning=warning, actor_id=actor, now=now)


def test_check_marks_no_correction_with_memo() -> None:
    plan = _check(history(HistoryType.ZEP_LATE_ENTRY), "  사정 확인  ")
    done = plan.record
    assert (done.check_status, done.check_result) == (CheckStatus.DONE, CheckResult.NO_CORRECTION)
    assert (done.checked_by, done.checked_at, done.memo) == (ACTOR, NOW, "사정 확인")
    assert (plan.counted_as_break, plan.warn) == (None, None)


def test_check_again_overwrites_last_checker_and_memo() -> None:
    first = _check(history(HistoryType.ZEP_LATE_ENTRY), "처음").record
    other = uuid.uuid4()
    later = NOW + timedelta(hours=1)
    again = _check(first, "다시", actor=other, now=later).record
    assert (again.checked_by, again.checked_at, again.memo) == (other, later, "다시")


@pytest.mark.parametrize("memo", ["", "   "])
def test_memo_is_required(memo: str) -> None:
    with pytest.raises(BusinessRuleViolation) as e:
        _check(history(HistoryType.ZEP_LATE_ENTRY), memo)
    assert e.value.code == "attendance_memo_required"


def test_reference_history_is_not_checkable() -> None:
    with pytest.raises(BusinessRuleViolation) as e:
        _check(history(needs_check=False))
    assert e.value.code == "attendance_history_not_checkable"


def test_history_in_correction_cannot_be_checked() -> None:
    record = history(check_status=CheckStatus.DONE, check_result=CheckResult.CORRECTION_REQUESTED)
    with pytest.raises(ConflictError) as e:
        _check(record)
    assert e.value.code == "attendance_history_in_correction"


def test_history_followed_by_early_exit_cannot_be_checked() -> None:
    record = history(
        HistoryType.EXIT_OVER_LIMIT,
        row=interval(kst(17), 110, BreakKind.ZEP_EXIT),
        check_status=CheckStatus.DONE,
        check_result=CheckResult.EARLY_EXIT_FOLLOWED,
        checked_at=NOW,
    )
    with pytest.raises(ConflictError) as e:
        _check(record, action=CheckAction.BREAK)
    assert e.value.code == "attendance_history_followed"


def test_memo_length_limit() -> None:
    _check(history(HistoryType.ZEP_LATE_ENTRY), "가" * 1000)
    with pytest.raises(BusinessRuleViolation) as e:
        _check(history(HistoryType.ZEP_LATE_ENTRY), "가" * 1001)
    assert e.value.code == "attendance_memo_too_long"


# ---------------------------------------------------------------- ZEP 퇴실 구간 처리 (T61 ④)
def exit_over(row: IntervalRow | None = None) -> HistoryRecord:
    return history(
        HistoryType.EXIT_OVER_LIMIT, row=row or interval(kst(11), 30, BreakKind.ZEP_EXIT)
    )


@pytest.mark.parametrize(
    ("action", "warning", "counted", "warn", "result"),
    [
        (CheckAction.BREAK, False, True, None, CheckResult.BREAK_TREATED),
        (CheckAction.BREAK, True, True, True, CheckResult.BREAK_TREATED),
        (CheckAction.NO_ACTION, False, None, None, CheckResult.NO_CORRECTION),
    ],
)
def test_exit_actions_from_fresh(
    action: CheckAction,
    warning: bool,
    counted: bool | None,
    warn: bool | None,
    result: CheckResult,
) -> None:
    plan = _check(exit_over(), action=action, warning=warning)
    assert (plan.counted_as_break, plan.warn) == (counted, warn)
    assert plan.record.check_result is result


def test_exit_action_rechoose_cancels_or_adds_warning() -> None:
    warned = dataclasses.replace(
        interval(kst(11), 30, BreakKind.ZEP_EXIT, counted=True), over_limit_seq=1
    )
    plan = _check(exit_over(warned), action=CheckAction.BREAK)
    assert (plan.counted_as_break, plan.warn) == (None, False)
    assert plan.record.interval is not None
    assert plan.record.interval.warning_canceled
    assert plan.record.interval.over_limit_seq is None
    off = _check(exit_over(warned))  # 조치 없음 = 휴식에 넣지 않음
    assert (off.counted_as_break, off.warn) == (False, False)
    again = _check(exit_over(warned), action=CheckAction.BREAK, warning=True)
    assert (again.counted_as_break, again.warn) == (None, None)


def test_exit_cannot_cancel_warning() -> None:
    with pytest.raises(BusinessRuleViolation) as e:
        _check(exit_over(), action=CheckAction.CANCEL_WARNING)
    assert e.value.code == "attendance_check_action_not_allowed"


def test_exit_break_waits_for_return() -> None:
    open_row = interval(kst(11), 30, BreakKind.ZEP_EXIT, open_=True)
    plan = _check(exit_over(open_row))  # 돌아오기 전에는 조치 없음만
    assert (plan.counted_as_break, plan.warn) == (None, None)
    with pytest.raises(BusinessRuleViolation) as e:
        _check(exit_over(open_row), action=CheckAction.BREAK)
    assert e.value.code == "attendance_break_treatment_open"


def test_legacy_reentry_with_exit_can_break() -> None:
    row = interval(kst(11), 15, BreakKind.ZEP_EXIT)
    plan = _check(history(HistoryType.REENTRY, row=row), action=CheckAction.BREAK)
    assert plan.counted_as_break is True
    assert _check(history(HistoryType.REENTRY, row=row)).counted_as_break is None


@pytest.mark.parametrize(
    "record",
    [
        history(HistoryType.REENTRY),  # 퇴실 구간 없는 재입실
        history(HistoryType.EARLY_EXIT, row=interval(kst(18), 10, BreakKind.ZEP_EXIT)),
        history(HistoryType.BREAK_OVER_LIMIT, row=interval(kst(11), 25)),
    ],
)
def test_break_only_for_exit_checks(record: HistoryRecord) -> None:
    with pytest.raises(BusinessRuleViolation) as e:
        _check(record, action=CheckAction.BREAK)
    assert e.value.code == "attendance_break_treatment_not_allowed"


@pytest.mark.parametrize("action", [CheckAction.NO_ACTION, CheckAction.CANCEL_WARNING])
def test_warning_flag_only_with_break(action: CheckAction) -> None:
    row = dataclasses.replace(interval(kst(11), 25), over_limit_seq=1)
    with pytest.raises(BusinessRuleViolation) as e:
        _check(history(HistoryType.BREAK_OVER_LIMIT, row=row), action=action, warning=True)
    assert e.value.code == "attendance_warning_not_allowed"


# ---------------------------------------------------------------- 경고 유지·취소 (T61 ①·T70)
def over(row: IntervalRow) -> HistoryRecord:
    return history(HistoryType.BREAK_OVER_LIMIT, row=row)


def test_no_action_keeps_and_cancel_warning() -> None:
    row = dataclasses.replace(interval(kst(11), 25), over_limit_seq=1)
    keep = _check(over(row))
    assert keep.warn is None
    assert keep.record.check_result is CheckResult.NO_CORRECTION
    cancel = _check(over(row), action=CheckAction.CANCEL_WARNING)
    assert cancel.warn is False
    assert cancel.record.check_result is CheckResult.WARNING_CANCELED
    assert cancel.record.interval is not None
    assert cancel.record.interval.warning_canceled
    canceled = dataclasses.replace(row, over_limit_seq=None, warning_canceled=True)
    assert _check(over(canceled)).warn is True  # 조치 없음으로 다시 고르면 경고를 되살림


def test_no_action_leaves_unwarnable_exit_interval() -> None:
    away = interval(kst(14), 30, BreakKind.ZEP_EXIT)  # 휴식에 넣지 않은 ZEP 퇴실
    assert _check(over(away)).warn is None
    assert _check(over(away), action=CheckAction.CANCEL_WARNING).warn is None
    rest = dataclasses.replace(away, counted_as_break=True)
    assert _check(over(rest)).warn is True


def test_cancel_warning_only_for_break_over_limit() -> None:
    with pytest.raises(BusinessRuleViolation) as e:
        _check(history(HistoryType.ZEP_LATE_ENTRY), action=CheckAction.CANCEL_WARNING)
    assert e.value.code == "attendance_check_action_not_allowed"


def test_renumber_orders_by_start() -> None:
    a = interval(kst(14), 25)
    b = interval(kst(10, 30), 25, BreakKind.ZEP_EXIT)
    c = interval(kst(16), 25)
    assert renumber([a, b, c]) == {b.id: 1, a.id: 2, c.id: 3}
    assert renumber([]) == {}


# ---------------------------------------------------------------- 하루 총량
def test_daily_total_needs_ready() -> None:
    assert daily_break_exceeded([interval(kst(10, 30), 100)], None, SCHEDULE) is None


def test_daily_total_equal_is_not_exceeded() -> None:
    rows = [interval(kst(10, 30), 60), interval(kst(14), 20, BreakKind.ZEP_EXIT, counted=True)]
    assert daily_break_exceeded(rows, kst(9, 55), SCHEDULE) is None


def test_daily_total_counted_exit_makes_exceeded() -> None:
    exit_row = interval(kst(14), 30, BreakKind.ZEP_EXIT, counted=True)
    rows = [
        interval(kst(10, 30), 60),
        interval(kst(16), 40, BreakKind.ZEP_EXIT),  # 휴식으로 보지 않은 퇴실은 빼고
        interval(kst(17), 10, open_=True),  # 진행 중 구간도 빼고
        exit_row,
    ]
    found = daily_break_exceeded(rows, kst(9, 55), SCHEDULE)
    assert found is not None
    assert (found.type, found.needs_check, found.break_id) == (
        HistoryType.DAILY_BREAK_EXCEEDED,
        True,
        exit_row.id,
    )
    assert found.at == kst(14, 20)  # 60분 + 20분 = 80분에 닿은 시각


def test_daily_total_late_entry_allowance_is_smaller() -> None:
    rows = [interval(kst(15), 50)]
    assert daily_break_exceeded(rows, kst(9, 55), SCHEDULE) is None
    late = daily_break_exceeded(rows, kst(14, 0), SCHEDULE)  # 남은 4시간 50분 → 40분
    assert late is not None
    assert late.at == kst(15, 40)
