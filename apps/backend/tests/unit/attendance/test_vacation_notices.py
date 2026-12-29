"""휴가 알림 문구 (decisions V15, 계획 VA-3b)."""

import hashlib
import uuid
from datetime import date

from app.contexts.attendance.domain.enums import DeliveryKind
from app.contexts.attendance.domain.vacation_notices import (
    DONE_COLOR,
    HRD_CANCEL_NOTE,
    PENDING_COLOR,
    RequestAlertValues,
    VacationOutcome,
    approved_dm,
    cancel_alert,
    day_ranges,
    delivery_id,
    plain_ranges,
    refunded_dm,
    rejected_dm,
    request_alert,
    short_day,
    staff_canceled_dm,
    vacation_url,
)

# 2027/1/4(월) ~ 1/8(금), 1/11(월)
MON, TUE, WED, THU, FRI = (date(2027, 1, d) for d in range(4, 9))
NEXT_MON = date(2027, 1, 11)
TRAINING = [MON, TUE, WED, THU, FRI, NEXT_MON]


def test_short_day() -> None:
    assert short_day(TUE) == "1/5(화)"


def test_day_ranges_single_and_consecutive() -> None:
    assert day_ranges([TUE], TRAINING) == "1/5(화) · 1일"
    assert day_ranges([WED, TUE], TRAINING) == "1/5(화) ~ 1/6(수) · 2일"


def test_day_ranges_weekend_between_training_days_stays_joined() -> None:
    # 금 → 다음 월은 훈련일로 이어진다
    assert day_ranges([FRI, NEXT_MON], TRAINING) == "1/8(금) ~ 1/11(월) · 2일"


def test_day_ranges_gap_uses_comma() -> None:
    # 취소로 수요일이 빠지면 끊긴다
    assert day_ranges([TUE, THU, FRI], TRAINING) == "1/5(화), 1/7(목) ~ 1/8(금) · 3일"
    assert plain_ranges([TUE, THU, FRI], TRAINING) == "1/5(화), 1/7(목) ~ 1/8(금)"


def test_vacation_url() -> None:
    cohort, request = uuid.uuid4(), uuid.uuid4()
    assert vacation_url("https://bo.example", cohort, request) == (
        f"https://bo.example/admin/attendance/vacations?cohort={cohort}&request={request}"
    )


def test_delivery_id_by_kind_source_notice_channel() -> None:
    source = uuid.uuid4()
    alert = delivery_id(DeliveryKind.VACATION_ALERT, source, "VACATION_REQUESTED")
    raw = f"VACATION_ALERT:{source}:VACATION_REQUESTED:SLACK"
    assert alert == hashlib.sha256(raw.encode()).hexdigest()
    dm = delivery_id(DeliveryKind.VACATION_DM, source, "VACATION_APPROVED")
    raw = f"VACATION_DM:{source}:VACATION_APPROVED:DISCORD"
    assert dm == hashlib.sha256(raw.encode()).hexdigest()


VALUES = RequestAlertValues(
    target="헬스케어 7기 김오즈",
    days="1/5(화) · 1일",
    reason="병원 진료",
    available=1,
    tags=("U1", "U2"),
    mention_names={"U1": "조교", "U2": "매니저"},
    url="https://bo.example/v",
)


def _text(blocks: list[dict[str, object]]) -> str:
    section = blocks[0]["text"]
    assert isinstance(section, dict)
    return str(section["text"])


def test_request_alert_pending_has_button() -> None:
    draft = request_alert(VALUES)
    assert _text(draft.blocks).split("\n") == [
        "🌴 *휴가 신청*  <@U1> <@U2>",
        "*헬스케어 7기 김오즈*",
        "• 휴가 신청일: 1/5(화) · 1일",
        "• 사유: 병원 진료",
        "• 휴가 잔여일수: 1일",
    ]
    assert draft.color == PENDING_COLOR
    assert draft.blocks[-1]["type"] == "actions"
    assert draft.mention_names == VALUES.mention_names
    assert RequestAlertValues.from_json(VALUES.to_json()) == VALUES


def test_request_alert_outcome_line_without_button() -> None:
    for outcome, line in [
        (VacationOutcome.APPROVED, "✅ *승인완료*"),
        (VacationOutcome.REJECTED, "❌ *반려됨*"),
        (VacationOutcome.CANCELED, "❌ *취소됨*"),
    ]:
        draft = request_alert(VALUES, outcome)
        assert _text(draft.blocks).split("\n")[-1] == line
        assert len(draft.blocks) == 1
        assert draft.color == DONE_COLOR


def test_cancel_alert_always_has_hrd_note() -> None:
    draft = cancel_alert(
        target="헬스케어 7기 김오즈",
        days="1/5(화) · 1일",
        available=2,
        tags=(),
        mention_names={},
        url="https://bo.example/v",
    )
    assert _text(draft.blocks).split("\n") == [
        "🌴 *휴가 취소*",
        "*헬스케어 7기 김오즈*",
        "• 취소일: 1/5(화) · 1일",
        "• 휴가 잔여일수: 2일",
    ]
    assert [b["type"] for b in draft.blocks] == ["section", "context", "actions"]
    assert HRD_CANCEL_NOTE in str(draft.blocks[1])


def test_dms() -> None:
    assert "김오즈 님, 휴가 신청이 승인되었습니다." in approved_dm("김오즈", "1/5(화) · 1일")
    rejected = rejected_dm("김오즈", "1/5(화) · 1일", 1, "증빙 없음")
    assert "- 반려 사유: 증빙 없음" in rejected
    assert "선차감되었던 휴가일수(1일)는 휴가신청이 반려됨에 따라" in rejected
    now = staff_canceled_dm("김오즈", "1/5(화) · 1일", 1, "중복 신청", hrd=False)
    later = staff_canceled_dm("김오즈", "1/5(화) · 1일", 1, "중복 신청", hrd=True)
    assert "취소됨에 따라 복구되었습니다." in now
    assert "운영진의 행정 처리 이후 복구될 예정입니다." in later
    refunded = refunded_dm("김오즈", "1/5(화)", 0, 1)
    assert "취소된 휴가(1/5(화))에 대한 행정 처리가 완료되어" in refunded
    assert "- 복구 전 잔여 휴가일수: 0일" in refunded
    assert "- 복구 후 잔여 휴가일수: 1일" in refunded
