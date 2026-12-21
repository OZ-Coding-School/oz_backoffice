"""수강생 출결 상세 계산 (AT-14d, decisions T70)."""

import uuid
from datetime import datetime, timedelta

import pytest

from app.contexts.attendance.domain.correction import CorrectionStatus
from app.contexts.attendance.domain.enums import BreakKind, HistoryType
from app.contexts.attendance.domain.hrd_sync import HrdDayValues
from app.contexts.attendance.domain.state import IntervalRow
from app.contexts.attendance.domain.student_detail import (
    HistoryRef,
    Segment,
    SegmentKind,
    break_stats,
    camera_segments,
    correction_mark,
    day_break_count,
    day_break_minutes,
    hrd_counts,
    warning_count,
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
    counted: bool = False,
    seq: int | None = None,
    canceled: bool = False,
) -> IntervalRow:
    return IntervalRow(
        id=uuid.uuid4(),
        kind=kind,
        started_at=start,
        start=None,
        ended_at=None if open_ else start + timedelta(minutes=minutes),
        minutes=minutes,
        counted_as_break=counted,
        over_limit_seq=seq,
        warning_canceled=canceled,
    )


def ref(kind: HistoryType, when: datetime) -> HistoryRef:
    return HistoryRef(id=uuid.uuid4(), type=kind, occurred_at=when)


def test_break_totals_count_camera_off_and_counted_exits() -> None:
    rows = [
        row(BreakKind.CAMERA_OFF, at(11), 20),
        row(BreakKind.ZEP_EXIT, at(14), 8, counted=True),
        row(BreakKind.ZEP_EXIT, at(15), 37),  # 휴식에 넣지 않음
    ]
    assert day_break_minutes(rows) == 28
    assert day_break_count(rows) == 2


def test_warning_count_skips_canceled() -> None:
    rows = [
        row(BreakKind.CAMERA_OFF, at(11), 18, seq=1),
        row(BreakKind.CAMERA_OFF, at(13), 15, seq=None, canceled=True),
        row(BreakKind.ZEP_EXIT, at(15), 30, seq=2),
        row(BreakKind.CAMERA_OFF, at(16), 5),
    ]
    assert warning_count(rows) == 2


def test_zep_sessions_pair_entries_and_exits() -> None:
    histories = [
        ref(HistoryType.READY, at(9, 58)),
        ref(HistoryType.MID_EXIT, at(15, 5)),
        ref(HistoryType.FIRST_ENTRY, at(9, 52)),
        ref(HistoryType.REENTRY, at(15, 40)),
    ]
    assert zep_sessions(histories) == [
        Segment(SegmentKind.ZEP_ONLINE, at(9, 52), at(15, 5)),
        Segment(SegmentKind.ZEP_ONLINE, at(15, 40), None),
    ]
    closed = [ref(HistoryType.FIRST_ENTRY, at(9)), ref(HistoryType.EXIT, at(19))]
    assert zep_sessions(closed) == [Segment(SegmentKind.ZEP_ONLINE, at(9), at(19))]
    assert zep_sessions([ref(HistoryType.EXIT, at(9))]) == []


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


def test_correction_mark_priority() -> None:
    assert correction_mark([]) is None
    assert correction_mark([CorrectionStatus.CANCELED]) is None
    assert correction_mark([CorrectionStatus.NOT_REFLECTED]) is CorrectionStatus.NOT_REFLECTED
    assert (
        correction_mark([CorrectionStatus.REFLECTED, CorrectionStatus.NOT_REFLECTED])
        is CorrectionStatus.REFLECTED
    )
    assert (
        correction_mark([CorrectionStatus.REFLECTED, CorrectionStatus.PENDING])
        is CorrectionStatus.PENDING
    )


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
