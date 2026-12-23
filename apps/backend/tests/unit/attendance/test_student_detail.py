"""수강생 출결 상세 계산 (AT-14d·재설계 R-2, decisions T70·T80·T84)."""

import uuid
from datetime import datetime, timedelta

import pytest

from app.contexts.attendance.domain.enums import BreakKind, HistoryType, WarningDecision
from app.contexts.attendance.domain.hrd_sync import HrdDayValues
from app.contexts.attendance.domain.state import IntervalRow
from app.contexts.attendance.domain.student_detail import (
    HistoryRef,
    Segment,
    SegmentKind,
    break_stats,
    camera_segments,
    day_break_count,
    day_break_minutes,
    hrd_counts,
    overflow_started_at,
    warning_count,
    warning_sequence,
    zep_sessions,
)
from app.shared.time import KST

pytestmark = pytest.mark.unit


def at(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, 17, hour, minute, tzinfo=KST)


def row(
    kind: BreakKind,
    start: datetime,
    minutes: int,
    *,
    open_: bool = False,
    decision: WarningDecision | None = None,
) -> IntervalRow:
    return IntervalRow(
        id=uuid.uuid4(),
        kind=kind,
        started_at=start,
        start=None,
        ended_at=None if open_ else start + timedelta(minutes=minutes),
        minutes=minutes,
        warning_decision=decision,
    )


def ref(kind: HistoryType, when: datetime) -> HistoryRef:
    return HistoryRef(id=uuid.uuid4(), type=kind, occurred_at=when)


def test_break_totals_count_every_break() -> None:
    """퇴장·카메라 OFF 구분 없이 모두 휴식 (T80 ③). 센 시간이 없는 행은 횟수에서 뺀다."""
    rows = [
        row(BreakKind.CAMERA_OFF, at(11), 20),
        row(BreakKind.ZEP_EXIT, at(14), 8),
        row(BreakKind.ZEP_EXIT, at(15), 37),
        row(BreakKind.CAMERA_OFF, at(16), 0, open_=True),
    ]
    assert day_break_minutes(rows) == 65
    assert day_break_count(rows) == 3


def test_warning_count_only_warned() -> None:
    rows = [
        row(BreakKind.CAMERA_OFF, at(11), 28, decision=WarningDecision.WARNED),
        row(BreakKind.CAMERA_OFF, at(13), 25, decision=WarningDecision.NO_SANCTION),
        row(BreakKind.ZEP_EXIT, at(15), 30, decision=WarningDecision.PENDING),
        row(BreakKind.ZEP_EXIT, at(16), 40, decision=WarningDecision.WARNED),
        row(BreakKind.CAMERA_OFF, at(17), 5),
    ]
    assert warning_count(rows) == 2


def test_zep_sessions_from_entered_minus_zep_exit_breaks() -> None:
    """T94 ②: 입장·퇴장 히스토리 없이 ZEP 입실 완료와 ZEP 퇴장으로 시작한 휴식으로 만든다."""
    rows = [
        row(BreakKind.CAMERA_OFF, at(11), 20),  # 카메라 OFF는 접속 중
        row(BreakKind.ZEP_EXIT, at(15, 5), 35),
    ]
    assert zep_sessions(at(9, 52), rows, at(18, 50)) == [
        Segment(SegmentKind.ZEP_ONLINE, at(9, 52), at(15, 5)),
        Segment(SegmentKind.ZEP_ONLINE, at(15, 40), at(18, 50)),
    ]
    assert zep_sessions(at(9, 52), rows, None)[-1] == Segment(
        SegmentKind.ZEP_ONLINE, at(15, 40), None
    )
    # 나간 채 끝나지 않은 휴식이면 그 뒤로는 접속이 아니다
    gone = [row(BreakKind.ZEP_EXIT, at(16), 0, open_=True)]
    assert zep_sessions(at(9, 52), gone, None) == [
        Segment(SegmentKind.ZEP_ONLINE, at(9, 52), at(16))
    ]
    # 입실 전에 끝난 휴식(계산 시작부터 미접속)은 건너뛴다
    before = [row(BreakKind.ZEP_EXIT, at(10, 10), 5)]
    assert zep_sessions(at(10, 15), before, at(18, 50)) == [
        Segment(SegmentKind.ZEP_ONLINE, at(10, 15), at(18, 50))
    ]
    assert zep_sessions(None, rows, at(18, 50)) == []


def test_camera_segments_skip_breaks_and_end_with_last_session() -> None:
    rows = [
        row(BreakKind.CAMERA_OFF, at(14, 20), 18),
        row(BreakKind.ZEP_EXIT, at(15, 5), 37),
    ]
    sessions = [
        Segment(SegmentKind.ZEP_ONLINE, at(9, 52), at(15, 5)),
        Segment(SegmentKind.ZEP_ONLINE, at(15, 40), at(18, 55)),
    ]
    assert camera_segments(at(9, 58), rows, sessions) == [
        Segment(SegmentKind.CAMERA_ON, at(9, 58), at(14, 20)),
        Segment(SegmentKind.CAMERA_ON, at(14, 38), at(15, 5)),
        Segment(SegmentKind.CAMERA_ON, at(15, 42), at(18, 55)),
    ]
    assert camera_segments(None, rows, sessions) == []


def test_camera_segments_stop_at_open_break() -> None:
    rows = [row(BreakKind.CAMERA_OFF, at(9), 5), row(BreakKind.CAMERA_OFF, at(14), 0, open_=True)]
    sessions = [Segment(SegmentKind.ZEP_ONLINE, at(9, 50), None)]
    assert camera_segments(at(10), rows, sessions) == [
        Segment(SegmentKind.CAMERA_ON, at(10), at(14))
    ]


def test_hrd_counts_by_name() -> None:
    values = [
        HrdDayValues(600, 1130, "01", "출석"),
        HrdDayValues(None, None, None, "공가"),
        HrdDayValues(620, 1130, "02", "지각"),
        HrdDayValues(600, 1130, "01", "출석"),
        HrdDayValues(None, None, None, None),
    ]
    assert [(c.code, c.name, c.count) for c in hrd_counts(values)] == [
        ("01", "출석", 2),
        ("02", "지각", 1),
        (None, "공가", 1),
    ]


def test_break_stats() -> None:
    assert break_stats([]) == break_stats(())
    stats = break_stats([20, 55, 30])
    assert (stats.average, stats.maximum) == (35, 55)
    assert break_stats([20, 65]).average == 43  # 42.5 → 43
    assert break_stats([]).average is None


def test_warning_sequence_orders_by_decision_time() -> None:
    a, b, c = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    assert warning_sequence([(b, at(15)), (a, at(11)), (c, at(16))]) == {a: 1, b: 2, c: 3}
    assert warning_sequence([]) == {}


def test_overflow_started_at_takes_daily_over_history() -> None:
    brk, other = uuid.uuid4(), uuid.uuid4()
    histories = [
        HistoryRef(uuid.uuid4(), HistoryType.BREAK_OVER_LIMIT, at(16, 40), brk),
        HistoryRef(uuid.uuid4(), HistoryType.DAILY_BREAK_OVER, at(16, 42), brk),
        HistoryRef(uuid.uuid4(), HistoryType.DAILY_BREAK_OVER, at(16, 50), brk),
        HistoryRef(uuid.uuid4(), HistoryType.DAILY_BREAK_OVER, at(17, 0), None),
        HistoryRef(uuid.uuid4(), HistoryType.BREAK_END, at(17, 5), other),
    ]
    assert overflow_started_at(histories) == {brk: at(16, 42)}
