"""감시일과 감시 구간 (AT-5a, decisions T19·T20)."""

import uuid
from datetime import date, datetime, timedelta

import pytest

from app.contexts.attendance.domain.schedule import (
    DaySchedule,
    at_minute,
    is_monitoring_day,
    is_paused,
)
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.shared.time import KST

pytestmark = pytest.mark.unit

DAY = date(2026, 12, 10)  # 목요일


def settings(**values: object) -> AttendanceSettings:
    return AttendanceSettings(cohort_id=uuid.uuid4(), **values)  # type: ignore[arg-type]  # 테스트용 키워드


def kst(hour: int, minute: int = 0, second: int = 0) -> datetime:
    return datetime(2026, 12, 10, hour, minute, second, tzinfo=KST)


def m(minutes: float) -> timedelta:
    return timedelta(minutes=minutes)


def test_monitoring_day() -> None:
    s = settings(closed_days=(date(2026, 12, 11),))
    assert is_monitoring_day(s, DAY, set())
    assert not is_monitoring_day(s, DAY, {DAY})  # 공휴일
    assert not is_monitoring_day(s, date(2026, 12, 11), set())  # 휴강일
    assert not is_monitoring_day(s, date(2026, 12, 12), set())  # 토요일
    assert is_monitoring_day(settings(class_days=(6,)), date(2026, 12, 12), set())


def test_paused() -> None:
    assert not is_paused(None, None, DAY)
    assert not is_paused(date(2026, 12, 11), None, DAY)
    assert is_paused(DAY, DAY, DAY)
    assert is_paused(date(2026, 12, 1), None, DAY)
    assert not is_paused(date(2026, 12, 1), date(2026, 12, 9), DAY)


def test_day_schedule_and_segments() -> None:
    day = DaySchedule.of(settings(), DAY)  # 10:10 + 10분 유예, 퇴실 18:40, 점심 11:50~12:50
    assert (day.entry, day.late_deadline, day.exit) == (kst(10, 10), kst(10, 20), kst(18, 40))
    assert day.segments() == ((kst(10, 20), kst(11, 50)), (kst(12, 50), kst(18, 40)))
    assert at_minute(DAY, 1440) == datetime(2026, 12, 11, tzinfo=KST)
    assert day.in_window(kst(10, 20))
    assert not day.in_window(kst(10, 19, 59))
    assert not day.in_window(kst(12, 0))
    assert day.in_window(kst(12, 50))
    assert not day.in_window(kst(18, 40))

    # 점심이 구간 밖·걸침
    early = DaySchedule.of(settings(lunch_start_minute=9 * 60, lunch_end_minute=10 * 60 + 30), DAY)
    assert early.segments() == ((kst(10, 30), kst(18, 40)),)
    late = DaySchedule.of(settings(lunch_start_minute=19 * 60, lunch_end_minute=20 * 60), DAY)
    assert late.segments() == ((kst(10, 20), kst(18, 40)),)


def test_counted() -> None:
    day = DaySchedule.of(settings(), DAY)
    assert day.counted(kst(10, 0), kst(10, 30)) == m(10)  # 구간 시작 전은 빼고
    assert day.counted(kst(11, 40), kst(13, 0)) == m(20)  # 점심 동안 멈춤
    assert day.counted(kst(18, 30), kst(19, 0)) == m(10)  # 퇴실 뒤는 빼고
    assert day.counted(kst(12, 0), kst(12, 30)) == m(0)
    assert day.counted(kst(10, 20), kst(18, 40)) == m(90 + 350)


def test_reach() -> None:
    day = DaySchedule.of(settings(), DAY)
    limit = m(20)
    assert day.reach(kst(10, 30), m(0), limit) == kst(10, 50)
    assert day.reach(kst(11, 40), m(0), limit) == kst(13, 0)  # 점심을 건너 이어짐
    assert day.reach(kst(10, 0), m(0), limit) == kst(10, 40)  # 구간 시작부터 셈
    assert day.reach(kst(11, 30), m(0), limit) == kst(11, 50)  # 조각 끝에서 딱 닿음
    assert day.reach(kst(10, 30), m(15), limit) == kst(10, 35)  # 하루 누계 이어서
    assert day.reach(kst(12, 10), m(20), limit) == kst(12, 50)  # 이미 닿음 → 다음 구간 시작
    assert day.reach(kst(18, 30), m(0), limit) is None  # 오늘 안에 닿지 않음
    assert day.reach(kst(19, 0), m(30), limit) is None
