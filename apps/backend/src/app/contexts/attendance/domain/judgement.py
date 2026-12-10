"""판정 구분과 상태 (decisions T20·T23, 계획 §4 `judgement.py`).

- 입실: 입실 시간 + 지각 유예까지는 정상 입실(정상), 넘으면 지각 입실(확인 필요).
- 미입실·조기 퇴실은 확인 필요, 정상 퇴실·정상 휴식은 정상.
- 휴식 초과: 행정 처리 기준(`admin_basis`)으로 고른 쪽 초과는 조치 필요, 다른 쪽은 확인 필요,
  한 휴식이 둘 다 넘으면 조치 필요. 구분은 더 무거운 쪽(총량 초과 > 회당 초과 > 정상 휴식).
- 초과는 제한보다 **클 때**다(제한과 같으면 아직 정상).
- 휴식 분은 올림한다. 20분 0.5초도 21분이라 구분(제한 20분 초과)과 분 값이 어긋나지 않는다.
"""

import math
from datetime import datetime, timedelta

from app.contexts.attendance.domain.enums import AdminBasis, LogCategory, LogStatus
from app.contexts.attendance.domain.schedule import DaySchedule

_MINUTE = timedelta(minutes=1)


def entry_category(schedule: DaySchedule, at: datetime) -> LogCategory:
    return LogCategory.NORMAL_ENTRY if at <= schedule.late_deadline else LogCategory.LATE_ENTRY


def status_of(category: LogCategory) -> LogStatus:
    """휴식 초과가 아닌 구분의 상태."""
    if category in (LogCategory.LATE_ENTRY, LogCategory.NO_ENTRY, LogCategory.EARLY_EXIT):
        return LogStatus.CHECK_REQUIRED
    if category in (LogCategory.BREAK_OVER_LIMIT, LogCategory.DAILY_BREAK_OVER_LIMIT):
        raise ValueError("휴식 초과의 상태는 break_status로 정한다")
    return LogStatus.NORMAL


def break_category(*, over_break: bool, over_daily: bool) -> LogCategory:
    if over_daily:
        return LogCategory.DAILY_BREAK_OVER_LIMIT
    if over_break:
        return LogCategory.BREAK_OVER_LIMIT
    return LogCategory.NORMAL_BREAK


def break_status(*, over_break: bool, over_daily: bool, basis: AdminBasis) -> LogStatus:
    if over_break and over_daily:
        return LogStatus.ACTION_REQUIRED
    if over_break:
        return (
            LogStatus.ACTION_REQUIRED if basis is AdminBasis.PER_BREAK else LogStatus.CHECK_REQUIRED
        )
    if over_daily:
        return (
            LogStatus.ACTION_REQUIRED
            if basis is AdminBasis.DAILY_TOTAL
            else LogStatus.CHECK_REQUIRED
        )
    return LogStatus.NORMAL


def minutes(value: timedelta) -> int:
    """휴식 분 (올림)."""
    return math.ceil(value / _MINUTE)
