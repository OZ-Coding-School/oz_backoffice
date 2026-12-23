"""수강생 출결 상세: 월 달력·요약과 고른 날의 하루 흐름 (decisions T70, 계획 AT-14d).

화면(FA-4)이 판정하지 않도록 저장된 값만으로 서버가 계산한다.

- 하루 휴식: 휴식 구간(퇴장·카메라 OFF 하나, T84) 분의 합(수업 시간 안, 올림 — 행의 `minutes`).
  횟수도 같은 구간 수다. 하루 제한은 HRD QR 입실 기준 1일 휴식 제한.
- 하루 흐름(T94 ②): 입장·퇴장 히스토리는 없다. ZEP 접속은 'ZEP 입실 완료'부터 정규 일정 종료까지에서
  ZEP 퇴장으로 시작한 휴식을 뺀 나머지다(카메라 OFF로 시작해 나갔다 온 휴식은 나간 시각을 몰라
  접속으로 둔다). 카메라 ON은 수강 준비 완료부터 휴식 구간을 뺀 나머지이고, 마지막 ZEP 접속이
  끝난 때 끝난다. 끝을 모르면(진행 중) `end`가 None이다.
"""

import uuid
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum

from app.contexts.attendance.domain.day_note import DayNote
from app.contexts.attendance.domain.enums import BreakKind, HistoryType, WarningDecision
from app.contexts.attendance.domain.hrd_sync import HrdDayValues
from app.contexts.attendance.domain.state import IntervalRow


class SegmentKind(StrEnum):
    ZEP_ONLINE = "ZEP_ONLINE"  # ZEP 접속
    CAMERA_ON = "CAMERA_ON"  # 카메라 ON (수강 준비 완료 뒤)
    CAMERA_OFF = "CAMERA_OFF"  # 휴식 (카메라 OFF)
    ZEP_EXIT = "ZEP_EXIT"  # 수업 중 ZEP 퇴실


@dataclass(frozen=True, slots=True)
class Segment:
    kind: SegmentKind
    start: datetime
    end: datetime | None  # 모르면 None (진행 중·기록 없음)


@dataclass(frozen=True, slots=True)
class HistoryRef:
    id: uuid.UUID
    type: HistoryType
    occurred_at: datetime
    break_id: uuid.UUID | None = None


def day_break_minutes(rows: Iterable[IntervalRow]) -> int:
    return sum(r.minutes for r in rows)


def day_break_count(rows: Iterable[IntervalRow]) -> int:
    return sum(1 for r in rows if r.minutes > 0)


def warning_count(rows: Iterable[IntervalRow]) -> int:
    """경고 수 (1회 휴식 초과 중 경고 처리한 휴식)."""
    return sum(r.warning_decision is WarningDecision.WARNED for r in rows)


def warning_sequence(warned: Iterable[tuple[uuid.UUID, datetime]]) -> dict[uuid.UUID, int]:
    """그달 경고 처리한 휴식마다 결정 시점 기준 그달 몇 번째 경고인지 (결정 시각순, T93).

    `warned`는 그달 경고 처리한 휴식의 (id, 결정 시각)이다.
    """
    ordered = sorted(warned, key=lambda w: (w[1], w[0]))
    return {break_id: i for i, (break_id, _) in enumerate(ordered, start=1)}


def overflow_started_at(histories: Iterable[HistoryRef]) -> dict[uuid.UUID, datetime]:
    """휴식마다 1일 휴식 제한을 넘어 훈련 불참이 시작된 시각 (T93).

    그 휴식을 근거로 한 '1일 휴식 제한 초과' 히스토리의 시각이다.
    """
    out: dict[uuid.UUID, datetime] = {}
    for h in histories:
        if h.type is not HistoryType.DAILY_BREAK_OVER or h.break_id is None:
            continue
        if h.break_id not in out or h.occurred_at < out[h.break_id]:
            out[h.break_id] = h.occurred_at
    return out


def zep_sessions(
    entered_at: datetime | None, rows: Sequence[IntervalRow], end: datetime | None
) -> list[Segment]:
    """ZEP 접속 구간: ZEP 입실 완료부터 `end`(정규 일정 종료, 진행 중이면 None)까지에서
    ZEP 퇴장으로 시작한 휴식을 뺀 나머지."""
    if entered_at is None:
        return []
    out: list[Segment] = []
    cursor: datetime | None = entered_at
    for row in sorted(rows, key=lambda r: r.started_at):
        if cursor is None:
            return out
        if row.kind is not BreakKind.ZEP_EXIT:
            continue
        if row.ended_at is not None and row.ended_at <= cursor:
            continue
        if row.started_at > cursor:
            out.append(Segment(SegmentKind.ZEP_ONLINE, cursor, row.started_at))
        cursor = row.ended_at
    if cursor is not None and (end is None or end > cursor):
        out.append(Segment(SegmentKind.ZEP_ONLINE, cursor, end))
    return out


def camera_segments(
    ready_at: datetime | None, rows: Sequence[IntervalRow], sessions: Sequence[Segment]
) -> list[Segment]:
    """카메라 ON 구간: 수강 준비 완료부터 휴식·ZEP 퇴실 구간을 뺀 나머지."""
    if ready_at is None:
        return []
    out: list[Segment] = []
    cursor: datetime | None = ready_at
    for row in sorted(rows, key=lambda r: r.started_at):
        if cursor is None:
            break
        if row.ended_at is not None and row.ended_at <= cursor:
            continue
        if row.started_at > cursor:
            out.append(Segment(SegmentKind.CAMERA_ON, cursor, row.started_at))
        cursor = row.ended_at
    if cursor is not None:
        last = sessions[-1] if sessions else None
        end = last.end if last is not None else None
        if end is None or end > cursor:
            out.append(Segment(SegmentKind.CAMERA_ON, cursor, end))
    return out


def break_segments(rows: Sequence[IntervalRow]) -> list[Segment]:
    return [
        Segment(SegmentKind(r.kind.value), r.started_at, r.ended_at)
        for r in sorted(rows, key=lambda r: r.started_at)
    ]


@dataclass(frozen=True, slots=True)
class HrdCount:
    code: str | None
    name: str
    count: int


def hrd_counts(values: Iterable[HrdDayValues]) -> list[HrdCount]:
    """HRD 출결 이름별 일수 (코드순, 코드 없는 휴가 등은 뒤로)."""
    counter: Counter[tuple[str | None, str]] = Counter()
    for v in values:
        if v.status_name:
            counter[(v.status_code, v.status_name)] += 1
    ordered = sorted(counter.items(), key=lambda kv: (kv[0][0] is None, kv[0][0] or "", kv[0][1]))
    return [HrdCount(code, name, n) for (code, name), n in ordered]


@dataclass(frozen=True, slots=True)
class BreakStats:
    average: int | None  # 입실 완료한 수업일 평균 (반올림), 그런 날이 없으면 None
    maximum: int | None


def break_stats(daily: Sequence[int]) -> BreakStats:
    if not daily:
        return BreakStats(None, None)
    n = len(daily)
    return BreakStats((2 * sum(daily) + n) // (2 * n), max(daily))  # 반올림 (0.5는 올림)


@dataclass(frozen=True, slots=True)
class MonthRecords:
    """수강생 한 명의 그달 저장 값 (날짜별)."""

    hrd: dict[date, HrdDayValues]
    pending: dict[date, int]  # 경고 결정 대기 휴식 수
    pending_total: int  # 날짜 무관 경고 결정 대기 수
    ready_at: dict[date, datetime]
    breaks: dict[date, list[IntervalRow]]
    note_counts: dict[date, int] = field(default_factory=dict)  # 날짜별 메모 수 (T90 ⑥)


@dataclass(frozen=True, slots=True)
class DayRecords:
    hrd: HrdDayValues | None
    hrd_fetched_at: datetime | None
    histories: list[HistoryRef]
    breaks: list[IntervalRow]
    notes: list[DayNote] = field(default_factory=list)  # 쓴 순서 (T90 ⑥)
    # 그날이 든 달에 경고 처리한 휴식의 (id, 결정 시각) (T93)
    month_warned: list[tuple[uuid.UUID, datetime]] = field(default_factory=list)
    # 휴식마다 1회 휴식 초과 DM을 보낸 시각 (보낸 것만, T93)
    over_limit_dm_sent_at: dict[uuid.UUID, datetime] = field(default_factory=dict)
