"""Slack 운영진 알림 문구 (재설계 R-3a, decisions T74·T86·T87, 재설계 문서 15~18번)."""

import hashlib
import uuid
from datetime import date, datetime

import pytest

from app.contexts.attendance.domain.alerts import (
    PENDING_COLOR,
    TITLES,
    AlertContext,
    alert_delivery_id,
    alert_tags,
    history_url,
    render,
)
from app.contexts.attendance.domain.enums import HistoryType, SlackAlertKind
from app.contexts.attendance.domain.history_record import HistoryRecord
from app.contexts.attendance.domain.notices import NoticeValues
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


def test_titles_cover_all_kinds() -> None:
    assert set(TITLES) == set(SlackAlertKind)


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
