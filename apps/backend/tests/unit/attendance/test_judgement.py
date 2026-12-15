"""하루 마감 확인 항목과 최종 출결 (AT-9, decisions T41·T51)."""

import uuid
from datetime import date

import pytest

from app.contexts.attendance.domain.enums import (
    BreakKind,
    FinalAttendance,
    IssueResult,
    IssueStatus,
    IssueType,
)
from app.contexts.attendance.domain.hrd_sync import HrdDayValues
from app.contexts.attendance.domain.judgement import (
    DayFacts,
    FinalReason,
    IssueFact,
    closing_issues,
    final_attendance,
)
from app.contexts.attendance.domain.schedule import DaySchedule
from app.contexts.attendance.domain.settings import AttendanceSettings

pytestmark = pytest.mark.unit

DAY = date(2026, 12, 10)
SCHEDULE = DaySchedule.of(AttendanceSettings(cohort_id=uuid.uuid4()), DAY)

F = FinalAttendance
R = FinalReason
T = IssueType


def hm(hour: int, minute: int = 0) -> int:
    return hour * 60 + minute


def hrd(
    code: str | None = "01",
    *,
    entry: int | None = hm(9, 50),
    exit: int | None = hm(18, 50),
    name: str | None = None,
) -> HrdDayValues:
    return HrdDayValues(entry_minute=entry, exit_minute=exit, status_code=code, status_name=name)


def facts(
    hrd_values: HrdDayValues | None = None,
    *,
    linked: bool = True,
    zep: bool = True,
    camera: bool = True,
) -> DayFacts:
    return DayFacts(linked=linked, hrd=hrd_values or hrd(), zep_entered=zep, camera_on=camera)


def open_(type_: IssueType) -> IssueFact:
    return IssueFact(type_, IssueStatus.OPEN)


def done(type_: IssueType, result: IssueResult, kind: BreakKind | None = None) -> IssueFact:
    return IssueFact(type_, IssueStatus.RESOLVED, result, kind)


# ---------------------------------------------------------------- 하루 마감
def test_closing_issues_normal_day_has_none() -> None:
    assert closing_issues(facts(), SCHEDULE) == []


def test_closing_issues_checkout() -> None:
    assert closing_issues(facts(hrd(exit=None)), SCHEDULE) == [T.NO_CHECKOUT]
    assert closing_issues(facts(hrd(exit=hm(19, 50))), SCHEDULE) == []  # 퇴실 마감 그 시각까지
    assert closing_issues(facts(hrd(exit=hm(19, 51))), SCHEDULE) == [T.LATE_CHECKOUT]


def test_closing_issues_no_participation() -> None:
    assert closing_issues(facts(zep=False, camera=False), SCHEDULE) == [T.NO_PARTICIPATION]
    assert closing_issues(facts(camera=False), SCHEDULE) == [T.NO_PARTICIPATION]


def test_closing_issues_skip_existing_types() -> None:
    found = closing_issues(facts(hrd(exit=None), zep=False), SCHEDULE, {T.NO_CHECKOUT})
    assert found == [T.NO_PARTICIPATION]


@pytest.mark.parametrize(
    "day_facts",
    [
        facts(hrd(exit=None), linked=False, zep=False),  # HRD 미연결
        DayFacts(linked=True, hrd=None, zep_entered=False, camera_on=False),  # HRD 행 없음
        facts(hrd("99", entry=None, exit=None), zep=False),  # 중도탈락
        facts(hrd("02", entry=None, exit=None), zep=False),  # 입실 QR 없음
    ],
)
def test_closing_issues_not_judged(day_facts: DayFacts) -> None:
    assert closing_issues(day_facts, SCHEDULE) == []


# ---------------------------------------------------------------- 최종 출결
@pytest.mark.parametrize(
    ("code", "name", "expected"),
    [
        ("01", None, F.PRESENT),
        ("02", None, F.ABSENT),
        ("03", None, F.LATE),
        ("04", None, F.OUTING),
        ("05", None, F.EARLY_LEAVE),
        (None, "휴가", F.VACATION),
        ("77", None, F.CHECK_REQUIRED),
    ],
)
def test_final_follows_hrd_code(code: str | None, name: str | None, expected: F) -> None:
    result = final_attendance(facts(hrd(code, name=name)), [], SCHEDULE)
    assert result.statuses == (expected,)


def test_final_normal_day_reason() -> None:
    assert final_attendance(facts(), [], SCHEDULE).reasons == (R.HRD_FOLLOWED,)


def test_final_open_issue_is_check_required() -> None:
    issues = [done(T.ZEP_LATE_ENTRY, IssueResult.LATE), open_(T.BREAK_WARNING)]
    result = final_attendance(facts(), issues, SCHEDULE)
    assert result.statuses == (F.CHECK_REQUIRED,)
    assert result.reasons == (R.ZEP_LATE, R.BREAK_OVER_LIMIT)


def test_final_merges_results_and_drops_present() -> None:
    issues = [
        done(T.BREAK_OUTING_REQUIRED, IssueResult.OUTING),
        done(T.EARLY_EXIT, IssueResult.EARLY_LEAVE),
        done(T.DAILY_BREAK_EXCEEDED, IssueResult.OUTING),
        done(T.ZEP_REENTRY, IssueResult.BREAK),
        done(T.ZEP_LATE_ENTRY, IssueResult.NOT_APPLICABLE),
    ]
    result = final_attendance(facts(), issues, SCHEDULE)
    assert result.statuses == (F.OUTING, F.EARLY_LEAVE)


def test_final_only_ignored_results_keep_present() -> None:
    issues = [done(T.BREAK_WARNING, IssueResult.BREAK)]
    assert final_attendance(facts(), issues, SCHEDULE).statuses == (F.PRESENT,)


def test_final_absent_dominates() -> None:
    issues = [done(T.NO_CHECKOUT, IssueResult.ABSENT)]
    result = final_attendance(facts(hrd("03")), issues, SCHEDULE)
    assert result.statuses == (F.ABSENT,)
    assert final_attendance(
        facts(hrd("02")), [done(T.EARLY_EXIT, IssueResult.LATE)], SCHEDULE
    ).statuses == (F.ABSENT,)


def test_final_hrd_late_and_result_merge() -> None:
    issues = [done(T.EARLY_EXIT, IssueResult.EARLY_LEAVE)]
    result = final_attendance(facts(hrd("03", entry=hm(10, 30))), issues, SCHEDULE)
    assert result.statuses == (F.LATE, F.EARLY_LEAVE)
    assert result.reasons == (R.QR_LATE, R.EARLY_EXIT)


def test_final_missing_hrd_row() -> None:
    no_row = DayFacts(linked=True, hrd=None, zep_entered=True, camera_on=True)
    result = final_attendance(no_row, [], SCHEDULE)
    assert result.statuses == (F.CHECK_REQUIRED,)
    assert result.reasons == (R.HRD_MISSING,)
    issues = [done(T.ZEP_LATE_ENTRY, IssueResult.LATE)]
    assert final_attendance(no_row, issues, SCHEDULE).statuses == (F.LATE,)


def test_final_unlinked_student() -> None:
    unlinked = DayFacts(linked=False, hrd=None, zep_entered=True, camera_on=True)
    result = final_attendance(unlinked, [], SCHEDULE)
    assert result.statuses == (F.CHECK_REQUIRED,)
    assert result.reasons == (R.HRD_UNLINKED,)
    issues = [done(T.ZEP_LATE_ENTRY, IssueResult.NOT_APPLICABLE)]
    assert final_attendance(unlinked, issues, SCHEDULE).reasons == (R.HRD_UNLINKED, R.ZEP_LATE)


def test_final_dropped_day_is_not_judged() -> None:
    result = final_attendance(
        facts(hrd("99", entry=None, exit=None)), [open_(T.ZEP_LATE_ENTRY)], SCHEDULE
    )
    assert result.statuses == ()
    assert result.reasons == (R.HRD_DROPPED,)


def test_qr_late_reason_boundary() -> None:
    on_time = final_attendance(facts(hrd(entry=hm(10, 10))), [], SCHEDULE)
    late = final_attendance(facts(hrd("03", entry=hm(10, 11))), [], SCHEDULE)
    assert on_time.reasons == (R.HRD_FOLLOWED,)
    assert late.reasons == (R.QR_LATE,)


@pytest.mark.parametrize(
    ("issue", "zep", "reason"),
    [
        (
            done(T.EARLY_EXIT, IssueResult.EARLY_LEAVE, BreakKind.CAMERA_OFF),
            True,
            R.CAMERA_OFF_AT_END,
        ),
        (done(T.EARLY_EXIT, IssueResult.EARLY_LEAVE, BreakKind.ZEP_EXIT), True, R.EARLY_EXIT),
        (done(T.NO_PARTICIPATION, IssueResult.ABSENT), False, R.NO_ZEP),
        (done(T.NO_PARTICIPATION, IssueResult.ABSENT), True, R.NO_CAMERA),
        (done(T.LATE_CHECKOUT, IssueResult.NOT_APPLICABLE), True, R.LATE_CHECKOUT),
        (done(T.NO_CHECKOUT, IssueResult.EARLY_LEAVE), True, R.NO_CHECKOUT),
    ],
)
def test_issue_reasons(issue: IssueFact, zep: bool, reason: R) -> None:
    result = final_attendance(facts(zep=zep, camera=zep), [issue], SCHEDULE)
    assert result.reasons == (reason,)


def test_reasons_are_unique_in_order() -> None:
    issues = [
        done(T.BREAK_WARNING, IssueResult.BREAK),
        done(T.BREAK_OUTING_REQUIRED, IssueResult.OUTING),
        done(T.ZEP_REENTRY, IssueResult.NOT_APPLICABLE),
    ]
    assert final_attendance(facts(), issues, SCHEDULE).reasons == (
        R.BREAK_OVER_LIMIT,
        R.ZEP_REENTRY,
    )
