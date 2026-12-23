"""알림·DM 값 모으기 (R-3a). Slack 알림과 수강생 DM이 같이 쓴다."""

import uuid
from datetime import date, datetime, timedelta

from app.contexts.attendance.domain.history_record import HistoryRecord
from app.contexts.attendance.domain.notices import NoticeValues, day_values, notice_values
from app.contexts.attendance.domain.repositories import HistoryStore
from app.contexts.attendance.domain.schedule import DaySchedule
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.attendance.domain.state import minutes


async def load_values(
    histories: HistoryStore,
    history: HistoryRecord,
    settings: AttendanceSettings,
    *,
    with_warnings: bool = False,
) -> NoticeValues:
    """히스토리가 생긴 날 기록으로 값을 채운다.

    1일 휴식 제한은 그날 일자 행 값(HRD 입실로 다시 계산된 값), 없으면 정시 입실 기준.
    `with_warnings`면 그달 경고 처리 수도 센다(1회 초과 알림).
    """
    day = history.attend_date
    schedule = DaySchedule.of(settings, day)
    daily_limit = await histories.daily_break_limit(history.student_id, day)
    if daily_limit is None:
        daily_limit = minutes(schedule.daily_break_allowance(None))
    warnings = 0
    if with_warnings:
        first = day.replace(day=1)
        last = (first + timedelta(days=32)).replace(day=1) - timedelta(days=1)
        warnings = await histories.warning_count(history.student_id, first, last)
    return notice_values(
        history,
        schedule,
        daily_limit=daily_limit,
        intervals=await histories.day_intervals(history.student_id, day),
        monthly_warnings=warnings,
    )


async def load_day_values(
    histories: HistoryStore,
    student_id: uuid.UUID,
    day: date,
    at: datetime,
    settings: AttendanceSettings,
) -> NoticeValues:
    """히스토리 없는 DM(입실 점검, T94 ③)의 값. 휴식 값은 없다."""
    schedule = DaySchedule.of(settings, day)
    daily_limit = await histories.daily_break_limit(student_id, day)
    if daily_limit is None:
        daily_limit = minutes(schedule.daily_break_allowance(None))
    return day_values(schedule, at=at, daily_limit=daily_limit)
