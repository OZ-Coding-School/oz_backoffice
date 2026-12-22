"""출결 히스토리 목록 조건·한 행 (decisions T53·T54 ④·T56, 계획 AT-12a).

히스토리 처리 규칙(조치 없음·휴식으로 처리·경고 취소)은 출결 재설계에서 없앴다(T82 ②, R-1).
확인 칸과 유형은 R-2에서 다시 만든다.
"""

import uuid
from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal

from app.contexts.attendance.domain.enums import CheckResult, CheckStatus, HistoryType
from app.contexts.attendance.domain.state import IntervalRow, SlackRef

CheckFilter = Literal["pending", "done", "reference"]


@dataclass(frozen=True, slots=True)
class HistoryQuery:
    """히스토리 목록 조건. 정렬은 일이 생긴 시각 최신순, 커서는 마지막 항목 id."""

    start: date | None = None
    end: date | None = None
    student_id: uuid.UUID | None = None
    types: tuple[HistoryType, ...] = ()
    check: CheckFilter | None = None  # 없으면 전체 (참고 히스토리 포함)
    before: uuid.UUID | None = None
    limit: int = 50


@dataclass(frozen=True, slots=True)
class HistoryRecord:
    """`attendance_histories` 한 행과 근거 구간."""

    id: uuid.UUID
    cohort_id: uuid.UUID
    student_id: uuid.UUID
    attend_date: date
    type: HistoryType
    occurred_at: datetime
    message: SlackRef | None = None
    interval: IntervalRow | None = None  # 근거 구간 (휴식 초과·재입실·조기 퇴실)
    needs_check: bool = False
    check_status: CheckStatus | None = None
    check_result: CheckResult | None = None
    checked_by: uuid.UUID | None = None
    checked_at: datetime | None = None
    memo: str | None = None
