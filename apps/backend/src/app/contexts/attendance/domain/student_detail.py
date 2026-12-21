"""수강생 출결 상세: 월 달력·요약과 고른 날의 하루 흐름 (decisions T70, 계획 AT-14d).

화면(FA-4)이 판정하지 않도록 저장된 값만으로 서버가 계산한다.

- 하루 휴식: 카메라 OFF 구간 분 + 휴식으로 본 ZEP 퇴실 구간 분(수업 시간 안, 올림 — 행의 `minutes`).
  횟수도 같은 구간 수다. 하루 제한은 그날 입실 완료 시각 기준 하루 휴식 총량.
- 하루 흐름: ZEP 접속은 최초 입실·재입실 히스토리에서 시작해 퇴실·중도 퇴실 히스토리에서 끝난다.
  카메라 ON은 수강 준비 완료부터 휴식·ZEP 퇴실 구간을 뺀 나머지이고, 마지막 ZEP 접속이 끝난
  때 끝난다. 끝을 모르면(진행 중이거나 기록이 없음) `end`가 None이다.
- 달력 정정 표시: 그날 정정 기록 중 반영 대기가 있으면 PENDING, 없고 반영됨이 있으면 REFLECTED,
  미반영만 있으면 NOT_REFLECTED (취소된 예전 기록은 보지 않는다).
"""

import uuid
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum

from app.contexts.attendance.domain.correction import CorrectionStatus
from app.contexts.attendance.domain.enums import BreakKind, HistoryType
from app.contexts.attendance.domain.hrd_sync import HrdDayValues
from app.contexts.attendance.domain.state import IntervalRow

ZEP_STARTS = frozenset({HistoryType.FIRST_ENTRY, HistoryType.REENTRY})
ZEP_ENDS = frozenset({HistoryType.EXIT, HistoryType.MID_EXIT})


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


def counts_as_break(row: IntervalRow) -> bool:
    return row.kind is BreakKind.CAMERA_OFF or row.counted_as_break


def day_break_minutes(rows: Iterable[IntervalRow]) -> int:
    return sum(r.minutes for r in rows if counts_as_break(r))


def day_break_count(rows: Iterable[IntervalRow]) -> int:
    return sum(counts_as_break(r) for r in rows)


def warning_count(rows: Iterable[IntervalRow]) -> int:
    """경고 수 (경고 순번이 있고 취소하지 않은 구간)."""
    return sum(r.over_limit_seq is not None and not r.warning_canceled for r in rows)


def zep_sessions(histories: Sequence[HistoryRef]) -> list[Segment]:
    """ZEP 접속 구간 (입장 히스토리 → 퇴장 히스토리)."""
    out: list[Segment] = []
    opened: datetime | None = None
    for h in sorted(histories, key=lambda h: h.occurred_at):
        if h.type in ZEP_STARTS and opened is None:
            opened = h.occurred_at
        elif h.type in ZEP_ENDS and opened is not None:
            out.append(Segment(SegmentKind.ZEP_ONLINE, opened, h.occurred_at))
            opened = None
    if opened is not None:
        out.append(Segment(SegmentKind.ZEP_ONLINE, opened, None))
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


def correction_mark(statuses: Iterable[CorrectionStatus]) -> CorrectionStatus | None:
    found = set(statuses)
    for status in (
        CorrectionStatus.PENDING,
        CorrectionStatus.REFLECTED,
        CorrectionStatus.NOT_REFLECTED,
    ):
        if status in found:
            return status
    return None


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
    pending: dict[date, int]  # 확인 대기 히스토리 수
    pending_total: int  # 날짜 무관 확인 대기 수
    ready_at: dict[date, datetime]
    breaks: dict[date, list[IntervalRow]]
    corrections: dict[date, list[CorrectionStatus]]


@dataclass(frozen=True, slots=True)
class DayRecords:
    hrd: HrdDayValues | None
    hrd_fetched_at: datetime | None
    histories: list[HistoryRef]
    breaks: list[IntervalRow]
