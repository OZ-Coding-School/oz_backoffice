"""Slack 운영진 알림 문구 (재설계 R-3a·R-3b, decisions T74·T86~T88, 재설계 문서 15~18번)."""

import dataclasses
import hashlib
import json
import uuid
from datetime import date, datetime

import pytest

from app.contexts.attendance.domain.alerts import (
    DONE_COLOR,
    NO_SANCTION_ACTION,
    NO_SANCTION_CALLBACK,
    PENDING_COLOR,
    REASON_BLOCK,
    TITLES,
    WARN_ACTION,
    AlertContext,
    WarningRequest,
    alert_delivery_id,
    alert_tags,
    history_url,
    no_sanction_modal,
    parse_warning_request,
    parse_warning_value,
    render,
)
from app.contexts.attendance.domain.enums import (
    VACATION_SLACK_KINDS,
    BreakKind,
    HistoryType,
    SlackAlertKind,
    WarningDecision,
)
from app.contexts.attendance.domain.history_record import HistoryRecord
from app.contexts.attendance.domain.notices import NoticeValues
from app.contexts.attendance.domain.state import IntervalRow
from app.contexts.attendance.domain.summaries import SUMMARY_KINDS
from app.shared.time import KST

pytestmark = pytest.mark.unit

DAY = date(2026, 12, 22)


def kst(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, 22, hour, minute, tzinfo=KST)


RECORD = HistoryRecord(
    id=uuid.uuid4(),
    cohort_id=uuid.uuid4(),
    student_id=uuid.uuid4(),
    attend_date=DAY,
    type=HistoryType.BREAK_OVER_LIMIT,
    occurred_at=kst(14, 20),
)
VALUES = NoticeValues(
    day=DAY,
    at=kst(14, 20),
    entry_deadline=kst(10, 10),
    break_limit=20,
    daily_limit=80,
    half_training=235,
    break_start=kst(14),
    break_minutes=20,
    total_break=95,
    non_participation=15,
    monthly_warnings=1,
)


def message_lines(kind: SlackAlertKind, tags: tuple[str, ...] = ("U1",)) -> list[str]:
    message = render(
        AlertContext(
            kind=kind,
            history=RECORD,
            values=VALUES,
            target="AI 개발 7기 홍길동",
            tags=tags,
            detail_url="https://bo.example/x",
        )
    )
    text = message.blocks[0]["text"]["text"]
    assert isinstance(text, str)
    return text.split("\n")


def notes(kind: SlackAlertKind) -> list[str]:
    message = render(AlertContext(kind, RECORD, VALUES, "대상", (), "https://bo.example/x"))
    found = [b for b in message.blocks if b["type"] == "context"]
    if not found:
        return []
    text = found[0]["elements"][0]["text"]
    assert isinstance(text, str)
    return text.split("\n")


def test_titles_cover_all_history_alert_kinds() -> None:
    # 기수 × 날짜 요약(종료 요약·미퇴실 공유)은 `summaries`가 (R-4),
    # 휴가 알림은 `vacation_notices`가 그린다 (V15)
    assert set(TITLES) == set(SlackAlertKind) - SUMMARY_KINDS - VACATION_SLACK_KINDS


def test_delivery_id_is_deterministic_sha256() -> None:
    history_id = uuid.uuid4()
    expected = hashlib.sha256(f"HISTORY_ALERT:{history_id}:SLACK".encode()).hexdigest()
    assert alert_delivery_id(history_id) == expected


def test_tags_follow_t86() -> None:
    """휴식 알림은 조교만, 결석 처리 대상은 조교 + 매니저 (중복 없이)."""
    for kind in (
        SlackAlertKind.BREAK_OVER_LIMIT,
        SlackAlertKind.DAILY_BREAK_OVER,
        SlackAlertKind.NON_PARTICIPATION,
    ):
        assert alert_tags(kind, ["U1"], ["U9"]) == ("U1",)
    assert alert_tags(SlackAlertKind.ABSENCE_TARGET, ["U1", "U9"], ["U9", "U8"]) == (
        "U1",
        "U9",
        "U8",
    )


def test_break_over_limit_lines() -> None:
    assert message_lines(SlackAlertKind.BREAK_OVER_LIMIT) == [
        "⚠️ *1회 휴식 제한 초과 알림*  <@U1>",
        "• 대상: AI 개발 7기 홍길동",
        "• 휴식 시작: 14:00",
        "• 경과 시간: 20분 (휴식 제한 기준 - 20분)",
        "• 12월 누적 경고 횟수: 1회",
    ]
    assert notes(SlackAlertKind.BREAK_OVER_LIMIT) == []


def test_daily_break_over_lines() -> None:
    assert message_lines(SlackAlertKind.DAILY_BREAK_OVER, ()) == [
        "⚠️ *1일 휴식 제한 초과 알림*",
        "• 대상: AI 개발 7기 홍길동",
        "• 금일 휴식 시간 누계: 95분 (일일 휴식 제한 기준 - 80분)",
    ]
    assert notes(SlackAlertKind.DAILY_BREAK_OVER) == [
        "해당 수강생은 현 시간부로 일일 휴식 제한 초과로 이후 휴식시간은 훈련 불참시간으로 "
        "간주됩니다.",
        "100분의 50미만 출석으로 인한 결석 위험 감시 대상입니다.",
    ]


def test_non_participation_lines() -> None:
    assert message_lines(SlackAlertKind.NON_PARTICIPATION) == [
        "⚠️ *1일 휴식 제한 초과로 인한 훈련 불참 발생 알림*  <@U1>",
        "• 대상: AI 개발 7기 홍길동",
        "• 금일 휴식 시간 누계: 95분 (일일 휴식 제한 기준 - 80분, 15분 초과)",
        "• 훈련 불참 간주 시간: 15분",
    ]
    assert notes(SlackAlertKind.NON_PARTICIPATION)[0].startswith("해당 수강생은 이미")


def test_absence_target_lines() -> None:
    assert message_lines(SlackAlertKind.ABSENCE_TARGET, ("U1", "U9")) == [
        "⚠️ *훈련 불참 누적으로 인한 결석 처리 대상자 알림*  <@U1> <@U9>",
        "• 대상: AI 개발 7기 홍길동",
        "• 훈련 불참 시간: 15분",
    ]
    assert len(notes(SlackAlertKind.ABSENCE_TARGET)) == 1


def test_render_is_orange_with_detail_link() -> None:
    message = render(
        AlertContext(SlackAlertKind.DAILY_BREAK_OVER, RECORD, VALUES, "대상", (), "https://x")
    )
    assert message.color == PENDING_COLOR
    assert message.text == "1일 휴식 제한 초과 알림 | 대상"
    (button,) = message.blocks[1]["elements"]
    assert (button["url"], button["style"]) == ("https://x", "primary")
    assert message.blocks[1]["block_id"] == f"history:{RECORD.id}"


def test_history_url_opens_student_day() -> None:
    assert history_url("https://bo.example", RECORD) == (
        f"https://bo.example/admin/attendance/students/{RECORD.student_id}"
        f"?cohort={RECORD.cohort_id}&date=2026-12-22&history={RECORD.id}"
    )


PENDING_BREAK = IntervalRow(
    id=uuid.uuid4(),
    kind=BreakKind.CAMERA_OFF,
    started_at=kst(14),
    start=None,
    over_limit_at=kst(14, 20),
    warning_decision=WarningDecision.PENDING,
)


def over_limit(interval: IntervalRow, *, warnings: int = 1, decided_by: str | None = None):  # type: ignore[no-untyped-def]  # 테스트 도우미
    return render(
        AlertContext(
            kind=SlackAlertKind.BREAK_OVER_LIMIT,
            history=dataclasses.replace(RECORD, interval=interval),
            values=dataclasses.replace(VALUES, monthly_warnings=warnings),
            target="AI 개발 7기 홍길동",
            tags=("U1",),
            detail_url="https://x",
            decided_by=decided_by,
        )
    )


def test_pending_over_limit_has_warning_buttons() -> None:
    """결정 대기: [제재 없음]·[경고 처리](확인 창) + [상세 보기], 주황 (T88)."""
    message = over_limit(PENDING_BREAK)
    assert message.color == PENDING_COLOR
    no_sanction, warn, detail = message.blocks[1]["elements"]
    value = f"{RECORD.cohort_id}:{PENDING_BREAK.id}"
    assert (no_sanction["action_id"], no_sanction["value"]) == (NO_SANCTION_ACTION, value)
    assert (warn["action_id"], warn["value"], warn["style"]) == (WARN_ACTION, value, "danger")
    assert "confirm" in warn
    assert detail["url"] == "https://x"
    assert parse_warning_value(value) == (RECORD.cohort_id, PENDING_BREAK.id)
    assert parse_warning_value("bad") is None


def test_decided_over_limit_shows_done_lines() -> None:
    """처리: ✅·초록, 버튼 대신 [상세 보기]만, 처리 줄 (T88 ④)."""
    no_sanction = dataclasses.replace(
        PENDING_BREAK,
        warning_decision=WarningDecision.NO_SANCTION,
        warning_reason="사전 공유함",
        decided_by_id=uuid.uuid4(),
        decided_at=kst(15, 5),
    )
    message = over_limit(no_sanction, decided_by="<@U7>")
    assert message.color == DONE_COLOR
    assert message.blocks[0]["text"]["text"].split("\n") == [
        "✅ *1회 휴식 제한 초과 알림*  <@U1>",
        "• 대상: AI 개발 7기 홍길동",
        "• 휴식 시작: 14:00",
        "• 경과 시간: 20분 (휴식 제한 기준 - 20분)",
        "• 12월 누적 경고 횟수: 1회",
        "• 처리: 제재 없음 (사전 공유함)",
        "• 처리일시: 12.22 15:05 (<@U7>)",
    ]
    (detail,) = message.blocks[1]["elements"]
    assert detail["url"] == "https://x"
    assert not [b for b in message.blocks if b["type"] == "context"]


def test_auto_no_sanction_shows_auto() -> None:
    auto = dataclasses.replace(
        PENDING_BREAK,
        warning_decision=WarningDecision.NO_SANCTION,
        warning_reason="당일 미처리로 자동 제재 없음",
        decided_at=datetime(2026, 12, 23, 0, 0, tzinfo=KST),
    )
    lines = over_limit(auto).blocks[0]["text"]["text"].split("\n")
    assert lines[-2:] == [
        "• 처리: 제재 없음 (당일 미처리로 자동 제재 없음)",
        "• 처리일시: 12.23 00:00 (자동)",
    ]


def test_warned_twice_in_month_adds_outing_note() -> None:
    warned = dataclasses.replace(
        PENDING_BREAK,
        warning_decision=WarningDecision.WARNED,
        warning_reason="자동",
        decided_by_id=uuid.uuid4(),
        decided_at=kst(15),
    )
    once = over_limit(warned, warnings=1, decided_by="김조교")
    assert "• 처리: 경고 처리" in once.blocks[0]["text"]["text"]
    assert "(김조교)" in once.blocks[0]["text"]["text"]
    assert not [b for b in once.blocks if b["type"] == "context"]
    twice = over_limit(warned, warnings=2)
    (note,) = [b for b in twice.blocks if b["type"] == "context"]
    assert note["elements"][0]["text"] == (
        "해당 수강생은 월 경고 2회 누적으로 출결 정정(외출 처리) 대상입니다."
    )


def test_no_sanction_modal_round_trip() -> None:
    request = WarningRequest(cohort_id=uuid.uuid4(), break_id=uuid.uuid4(), channel_id="C1")
    view = no_sanction_modal(request, "*1회 휴식 제한 초과*")
    assert view["callback_id"] == NO_SANCTION_CALLBACK
    assert view["blocks"][1]["block_id"] == REASON_BLOCK
    assert view["blocks"][1]["element"]["max_length"] == 1000
    assert parse_warning_request(view["private_metadata"]) == request
    assert parse_warning_request(json.dumps({"cohort_id": "x"})) is None
