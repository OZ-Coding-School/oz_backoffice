"""HRD 출결 동기화 규칙 (decisions T38·T49·T53). 순수 함수만 둔다.

- 5분 조회는 감시일의 감시 시작(일정 시작 1시간 전)부터 다음 날 0시 10분까지 그날을 조회한다.
  0시 ~ 0시 10분에는 전날을 한 번 더 받는다(자정 전 퇴실 반영).
- 일자 행의 HRD 칸은 값이 바뀐 것만 고친다.
- 정정이 반영됐는지는 출결 정정 기록과 다시 조회한 HRD 값을 비교한다(AT-12, T53).
"""

from collections.abc import Collection
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from app.contexts.attendance.domain.schedule import DaySchedule, at_minute, is_monitoring_day
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.shared.time import business_date

POLL_TAIL = timedelta(minutes=10)  # 다음 날 0시 + 10분까지 그날을 조회


@dataclass(frozen=True, slots=True)
class HrdDayValues:
    """일자 행의 HRD 칸 (분은 한국 시각 자정부터, 휴가는 코드 없음)."""

    entry_minute: int | None
    exit_minute: int | None
    status_code: str | None
    status_name: str | None


def poll_dates(
    settings: AttendanceSettings, now: datetime, public_holidays: Collection[date]
) -> list[date]:
    """지금 5분 조회할 날짜 (감시일이고 감시 시작 ~ 다음 날 0시 10분 안)."""
    today = business_date(now)
    dates = []
    for day in (today - timedelta(days=1), today):
        if not is_monitoring_day(settings, day, public_holidays):
            continue
        if DaySchedule.of(settings, day).watch_start <= now < at_minute(day, 1440) + POLL_TAIL:
            dates.append(day)
    return dates
