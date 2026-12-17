"""Slack 운영진 즉시 알림 문구 (AT-13a·AT-13c-1, decisions T58 ①②④·T61)."""

import hashlib
import uuid
from datetime import date, datetime, timedelta

import pytest

from app.contexts.attendance.domain.alerts import (
    ACTION_BREAK,
    ACTION_BREAK_WARNING,
    ACTION_CANCEL_WARNING,
    ACTION_KEEP_WARNING,
    ACTION_NO_CORRECTION,
    ACTION_NOT_BREAK,
    CHECK_CALLBACK,
    IN_CLASS_ALERT_TYPES,
    MEMO_BLOCK,
    AlertContext,
    CheckRequest,
    alert_delivery_id,
    check_actions,
    check_modal,
    evidence,
    parse_action_value,
    parse_check_request,
    processed_line,
    render,
    title,
)
from app.contexts.attendance.domain.enums import BreakKind, CheckResult, CheckStatus, HistoryType
from app.contexts.attendance.domain.history_check import HistoryRecord
from app.contexts.attendance.domain.state import IntervalRow
from app.contexts.attendance.domain.summary import MAX_STUDENTS, SummaryContext, render_summary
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
    seq: int | None = None,
    counted: bool = False,
    canceled: bool = False,
) -> IntervalRow:
    return IntervalRow(
        id=uuid.uuid4(),
        kind=kind,
        started_at=start,
        start=None,
        ended_at=None if open_ else start + timedelta(minutes=minutes),
        minutes=minutes,
        over_limit_seq=seq,
        counted_as_break=counted,
        warning_canceled=canceled,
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
        "needs_check": True,
        "check_status": CheckStatus.PENDING,
    }
    return HistoryRecord(**(base | values))  # type: ignore[arg-type]  # 테스트용 키워드


def context(record: HistoryRecord, **values: object) -> AlertContext:
    base: dict[str, object] = {
        "history": record,
        "student_name": "홍길동",
        "cohort_label": "AIG 7기",
        "break_limit_minutes": 10,
        "assistant_slack_ids": ["U1", "U2"],
        "correction_url": "https://bo.example/admin/attendance/corrections?history=1",
    }
    return AlertContext(**(base | values))  # type: ignore[arg-type]  # 테스트용 키워드


def test_in_class_types_exclude_day_end_and_reference() -> None:
    assert HistoryType.NO_CHECKOUT not in IN_CLASS_ALERT_TYPES
    assert HistoryType.LATE_CHECKOUT not in IN_CLASS_ALERT_TYPES
    assert HistoryType.NO_PARTICIPATION not in IN_CLASS_ALERT_TYPES
    assert HistoryType.READY not in IN_CLASS_ALERT_TYPES
    assert HistoryType.REENTRY not in IN_CLASS_ALERT_TYPES  # 재입실은 참고 (T61 ②)
    assert HistoryType.MID_EXIT not in IN_CLASS_ALERT_TYPES
    assert {HistoryType.EXIT_OVER_LIMIT, HistoryType.LOW_PARTICIPATION} <= IN_CLASS_ALERT_TYPES
    assert len(IN_CLASS_ALERT_TYPES) == 6


def test_delivery_id_is_deterministic_sha256() -> None:
    history_id = uuid.UUID("00000000-0000-7000-8000-000000000001")
    expected = hashlib.sha256(f"HISTORY_ALERT:{history_id}:SLACK".encode()).hexdigest()
    assert alert_delivery_id(history_id) == expected


def test_title_counts_month_order_for_break_over_limit() -> None:
    record = history(HistoryType.BREAK_OVER_LIMIT, row(kst(14), 15, seq=2))
    assert title(record) == "1회 휴식 초과 (이번 달 2번째)"
    canceled = history(HistoryType.BREAK_OVER_LIMIT, row(kst(14), 15, canceled=True))
    assert title(canceled) == "1회 휴식 초과 (경고 취소)"
    assert title(history(HistoryType.EARLY_EXIT)) == "조기 퇴실"


def test_evidence_lines() -> None:
    assert evidence(history(HistoryType.ZEP_LATE_ENTRY), 10) == (
        "12/10(목) 14:05 · 이 시각까지 ZEP 입실·카메라 ON이 없음"
    )
    closed = history(HistoryType.BREAK_OVER_LIMIT, row(kst(13, 50), 15, seq=2))
    assert evidence(closed, 10) == "12/10(목) 14:05 · 카메라 OFF 13:50~14:05 (15분) / 제한 10분"
    still = history(HistoryType.BREAK_OVER_LIMIT, row(kst(13, 50), 15, open_=True, seq=2))
    assert evidence(still, 10) == "12/10(목) 14:05 · 카메라 OFF 13:50부터 / 제한 10분"
    exit_row = row(kst(13, 30), 20, BreakKind.ZEP_EXIT)
    assert evidence(history(HistoryType.REENTRY, exit_row), 10) == (
        "12/10(목) 14:05 · ZEP 퇴장 13:30 → 재입장 13:50 (20분)"
    )
    early = history(HistoryType.EARLY_EXIT, row(kst(16), 0, BreakKind.ZEP_EXIT, open_=True))
    assert evidence(early, 10) == "12/10(목) 14:05 · 16:00 ZEP 퇴장 후 돌아오지 않음"
    assert evidence(history(HistoryType.DAILY_BREAK_EXCEEDED), 10) == (
        "12/10(목) 14:05 · 오늘 휴식 합계가 하루 총량을 넘음"
    )
    away = history(HistoryType.EXIT_OVER_LIMIT, row(kst(13, 30), 0, BreakKind.ZEP_EXIT, open_=True))
    assert evidence(away, 20) == "12/10(목) 14:05 · ZEP 퇴실 13:30부터 / 제한 20분"
    warned_exit = history(HistoryType.BREAK_OVER_LIMIT, row(kst(13, 30), 30, BreakKind.ZEP_EXIT))
    assert evidence(warned_exit, 20) == "12/10(목) 14:05 · ZEP 퇴실 13:30~14:00 (30분) / 제한 20분"
    assert evidence(history(HistoryType.LOW_PARTICIPATION), 10) == (
        "12/10(목) 14:05 · 미참여 시간이 소정 훈련 시간의 절반을 넘음"
    )


def test_processed_lines() -> None:
    pending = history(HistoryType.ZEP_LATE_ENTRY)
    assert processed_line(pending, None) is None
    done = {"check_status": CheckStatus.DONE, "checked_at": kst(15, 30)}
    no_fix = history(HistoryType.ZEP_LATE_ENTRY, check_result=CheckResult.NO_CORRECTION, **done)
    assert processed_line(no_fix, "김조교") == "✅ 정정 불필요 · 김조교 · 12/10(목) 15:30"
    asked = history(HistoryType.EARLY_EXIT, check_result=CheckResult.CORRECTION_REQUESTED, **done)
    assert processed_line(asked, None) == "📝 정정 요청함 · 운영진 · 12/10(목) 15:30"
    fixed = {"check_result": CheckResult.NO_CORRECTION, **done}
    counted = row(kst(13, 30), 30, BreakKind.ZEP_EXIT, counted=True)
    rest = history(HistoryType.EXIT_OVER_LIMIT, counted, **fixed)
    assert processed_line(rest, "김조교") == "☕ 휴식 처리 · 김조교 · 12/10(목) 15:30"
    warned = row(kst(13, 30), 30, BreakKind.ZEP_EXIT, counted=True, seq=1)
    warn = history(HistoryType.EXIT_OVER_LIMIT, warned, **fixed)
    assert processed_line(warn, "김조교") == "☕ 휴식 처리 + 경고 · 김조교 · 12/10(목) 15:30"
    away = history(HistoryType.EXIT_OVER_LIMIT, row(kst(13, 30), 30, BreakKind.ZEP_EXIT), **fixed)
    assert processed_line(away, "김조교") == "🚫 휴식에 넣지 않음 · 김조교 · 12/10(목) 15:30"
    keep = history(HistoryType.BREAK_OVER_LIMIT, row(kst(13), 25, seq=1), **fixed)
    assert processed_line(keep, "김조교") == "⚠️ 경고 유지 · 김조교 · 12/10(목) 15:30"
    cancel = history(HistoryType.BREAK_OVER_LIMIT, row(kst(13), 25, canceled=True), **fixed)
    assert processed_line(cancel, "김조교") == "↩️ 경고 취소 · 김조교 · 12/10(목) 15:30"
    followed = history(
        HistoryType.EXIT_OVER_LIMIT,
        row(kst(17), 110, BreakKind.ZEP_EXIT),
        check_result=CheckResult.EARLY_EXIT_FOLLOWED,
        **done,
    )
    assert processed_line(followed, None) == "➡️ 조기 퇴실로 이어짐 · 12/10(목) 15:30"


def test_render_pending_has_link_button_and_tags() -> None:
    record = history(HistoryType.ZEP_LATE_ENTRY)
    message = render(context(record))
    assert message.text == "ZEP 입실 지연 · 홍길동 (AIG 7기)"
    assert message.blocks[0]["text"]["text"] == "🟠 *ZEP 입실 지연* · 홍길동 (AIG 7기)"
    assert message.blocks[1]["elements"][0]["text"].endswith("담당: <@U1> <@U2>")
    actions = message.blocks[2]
    assert actions["type"] == "actions"
    assert actions["block_id"] == f"history:{record.id}"
    no_fix, link = actions["elements"]
    assert (no_fix["action_id"], no_fix["value"]) == (
        ACTION_NO_CORRECTION,
        f"{record.cohort_id}:{record.id}",
    )
    assert link["url"] == "https://bo.example/admin/attendance/corrections?history=1"


def test_buttons_by_type() -> None:
    exit_row = row(kst(13, 30), 30, BreakKind.ZEP_EXIT)
    message = render(context(history(HistoryType.EXIT_OVER_LIMIT, exit_row)))
    ids = [b["action_id"] for b in message.blocks[2]["elements"]]
    assert ids == [
        ACTION_BREAK,
        ACTION_BREAK_WARNING,
        ACTION_NOT_BREAK,
        "attendance_correction_open",
    ]
    over = history(HistoryType.BREAK_OVER_LIMIT, row(kst(13), 25, seq=1))
    assert check_actions(over) == (ACTION_KEEP_WARNING, ACTION_CANCEL_WARNING)
    away = history(HistoryType.BREAK_OVER_LIMIT, row(kst(13), 30, BreakKind.ZEP_EXIT))
    assert check_actions(away) == (ACTION_CANCEL_WARNING,)  # 휴식에 넣지 않은 ZEP 퇴실
    camera = row(kst(13, 30), 20)  # 카메라 OFF 구간은 휴식 처리 대상이 아님
    assert check_actions(history(HistoryType.REENTRY, camera)) == (ACTION_NO_CORRECTION,)
    assert check_actions(history(HistoryType.EARLY_EXIT, exit_row)) == (ACTION_NO_CORRECTION,)


def test_action_value_round_trip() -> None:
    record = history(HistoryType.EARLY_EXIT)
    assert parse_action_value(f"{record.cohort_id}:{record.id}") == (record.cohort_id, record.id)
    assert parse_action_value("x:y") is None
    assert parse_action_value("") is None


def test_check_modal_round_trip() -> None:
    request = CheckRequest(ACTION_BREAK_WARNING, uuid.uuid4(), uuid.uuid4(), "C1")
    view = check_modal(request, "*ZEP 퇴실 제한 초과* · 홍길동 (AIG 7기)")
    assert view["callback_id"] == CHECK_CALLBACK
    assert view["title"]["text"] == "휴식 + 경고"
    assert view["blocks"][1]["block_id"] == MEMO_BLOCK
    assert view["blocks"][1]["element"]["max_length"] == 1000
    assert parse_check_request(view["private_metadata"]) == request
    assert parse_check_request("{}") is None
    assert parse_check_request("not json") is None
    other = view["private_metadata"].replace(ACTION_BREAK_WARNING, "delete_all")
    assert parse_check_request(other) is None


def test_render_processed_replaces_buttons_with_line() -> None:
    record = history(
        HistoryType.ZEP_LATE_ENTRY,
        check_status=CheckStatus.DONE,
        check_result=CheckResult.NO_CORRECTION,
        checked_at=kst(15),
    )
    message = render(context(record, assistant_slack_ids=[], checked_by_name="김조교"))
    assert message.blocks[0]["text"]["text"].startswith("⚪ ")
    assert "담당" not in message.blocks[1]["elements"][0]["text"]
    assert [b["type"] for b in message.blocks] == ["section", "context", "context"]
    assert message.blocks[2]["elements"][0]["text"] == "✅ 정정 불필요 · 김조교 · 12/10(목) 15:00"


def test_summary_caps_students_and_counts_rest() -> None:
    day = date(2026, 12, 9)
    records = [
        HistoryRecord(
            id=uuid.uuid4(),
            cohort_id=uuid.uuid4(),
            student_id=uuid.uuid4(),
            attend_date=day,
            type=HistoryType.NO_PARTICIPATION,
            occurred_at=datetime(2026, 12, 9, 18, 50, tzinfo=KST),
            needs_check=True,
            check_status=CheckStatus.PENDING,
        )
        for _ in range(MAX_STUDENTS + 2)
    ]
    message = render_summary(
        SummaryContext(
            day=day,
            cohort_label="AIG 7기",
            pending=records,
            student_names={},
            past_pending=0,
            break_limit_minutes=10,
            tag_slack_ids=(),
            histories_url="https://bo.example/h",
        )
    )
    sections = [b for b in message.blocks if b["type"] == "section"]
    assert len(sections) == 1 + MAX_STUDENTS
    assert len(message.blocks) <= 50
    notes = [b["elements"][0]["text"] for b in message.blocks if b["type"] == "context"]
    assert notes[-1] == "외 2명은 히스토리 화면에서 확인하세요."
    assert "종일 미참여 · 18:50" in sections[1]["text"]["text"]
