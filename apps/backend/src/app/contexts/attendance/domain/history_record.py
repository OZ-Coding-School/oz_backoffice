"""출결 히스토리 목록 조건·한 행 (재설계 계획 §4, T82 ②).

확인 상태는 없앴고(T82) 묶음(기록·입실 점검·알림·정정 필요)으로 거른다. 1회 휴식 제한 초과의
경고 결정은 근거 휴식 행에 있다.
"""

import uuid
from dataclasses import dataclass
from datetime import date, datetime

from app.contexts.attendance.domain.enums import HistoryGroup, HistoryType
from app.contexts.attendance.domain.state import IntervalRow, SlackRef


@dataclass(frozen=True, slots=True)
class HistoryQuery:
    """히스토리 목록 조건. 정렬은 일이 생긴 시각 최신순, 커서는 마지막 항목 id."""

    start: date | None = None
    end: date | None = None
    student_id: uuid.UUID | None = None
    types: tuple[HistoryType, ...] = ()
    group: HistoryGroup | None = None  # 없으면 전체
    before: uuid.UUID | None = None
    limit: int = 50


@dataclass(frozen=True, slots=True)
class HistoryRecord:
    """`attendance_histories` 한 행과 근거 휴식."""

    id: uuid.UUID
    cohort_id: uuid.UUID
    student_id: uuid.UUID
    attend_date: date
    type: HistoryType
    occurred_at: datetime
    message: SlackRef | None = None
    interval: IntervalRow | None = None  # 근거 휴식
