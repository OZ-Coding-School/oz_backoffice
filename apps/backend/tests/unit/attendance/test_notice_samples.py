"""알림·DM 종류별 예시 문구와 시험 메시지 (decisions T91)."""

import uuid
from datetime import date

import pytest

from app.contexts.attendance.domain.alerts import WARNING_ACTIONS
from app.contexts.attendance.domain.enums import (
    ATTENDANCE_DM_KINDS,
    ATTENDANCE_SLACK_KINDS,
    DmKind,
    SlackAlertKind,
)
from app.contexts.attendance.domain.notice_samples import (
    TEST_ACTION_PREFIX,
    as_test,
    live_status_url,
    sample_dm,
    sample_link,
    sample_slack,
    sample_vacation_days,
    sample_values,
    vacations_url,
)
from app.contexts.attendance.domain.settings import AttendanceSettings

pytestmark = pytest.mark.unit

DAY = date(2026, 12, 23)  # 수요일
COHORT = uuid.uuid4()
SETTINGS = AttendanceSettings(cohort_id=COHORT, break_limit_minutes=20)
LINK = live_status_url("http://front", COHORT)


def slack(kind: SlackAlertKind, tags: tuple[str, ...] = ("U1",)) -> str:
    message = sample_slack(kind, SETTINGS, day=DAY, cohort="AI 헬스케어 8기", tags=tags, link=LINK)
    return str(message.blocks)


def test_live_status_url() -> None:
    assert f"http://front/admin/attendance/status?cohort={COHORT}" == LINK


@pytest.mark.parametrize("kind", ATTENDANCE_DM_KINDS)
def test_every_dm_kind_renders_with_sample_name(kind: DmKind) -> None:
    content = sample_dm(kind, SETTINGS, DAY)
    assert content.startswith("## [오즈코딩스쿨 2026.12.23(수)")
    assert "김오즈 님" in content


def test_dm_values_follow_settings() -> None:
    over = sample_dm(DmKind.BREAK_OVER_LIMIT, SETTINGS, DAY)
    assert "14:10에 휴식 후 14:31까지 21분" in over
    assert "휴식 제한 기준(20분)" in over
    remaining = sample_values(DmKind.BREAK_REMAINING, SETTINGS, DAY)
    assert remaining.remaining == remaining.daily_limit - 35
    overuse = sample_values(DmKind.BREAK_OVERUSE, SETTINGS, DAY)
    assert (overuse.overflow, overuse.non_participation) == (10, 10)
    absent = sample_values(DmKind.ABSENCE_TARGET, SETTINGS, DAY)
    assert absent.non_participation == absent.half_training + 1
    assert sample_values(DmKind.OUTING_TARGET, SETTINGS, DAY).monthly_warnings == 2
    assert sample_values(DmKind.WARNING_CONFIRMED, SETTINGS, DAY).monthly_warnings == 1
    qr = sample_values(DmKind.QR_MISSING, SETTINGS, DAY)
    assert (qr.entry_deadline - qr.at).seconds == 300


@pytest.mark.parametrize("kind", ATTENDANCE_SLACK_KINDS)
def test_every_slack_kind_renders_with_tags_and_link(kind: SlackAlertKind) -> None:
    blocks = slack(kind)
    assert "<@U1>" in blocks
    assert "AI 헬스케어 8기" in blocks
    assert LINK in blocks
    if kind in (SlackAlertKind.END_SUMMARY, SlackAlertKind.NO_CHECKOUT_SHARE):
        assert f"<{LINK}|김오즈>" in blocks


def test_break_over_limit_has_decision_buttons() -> None:
    message = sample_slack(
        SlackAlertKind.BREAK_OVER_LIMIT, SETTINGS, day=DAY, cohort="AH 8기", tags=(), link=LINK
    )
    actions = next(b for b in message.blocks if b["type"] == "actions")
    ids = [e["action_id"] for e in actions["elements"]]
    assert set(ids) >= WARNING_ACTIONS
    assert "• 경과 시간: 21분 (휴식 제한 기준 - 20분)" in message.blocks[0]["text"]["text"]


def test_as_test_prefixes_title_and_disables_decision_buttons() -> None:
    message = sample_slack(
        SlackAlertKind.BREAK_OVER_LIMIT, SETTINGS, day=DAY, cohort="AH 8기", tags=(), link=LINK
    )
    test = as_test(message)
    assert test.text.startswith("[테스트] ")
    assert test.blocks[0]["text"]["text"].startswith("⚠️ *[테스트] 1회 휴식 제한 초과 알림*")
    actions = next(b for b in test.blocks if b["type"] == "actions")
    assert "block_id" not in actions
    decision = [e for e in actions["elements"] if "url" not in e]
    assert len(decision) == 2
    for element in decision:
        assert element["action_id"].startswith(TEST_ACTION_PREFIX)
        assert element["value"] == "test"
        assert "confirm" not in element
    (link,) = [e for e in actions["elements"] if "url" in e]
    assert link["url"] == LINK
    # 원본은 그대로
    assert any(
        e.get("action_id") in WARNING_ACTIONS
        for b in message.blocks
        if b["type"] == "actions"
        for e in b["elements"]
    )


def test_as_test_summary_title() -> None:
    message = sample_slack(
        SlackAlertKind.END_SUMMARY, SETTINGS, day=DAY, cohort="AH 8기", tags=(), link=LINK
    )
    text = as_test(message).blocks[0]["text"]["text"]
    assert text.startswith("📋 *[테스트] AH 8기 2026.12.23(수) 출결 특이사항 정리*")


def test_sample_vacation_days_skip_weekend() -> None:
    assert sample_vacation_days(DAY) == [date(2026, 12, 24), date(2026, 12, 25)]
    assert sample_vacation_days(date(2026, 12, 25)) == [date(2026, 12, 28), date(2026, 12, 29)]


def test_vacation_link() -> None:
    url = vacations_url("http://front", COHORT)
    assert url == f"http://front/admin/attendance/vacations?cohort={COHORT}"
    assert sample_link("http://front", COHORT, SlackAlertKind.VACATION_CANCELED) == url
    assert sample_link("http://front", COHORT, SlackAlertKind.END_SUMMARY) == LINK


def test_vacation_slack_samples() -> None:
    url = vacations_url("http://front", COHORT)
    request = sample_slack(
        SlackAlertKind.VACATION_REQUESTED,
        SETTINGS,
        day=DAY,
        cohort="AI 헬스케어 8기",
        tags=("U1", "U2"),
        link=url,
    )
    assert request.blocks[0]["text"]["text"].split("\n") == [
        "🌴 *휴가 신청*  <@U1> <@U2>",
        "*AI 헬스케어 8기 김오즈*",
        "• 휴가 신청일: 12/24(목) ~ 12/25(금) · 2일",
        "• 사유: 병원 진료",
        "• 휴가 잔여일수: 1일",
    ]
    assert request.blocks[-1]["elements"][0]["url"] == url
    cancel = as_test(
        sample_slack(
            SlackAlertKind.VACATION_CANCELED, SETTINGS, day=DAY, cohort="AH 8기", tags=(), link=url
        )
    )
    assert cancel.blocks[0]["text"]["text"].startswith("🌴 *[테스트] 휴가 취소*\n")
    assert cancel.blocks[1]["type"] == "context"


@pytest.mark.parametrize(
    ("kind", "line"),
    [
        (DmKind.VACATION_APPROVED, "- 휴가 신청일: 12/24(목) ~ 12/25(금) · 2일"),
        (DmKind.VACATION_REJECTED, "- 반려 사유: 증빙 서류가 없습니다"),
        (DmKind.VACATION_STAFF_CANCELED, "- 사유: 수업 일정이 바뀌었습니다"),
        (DmKind.VACATION_REFUNDED, "- 복구 후 잔여 휴가일수: 2일"),
    ],
)
def test_vacation_dm_samples(kind: DmKind, line: str) -> None:
    content = sample_dm(kind, SETTINGS, DAY)
    assert content.startswith("## [오즈코딩스쿨 휴가 ")
    assert "김오즈 님" in content
    assert line in content.split("\n")
