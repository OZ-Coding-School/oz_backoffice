"""히스토리 확인 규칙 (AT-12a, decisions T54 ④·T56)."""

import uuid
from datetime import date, datetime, timedelta

import pytest

from app.contexts.attendance.domain.enums import BreakKind, CheckResult, CheckStatus, HistoryType
from app.contexts.attendance.domain.history_check import (
    HistoryRecord,
    check,
    daily_break_exceeded,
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


def test_check_marks_no_correction_with_memo() -> None:
    record = history(HistoryType.ZEP_LATE_ENTRY)
    done, changed = check(
        record, memo="  사정 확인  ", counted_as_break=None, actor_id=ACTOR, now=NOW
    )
    assert (done.check_status, done.check_result) == (CheckStatus.DONE, CheckResult.NO_CORRECTION)
    assert (done.checked_by, done.checked_at, done.memo) == (ACTOR, NOW, "사정 확인")
    assert changed is None


def test_check_again_overwrites_last_checker_and_memo() -> None:
    first, _ = check(history(), memo="처음", counted_as_break=None, actor_id=ACTOR, now=NOW)
    other = uuid.uuid4()
    later = NOW + timedelta(hours=1)
    again, _ = check(first, memo="다시", counted_as_break=None, actor_id=other, now=later)
    assert (again.checked_by, again.checked_at, again.memo) == (other, later, "다시")


@pytest.mark.parametrize("memo", ["", "   "])
def test_memo_is_required(memo: str) -> None:
    with pytest.raises(BusinessRuleViolation) as e:
        check(history(), memo=memo, counted_as_break=None, actor_id=ACTOR, now=NOW)
    assert e.value.code == "attendance_memo_required"


def test_reference_history_is_not_checkable() -> None:
    with pytest.raises(BusinessRuleViolation) as e:
        check(
            history(needs_check=False), memo="확인", counted_as_break=None, actor_id=ACTOR, now=NOW
        )
    assert e.value.code == "attendance_history_not_checkable"


def test_history_in_correction_cannot_be_checked() -> None:
    record = history(check_status=CheckStatus.DONE, check_result=CheckResult.CORRECTION_REQUESTED)
    with pytest.raises(ConflictError) as e:
        check(record, memo="확인", counted_as_break=None, actor_id=ACTOR, now=NOW)
    assert e.value.code == "attendance_history_in_correction"


def test_memo_length_limit() -> None:
    check(history(), memo="가" * 1000, counted_as_break=None, actor_id=ACTOR, now=NOW)
    with pytest.raises(BusinessRuleViolation) as e:
        check(history(), memo="가" * 1001, counted_as_break=None, actor_id=ACTOR, now=NOW)
    assert e.value.code == "attendance_memo_too_long"


def test_break_treatment_on_reentry_exit_interval() -> None:
    row = interval(kst(11), 15, BreakKind.ZEP_EXIT)
    done, changed = check(
        history(row=row), memo="확인", counted_as_break=True, actor_id=ACTOR, now=NOW
    )
    assert changed is True
    assert done.interval is not None
    assert done.interval.counted_as_break
    same, unchanged = check(done, memo="확인", counted_as_break=True, actor_id=ACTOR, now=NOW)
    assert unchanged is None
    _, off = check(same, memo="확인", counted_as_break=False, actor_id=ACTOR, now=NOW)
    assert off is False


@pytest.mark.parametrize(
    "record",
    [
        history(HistoryType.REENTRY),  # 퇴실 구간 없는 재입실
        history(HistoryType.EARLY_EXIT, row=interval(kst(18), 10, BreakKind.ZEP_EXIT)),
        history(HistoryType.BREAK_OVER_LIMIT, row=interval(kst(11), 25)),
    ],
)
def test_break_treatment_only_for_reentry_with_exit(record: HistoryRecord) -> None:
    with pytest.raises(BusinessRuleViolation) as e:
        check(record, memo="확인", counted_as_break=True, actor_id=ACTOR, now=NOW)
    assert e.value.code == "attendance_break_treatment_not_allowed"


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
