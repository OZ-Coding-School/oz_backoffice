"""감시일과 감시 구간 (decisions T19·T20, 계획 §4 `schedule.py`).

- 감시일: 수업 요일(ISO 1=월~7=일)이고 공휴일·휴강일이 아닌 날.
- 수강생 감시 제외: 수강 중이 아니거나 일시 제외 기간(시작일~끝날, 끝날이 없으면 계속) 안.
- 감시 구간: `입실 시간 + 지각 유예` ~ `퇴실 시간`에서 점심을 뺀 시간. 휴식은 이 안의 시간만 센다.
- 조기 퇴실의 재입실 대기: 입실 시간 전과 점심을 빼고 센다. 퇴실 시간 이후는 시계 그대로(T34).

하루 중 시각은 한국 시각의 '자정부터 지난 분'으로 설정에 있고, 여기서 그날의 UTC 시각으로 바꾼다.
"""

from collections.abc import Collection
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from app.contexts.attendance.domain.settings import AttendanceSettings
from app.shared.time import KST


def is_monitoring_day(
    settings: AttendanceSettings, day: date, public_holidays: Collection[date]
) -> bool:
    return (
        day.isoweekday() in settings.class_days
        and day not in public_holidays
        and day not in settings.closed_days
    )


def is_paused(paused_from: date | None, paused_until: date | None, day: date) -> bool:
    if paused_from is None or day < paused_from:
        return False
    return paused_until is None or day <= paused_until


def at_minute(day: date, minute: int) -> datetime:
    """그날 한국 시각 `minute`(0~1440)을 시각으로. 1440은 다음 날 0시."""
    return datetime.combine(day, time(0), tzinfo=KST) + timedelta(minutes=minute)


@dataclass(frozen=True, slots=True)
class DaySchedule:
    """한 기수의 하루 시각들 (tz-aware)."""

    day: date
    entry: datetime  # 입실 시간
    late_deadline: datetime  # 입실 시간 + 지각 유예 (= 감시 구간 시작, 미입실 판정 시각)
    exit: datetime  # 퇴실 시간 (= 감시 구간 끝)
    lunch_start: datetime
    lunch_end: datetime
    reentry_wait: timedelta
    break_limit: timedelta  # 회당
    daily_break_limit: timedelta  # 하루 총량

    @classmethod
    def of(cls, settings: AttendanceSettings, day: date) -> "DaySchedule":
        return cls(
            day=day,
            entry=at_minute(day, settings.entry_minute),
            late_deadline=at_minute(day, settings.entry_minute + settings.late_grace_minutes),
            exit=at_minute(day, settings.exit_minute),
            lunch_start=at_minute(day, settings.lunch_start_minute),
            lunch_end=at_minute(day, settings.lunch_end_minute),
            reentry_wait=timedelta(minutes=settings.reentry_wait_minutes),
            break_limit=timedelta(minutes=settings.break_limit_minutes),
            daily_break_limit=timedelta(minutes=settings.daily_break_limit_minutes),
        )

    def segments(self) -> tuple[tuple[datetime, datetime], ...]:
        """감시 구간에서 점심을 뺀 조각들 (시간순, 비어 있는 조각 없음)."""
        start, end = self.late_deadline, self.exit
        lunch_start, lunch_end = max(self.lunch_start, start), min(self.lunch_end, end)
        if lunch_start >= lunch_end:
            return ((start, end),)
        pieces = ((start, lunch_start), (lunch_end, end))
        return tuple(p for p in pieces if p[0] < p[1])

    def in_window(self, at: datetime) -> bool:
        """감시 구간 안(점심 제외)인지. 조각은 [시작, 끝)."""
        return any(s <= at < e for s, e in self.segments())

    def counted(self, start: datetime, end: datetime) -> timedelta:
        """[start, end) 중 감시 구간 안(점심 제외)에 든 시간."""
        total = timedelta()
        for s, e in self.segments():
            lo, hi = max(s, start), min(e, end)
            if lo < hi:
                total += hi - lo
        return total

    def reach(self, start: datetime, already: timedelta, limit: timedelta) -> datetime | None:
        """`start`부터 감시 구간 안 시간이 쌓여 `already + 쌓인 시간`이 `limit`에 닿는 시각
        (다음 확인 시각 `due`). 이미 `limit` 이상이면 `start` 이후 첫 구간 시각. 오늘 구간 안에서
        닿지 않으면 None. 초과 여부는 `limit`보다 클 때다(닿은 순간은 아직 초과가 아님)."""
        need = limit - already
        for s, e in self.segments():
            lo = max(s, start)
            if lo >= e:
                continue
            if need <= timedelta():
                return lo
            if lo + need <= e:
                return lo + need
            need -= e - lo
        return None

    def reentry_deadline(self, exited_at: datetime) -> datetime:
        """`exited_at`에 나간 수강생이 이 시각까지 돌아오면 조기 퇴실이 아니다(T34).

        입실 시간 전과 점심시간은 대기 시간에 넣지 않는다. 예: 11:45 퇴장, 점심 11:50~12:50,
        대기 10분 → 11:50까지 5분 + 12:50부터 5분 = 12:55. 퇴실 시간 이후는 시계 그대로.
        """
        lunch_start, lunch_end = max(self.lunch_start, self.entry), max(self.lunch_end, self.entry)
        counting: list[tuple[datetime, datetime | None]] = []
        if lunch_start < lunch_end:
            counting.append((self.entry, lunch_start))
            counting.append((lunch_end, None))
        else:
            counting.append((self.entry, None))
        need = self.reentry_wait
        for start, end in counting:
            lo = max(start, exited_at)
            if end is None or lo + need <= end:
                return lo + need
            if lo < end:
                need -= end - lo
        raise AssertionError("마지막 조각은 끝이 없다")  # pragma: no cover
