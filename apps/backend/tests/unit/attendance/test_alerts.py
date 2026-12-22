"""Slack 운영진 알림 문구 (AT-13a·재설계 R-2, decisions T58·T75·T84 ③)."""

import hashlib
import uuid
from datetime import date, datetime, timedelta

import pytest

from app.contexts.attendance.domain.alerts import (
    IN_CLASS_ALERT_TYPES,
    PENDING_COLOR,
    TYPE_LABELS,
    AlertContext,
    alert_delivery_id,
    history_url,
    reason,
    render,
)
from app.contexts.attendance.domain.enums import BreakKind, HistoryType
from app.contexts.attendance.domain.history_record import HistoryRecord
from app.contexts.attendance.domain.state import IntervalRow
from app.shared.time import KST

pytestmark = pytest.mark.unit

DAY = date(2026, 12, 10)  # 목요일


def kst(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, 10, hour, minute, tzinfo=KST)


def row(
    start: datetime,
    minutes: int,
    kind: BreakKind = BreakKind.CAMERA_OFF,
    *,
    open_: bool = False,
    overflow: int = 0,
) -> IntervalRow:
    return IntervalRow(
        id=uuid.uuid4(),
        kind=kind,
        started_at=start,
        start=None,
        ended_at=None if open_ else start + timedelta(minutes=minutes),
        minutes=minutes,
        overflow_minutes=overflow,
    )


def history(
    type_: HistoryType, interval: IntervalRow | None = None, /, **values: object
) -> HistoryRecord:
    base: dict[str, object] = {
        "id": uuid.uuid4(),
        "cohort_id": uuid.uuid4(),
        "student_id": uuid.uuid4(),
        "attend_date": DAY,
        "type": type_,
        "occurred_at": kst(14, 5),
        "interval": interval,
    }
    return HistoryRecord(**(base | values))  # type: ignore[arg-type]  # 테스트용 키워드


def context(record: HistoryRecord, **values: object) -> AlertContext:
    base: dict[str, object] = {
        "history": record,
        "student_name": "홍길동",
        "cohort_label": "AI 개발 7기",
        "break_limit_minutes": 20,
        "assistant_slack_ids": ["U1", "U2"],
        "detail_url": "https://bo.example/admin/attendance/students/1?history=1",
    }
    return AlertContext(**(base | values))  # type: ignore[arg-type]  # 테스트용 키워드


def lines(record: HistoryRecord, **values: object) -> list[str]:
    message = render(context(record, **values))
    text = message.blocks[0]["text"]["text"]
    assert isinstance(text, str)
    return text.split("\n")


def test_no_in_class_alerts_until_r3() -> None:
    """T84 ③: 즉시 알림 대상은 R-3에서 새 문구와 함께 정한다."""
    assert frozenset() == IN_CLASS_ALERT_TYPES
    assert set(TYPE_LABELS) == set(HistoryType)


def test_delivery_id_is_deterministic_sha256() -> None:
    history_id = uuid.uuid4()
    expected = hashlib.sha256(f"HISTORY_ALERT:{history_id}:SLACK".encode()).hexdigest()
    assert alert_delivery_id(history_id) == expected


@pytest.mark.parametrize(
    ("record", "expected"),
    [
        (
            history(HistoryType.BREAK_OVER_LIMIT, row(kst(13, 40), 25)),
            "12/10(목) 14:05 휴식 13:40~14:05 (25분) / 1회 제한 20분",
        ),
        (
            history(HistoryType.BREAK_OVER_LIMIT, row(kst(13, 40), 25, open_=True)),
            "12/10(목) 14:05 휴식 13:40부터 / 1회 제한 20분",
        ),
        (
            history(HistoryType.BREAK_END, row(kst(13, 40), 25, overflow=5)),
            "12/10(목) 14:05 휴식 13:40~14:05 (25분) 중 5분 훈련 불참",
        ),
        (
            history(HistoryType.BREAK_END, row(kst(13, 40), 25)),
            "12/10(목) 14:05 휴식 13:40~14:05 (25분)",
        ),
        (
            history(HistoryType.DAILY_BREAK_OVER),
            "12/10(목) 14:05 오늘 휴식 합계가 1일 제한을 넘음",
        ),
        (
            history(HistoryType.ABSENCE_TARGET),
            "12/10(목) 14:05 훈련 불참이 소정 훈련 시간의 절반 이상",
        ),
        (
            history(HistoryType.NO_CHECKOUT),
            "12/10(목) 14:05 그날 24:00까지 HRD 퇴실 기록 없음",
        ),
        (history(HistoryType.ZEP_ENTER), "12/10(목) 14:05"),
    ],
)
def test_reason(record: HistoryRecord, expected: str) -> None:
    assert reason(record, 20) == expected


def test_render_is_orange_with_tags_target_and_link() -> None:
    record = history(HistoryType.DAILY_BREAK_OVER)
    message = render(context(record))
    assert message.color == PENDING_COLOR
    assert message.text == "1일 휴식 제한 초과 알림 | AI 개발 7기 홍길동"
    assert lines(record) == [
        "⚠️ *1일 휴식 제한 초과 알림*  <@U1> <@U2>",
        "*AI 개발 7기 홍길동*",
        "• 사유: 12/10(목) 14:05 오늘 휴식 합계가 1일 제한을 넘음",
    ]
    (button,) = message.blocks[1]["elements"]
    assert (button["url"], button["style"]) == (context(record).detail_url, "primary")
    assert lines(record, assistant_slack_ids=[])[0] == "⚠️ *1일 휴식 제한 초과 알림*"


def test_history_url_opens_student_day() -> None:
    record = history(HistoryType.BREAK_OVER_LIMIT)
    assert history_url("https://bo.example", record) == (
        f"https://bo.example/admin/attendance/students/{record.student_id}"
        f"?cohort={record.cohort_id}&date=2026-12-10&history={record.id}"
    )
