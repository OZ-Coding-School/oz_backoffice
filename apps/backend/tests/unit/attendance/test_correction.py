"""출결 정정 기록 규칙 (AT-12b, decisions T56·T57)."""

import uuid
from datetime import date, datetime, timedelta

import pytest

from app.contexts.attendance.domain.correction import (
    Correction,
    CorrectionRequest,
    CorrectionStatus,
    bind,
    cancel,
    create,
    expire_before,
    matches,
    reflect,
    unbind,
    update,
)
from app.contexts.attendance.domain.enums import CheckResult, CheckStatus, HistoryType
from app.contexts.attendance.domain.history_check import HistoryRecord
from app.contexts.attendance.domain.hrd_sync import HrdDayValues
from app.shared.errors import BusinessRuleViolation, ConflictError
from app.shared.time import KST

pytestmark = pytest.mark.unit

DAY = date(2026, 12, 10)
TODAY = date(2026, 12, 11)
NOW = datetime(2026, 12, 11, 9, 0, tzinfo=KST)
ACTOR = uuid.uuid4()
STUDENT = uuid.uuid4()
COHORT = uuid.uuid4()


def history(
    *,
    student_id: uuid.UUID = STUDENT,
    day: date = DAY,
    needs_check: bool = True,
    result: CheckResult | None = None,
) -> HistoryRecord:
    return HistoryRecord(
        id=uuid.uuid4(),
        cohort_id=COHORT,
        student_id=student_id,
        attend_date=day,
        type=HistoryType.EARLY_EXIT,
        occurred_at=datetime(2026, 12, 10, 15, 0, tzinfo=KST),
        needs_check=needs_check,
        check_status=(CheckStatus.DONE if result else CheckStatus.PENDING) if needs_check else None,
        check_result=result,
        checked_at=NOW if result else None,
    )


def request(**values: object) -> CorrectionRequest:
    base: dict[str, object] = {
        "code": "05",
        "entry_minute": None,
        "exit_minute": None,
        "reason": " 병원 진료 ",
    }
    base.update(values)
    return CorrectionRequest(**base)  # type: ignore[arg-type]


def make(*histories: HistoryRecord, **values: object) -> Correction:
    return create(
        correction_id=uuid.uuid4(),
        cohort_id=COHORT,
        request=request(**values),
        memo=None,
        histories=histories or (history(),),
        actor_id=ACTOR,
        now=NOW,
        today=TODAY,
    )


def test_create_takes_student_and_day_from_evidence() -> None:
    first, second = history(), history()
    correction = make(first, second)
    assert correction.status is CorrectionStatus.PENDING
    assert (correction.student_id, correction.attend_date) == (STUDENT, DAY)
    assert set(correction.history_ids) == {first.id, second.id}
    assert correction.request.reason == "병원 진료"
    assert correction.requested_at == NOW


def test_create_today_is_allowed_but_not_future() -> None:
    make(history(day=TODAY))
    with pytest.raises(BusinessRuleViolation) as e:
        make(history(day=TODAY + timedelta(days=1)))
    assert e.value.code == "attendance_correction_future_date"


@pytest.mark.parametrize(
    ("values", "code"),
    [
        ({"code": "99"}, "attendance_correction_code_invalid"),
        ({"entry_minute": 1440}, "attendance_correction_time_invalid"),
        ({"entry_minute": 600, "exit_minute": 600}, "attendance_correction_time_invalid"),
        ({"reason": "  "}, "attendance_correction_reason_required"),
        ({"reason": "가" * 1001}, "attendance_correction_reason_too_long"),
    ],
)
def test_create_rejects_bad_request(values: dict[str, object], code: str) -> None:
    with pytest.raises(BusinessRuleViolation) as e:
        make(**values)
    assert e.value.code == code


def test_create_accepts_boundary_times_and_reason_length() -> None:
    correction = make(entry_minute=0, exit_minute=1439, reason="가" * 1000)
    assert correction.request.exit_minute == 1439


def test_evidence_must_be_same_student_and_day() -> None:
    with pytest.raises(BusinessRuleViolation) as e:
        make(history(), history(day=DAY - timedelta(days=1)))
    assert e.value.code == "attendance_correction_evidence_mixed"
    with pytest.raises(BusinessRuleViolation):
        make(history(), history(student_id=uuid.uuid4()))


def test_evidence_must_need_check_and_not_be_bound() -> None:
    with pytest.raises(BusinessRuleViolation) as e:
        make(history(needs_check=False))
    assert e.value.code == "attendance_correction_evidence_invalid"
    with pytest.raises(ConflictError) as c:
        make(history(result=CheckResult.CORRECTION_REQUESTED))
    assert c.value.code == "attendance_history_in_correction"
    # 정정 불필요로 확인한 히스토리는 근거가 될 수 있다
    make(history(result=CheckResult.NO_CORRECTION))


def test_evidence_required() -> None:
    with pytest.raises(BusinessRuleViolation) as e:
        create(
            correction_id=uuid.uuid4(),
            cohort_id=COHORT,
            request=request(),
            memo=None,
            histories=(),
            actor_id=ACTOR,
            now=NOW,
            today=TODAY,
        )
    assert e.value.code == "attendance_correction_evidence_required"


def test_bind_and_unbind() -> None:
    bound = bind(history(), actor_id=ACTOR, now=NOW)
    assert (bound.check_status, bound.check_result) == (
        CheckStatus.DONE,
        CheckResult.CORRECTION_REQUESTED,
    )
    assert (bound.checked_by, bound.checked_at) == (ACTOR, NOW)
    back = unbind(bound)
    assert back.check_status is CheckStatus.PENDING
    assert (back.check_result, back.checked_by, back.checked_at) == (None, None, None)


def test_update_pending_changes_request_evidence_memo() -> None:
    correction = make()
    other = history()
    updated = update(
        correction,
        request=request(code="03", entry_minute=610),
        memo=" 메모 ",
        memo_set=True,
        histories=[other],
    )
    assert updated.request.code == "03"
    assert updated.history_ids == (other.id,)
    assert updated.memo == "메모"


def test_update_evidence_must_keep_student_and_day() -> None:
    with pytest.raises(BusinessRuleViolation) as e:
        update(
            make(),
            request=None,
            memo=None,
            memo_set=False,
            histories=[history(day=DAY - timedelta(days=1))],
        )
    assert e.value.code == "attendance_correction_evidence_mixed"


def test_update_closed_allows_memo_only() -> None:
    reflected = reflect(make(), HrdDayValues(600, 900, "05", "조퇴"), NOW)
    assert update(reflected, request=None, memo="확인", memo_set=True, histories=None).memo == (
        "확인"
    )
    with pytest.raises(ConflictError) as e:
        update(reflected, request=request(), memo=None, memo_set=False, histories=None)
    assert e.value.code == "attendance_correction_not_editable"
    canceled = cancel(make(), actor_id=ACTOR, now=NOW)
    with pytest.raises(ConflictError) as c:
        update(canceled, request=None, memo="x", memo_set=True, histories=None)
    assert c.value.code == "attendance_correction_canceled"


def test_update_memo_too_long() -> None:
    with pytest.raises(BusinessRuleViolation) as e:
        update(make(), request=None, memo="가" * 1001, memo_set=True, histories=None)
    assert e.value.code == "attendance_memo_too_long"


def test_cancel_only_pending() -> None:
    canceled = cancel(make(), actor_id=ACTOR, now=NOW)
    assert canceled.status is CorrectionStatus.CANCELED
    assert (canceled.closed_at, canceled.canceled_by) == (NOW, ACTOR)
    with pytest.raises(ConflictError) as e:
        cancel(canceled, actor_id=ACTOR, now=NOW)
    assert e.value.code == "attendance_correction_not_cancelable"


@pytest.mark.parametrize(
    ("values", "hrd", "expected"),
    [
        ({}, HrdDayValues(600, 900, "05", "조퇴"), True),
        ({}, HrdDayValues(600, 900, "01", "출석"), False),
        ({}, None, False),
        ({"entry_minute": 600}, HrdDayValues(600, 900, "05", "조퇴"), True),
        ({"entry_minute": 601}, HrdDayValues(600, 900, "05", "조퇴"), False),
        ({"exit_minute": 900}, HrdDayValues(600, 900, "05", "조퇴"), True),
        ({"exit_minute": 901}, HrdDayValues(600, 900, "05", "조퇴"), False),
        ({"exit_minute": 900}, HrdDayValues(600, None, "05", "조퇴"), False),
    ],
)
def test_matches(values: dict[str, object], hrd: HrdDayValues | None, expected: bool) -> None:
    assert matches(request(**values), hrd) is expected


def test_reflect_keeps_hrd_values() -> None:
    hrd = HrdDayValues(600, 900, "05", "조퇴")
    reflected = reflect(make(), hrd, NOW)
    assert reflected.status is CorrectionStatus.REFLECTED
    assert (reflected.reflected_at, reflected.reflected_hrd) == (NOW, hrd)


def test_expire_before_is_thirty_days() -> None:
    assert expire_before(NOW) == NOW - timedelta(days=30)
