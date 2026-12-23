"""출결 히스토리 목록 조건·한 행 (재설계 계획 §4·§7, T82 ②·T94).

히스토리는 유형 10가지이고 묶음은 없다(T94 ⑥). 목록 항목에는 그 히스토리로 보낸 알림(Slack·DM)과
운영진이 확인할 일(확인 필요)을 함께 준다. 1회 휴식 제한 초과의 경고 결정은 근거 휴식 행에 있고,
그달 두 번째 경고부터 외출 처리 대상이다(T94 ④).
"""

import uuid
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum

from app.contexts.attendance.domain.enums import DeliveryKind, DeliveryStatus, HistoryType
from app.contexts.attendance.domain.state import IntervalRow, SlackRef


class HistoryCheck(StrEnum):
    """운영진이 확인할 일 (T94 ⑥). 할 일이 있는 유형만."""

    WARNING_DECISION = "WARNING_DECISION"  # 1회 휴식 제한 초과: 경고 결정 (근거 휴식의 결정 상태)
    HRD_CHECK = "HRD_CHECK"  # 결석 기준 초과·미퇴실: HRD 확인 필요


_CHECKS = {
    HistoryType.BREAK_OVER_LIMIT: HistoryCheck.WARNING_DECISION,
    HistoryType.ABSENCE_TARGET: HistoryCheck.HRD_CHECK,
    HistoryType.NO_CHECKOUT: HistoryCheck.HRD_CHECK,
}


def history_check(type_: HistoryType) -> HistoryCheck | None:
    return _CHECKS.get(type_)


@dataclass(frozen=True, slots=True)
class HistoryQuery:
    """히스토리 목록 조건. 정렬은 일이 생긴 시각 최신순, 커서는 마지막 항목 id."""

    start: date | None = None
    end: date | None = None
    student_id: uuid.UUID | None = None
    types: tuple[HistoryType, ...] = ()
    before: uuid.UUID | None = None
    limit: int = 50


@dataclass(frozen=True, slots=True)
class HistoryDelivery:
    """그 히스토리로 보낸 알림 하나 (Slack 즉시 알림·수강생 DM)."""

    kind: DeliveryKind
    notice: str | None  # 알림 종류 (`SlackAlertKind`·`DmKind` 값)
    status: DeliveryStatus
    sent_at: datetime | None  # 보낸 시각 (보내지 않았으면 없음)


@dataclass(frozen=True, slots=True)
class HistoryRecord:
    """`attendance_histories` 한 행과 근거 휴식·알림."""

    id: uuid.UUID
    cohort_id: uuid.UUID
    student_id: uuid.UUID
    attend_date: date
    type: HistoryType
    occurred_at: datetime
    message: SlackRef | None = None
    interval: IntervalRow | None = None  # 근거 휴식
    # 근거 휴식이 경고 처리면 그달 몇 번째 경고인지 (결정 시각순, 2 이상이면 외출 처리 대상)
    warning_order: int | None = None
    deliveries: tuple[HistoryDelivery, ...] = ()
