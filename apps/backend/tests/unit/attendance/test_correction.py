"""출결 정정 기록 규칙 (AT-12b, decisions T56·T57)."""

import dataclasses
import uuid
from datetime import date, datetime, timedelta

import pytest

from app.contexts.attendance.domain.correction import (
    Correction,
    CorrectionRequest,
    CorrectionStatus,
    bind,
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
        "codes": ("05",),
        "reason": " 병원 진료 ",
    }
    base.update(values)
    return CorrectionRequest(**base)  # type: ignore[arg-type]


def make(*histories: HistoryRecord, **values: object) -> Correction:
    return create(
        correction_id=uuid.uuid4(),
        cohort_id=COHORT,
        request=request(**values),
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
        ({"codes": ()}, "attendance_correction_code_required"),
        ({"codes": ("99",)}, "attendance_correction_code_invalid"),
        ({"codes": ("03", "99")}, "attendance_correction_code_invalid"),
        ({"codes": ("01", "03")}, "attendance_correction_code_combination"),
        ({"codes": ("02", "05")}, "attendance_correction_code_combination"),
        ({"codes": ("01", "02")}, "attendance_correction_code_combination"),
        ({"reason": "  "}, "attendance_correction_reason_required"),
        ({"reason": "가" * 1001}, "attendance_correction_reason_too_long"),
    ],
)
def test_create_rejects_bad_request(values: dict[str, object], code: str) -> None:
    with pytest.raises(BusinessRuleViolation) as e:
        make(**values)
    assert e.value.code == code


def test_create_accepts_reason_length() -> None:
    assert make(reason="가" * 1000).request.reason == "가" * 1000


@pytest.mark.parametrize(
    ("codes", "expected"),
    [
        (("01",), ("01",)),
        (("02",), ("02",)),
        (("05", "03"), ("03", "05")),
        (("04", "03", "05", "03"), ("03", "04", "05")),
        (("02", "02"), ("02",)),
    ],
)
def test_create_sorts_and_dedupes_codes(codes: tuple[str, ...], expected: tuple[str, ...]) -> None:
    assert make(codes=codes).request.codes == expected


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


def test_update_pending_changes_request_and_evidence() -> None:
    correction = make()
    other = history()
    updated = update(correction, request=request(codes=("05", "03")), histories=[other])
    assert updated.request.codes == ("03", "05")
    assert updated.history_ids == (other.id,)


def test_update_evidence_must_keep_student_and_day() -> None:
    with pytest.raises(BusinessRuleViolation) as e:
        update(
            make(),
            request=None,
            histories=[history(day=DAY - timedelta(days=1))],
        )
    assert e.value.code == "attendance_correction_evidence_mixed"


def test_update_closed_is_not_editable() -> None:
    reflected = reflect(make(), HrdDayValues(600, 900, "05", "조퇴"), NOW)
    with pytest.raises(ConflictError) as e:
        update(reflected, request=request(), histories=None)
    assert e.value.code == "attendance_correction_not_editable"
    with pytest.raises(ConflictError):
        update(reflected, request=None, histories=None)
    canceled = dataclasses.replace(make(), status=CorrectionStatus.CANCELED)  # T70 전 취소
    with pytest.raises(ConflictError) as c:
        update(canceled, request=None, histories=None)
    assert c.value.code == "attendance_correction_canceled"


@pytest.mark.parametrize(
    ("values", "hrd", "expected"),
    [
        ({}, HrdDayValues(600, 900, "05", "조퇴"), True),
        ({}, HrdDayValues(600, 900, "01", "출석"), False),
        ({}, None, False),
        # 시각은 보지 않는다 (T71)
        ({}, HrdDayValues(None, None, "05", "조퇴"), True),
        # 여러 개를 골랐으면 그중 하나면 반영됨
        ({"codes": ("03", "05")}, HrdDayValues(615, 900, "03", "지각"), True),
        ({"codes": ("03", "05")}, HrdDayValues(615, 900, "05", "조퇴"), True),
        ({"codes": ("03", "05")}, HrdDayValues(615, 900, "04", "외출"), False),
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
