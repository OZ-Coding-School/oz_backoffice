"""감시일과 하루 시각 계산 (AT-5a·AT-6, decisions T36·T37·T39)."""

import uuid
from datetime import date, datetime, timedelta

import pytest

from app.contexts.attendance.domain.schedule import (
    DayGuide,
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


def nine_to_six(**values: object) -> DaySchedule:
    """규정 예시: 09:00~18:00, 점심 13:40~14:40 (소정훈련시간 8시간)."""
    base: dict[str, object] = {
        "entry_minute": 9 * 60,
        "exit_minute": 18 * 60,
        "lunch_start_minute": 13 * 60 + 40,
        "lunch_end_minute": 14 * 60 + 40,
    }
    return DaySchedule.of(settings(**(base | values)), DAY)


def test_day_schedule_defaults() -> None:
    day = DaySchedule.of(settings(), DAY)  # 10:00~18:50, 점심 11:50~12:50
    assert (day.start, day.end) == (kst(10), kst(18, 50))
    assert day.watch_start == kst(9)
    assert day.entry_deadline == kst(10, 10)
    assert day.qr_check_at == kst(10, 5)
    assert day.zep_check_at == kst(10, 11)
    assert day.late_entry_from == kst(10, 11)
    assert day.normal_checkout_from == kst(18, 40)
    assert day.day_end == datetime(2026, 12, 11, tzinfo=KST)  # 23:59:59까지 QR 퇴실 정상
    assert day.break_limit == m(20)
    assert day.segments() == ((kst(10), kst(11, 50)), (kst(12, 50), kst(18, 50)))
    assert day.training_time == m(470)
    assert at_minute(DAY, 1440) == datetime(2026, 12, 11, tzinfo=KST)


def test_watch_start_not_before_midnight() -> None:
    day = DaySchedule.of(settings(entry_minute=30, exit_minute=8 * 60), DAY)
    assert day.watch_start == kst(0)


def test_entry_boundaries() -> None:
    day = nine_to_six()
    assert not day.is_late_entry(kst(9, 10, 59))  # 시작 후 10분 59초까지 정상
    assert day.is_late_entry(kst(9, 11))
    assert day.late_cutoff == kst(13)  # 12:59:59까지 지각, 13:00부터 입실 불가


def test_window_and_segments() -> None:
    day = DaySchedule.of(settings(), DAY)
    assert day.in_window(kst(10))
    assert not day.in_window(kst(9, 59, 59))  # 시작 전은 휴식 구간이 아님
    assert not day.in_window(kst(12))  # 점심
    assert day.in_window(kst(12, 50))
    assert not day.in_window(kst(18, 50))

    # 점심이 구간 밖·걸침
    early = DaySchedule.of(settings(lunch_start_minute=9 * 60, lunch_end_minute=10 * 60 + 30), DAY)
    assert early.segments() == ((kst(10, 30), kst(18, 50)),)
    late = DaySchedule.of(settings(lunch_start_minute=19 * 60, lunch_end_minute=20 * 60), DAY)
    assert late.segments() == ((kst(10), kst(18, 50)),)


def test_counted_and_remaining() -> None:
    day = DaySchedule.of(settings(), DAY)
    assert day.counted(kst(9, 50), kst(10, 10)) == m(10)  # 시작 전은 빼고
    assert day.counted(kst(11, 40), kst(13, 0)) == m(20)  # 점심 동안 멈춤
    assert day.counted(kst(18, 40), kst(19, 0)) == m(10)  # 종료 뒤는 빼고
    assert day.counted(kst(12, 0), kst(12, 30)) == m(0)
    assert day.remaining_after(kst(12, 0)) == m(360)  # 점심 중이면 점심 끝부터
    assert day.remaining_after(kst(9)) == m(470)


def test_reach() -> None:
    day = DaySchedule.of(settings(), DAY)
    limit = m(20)
    assert day.reach(kst(10, 30), m(0), limit) == kst(10, 50)
    assert day.reach(kst(11, 40), m(0), limit) == kst(13, 0)  # 점심을 건너 이어짐
    assert day.reach(kst(9, 50), m(0), limit) == kst(10, 20)  # 구간 시작부터 셈
    assert day.reach(kst(11, 30), m(0), limit) == kst(11, 50)  # 조각 끝에서 딱 닿음
    assert day.reach(kst(10, 30), m(15), limit) == kst(10, 35)  # 하루 누계 이어서
    assert day.reach(kst(12, 10), m(20), limit) == kst(12, 50)  # 이미 닿음 → 다음 구간 시작
    assert day.reach(kst(18, 40), m(0), limit) is None  # 오늘 안에 닿지 않음
    assert day.reach(kst(19, 0), m(30), limit) is None


@pytest.mark.parametrize(
    ("values", "cutoff"),
    [
        ({}, kst(13)),  # 규정 예시: 점심이 걸려 점심만큼 당김
        ({"lunch_start_minute": 12 * 60, "lunch_end_minute": 13 * 60}, kst(14)),  # 점심이 절반 앞
        ({"lunch_start_minute": 15 * 60, "lunch_end_minute": 16 * 60}, kst(13)),  # 점심이 뒤
        ({"lunch_start_minute": 10 * 60, "lunch_end_minute": 11 * 60}, kst(14)),  # 점심이 앞
        ({"lunch_start_minute": 18 * 60, "lunch_end_minute": 19 * 60}, kst(13, 30)),  # 점심 없음
    ],
)
def test_late_cutoff(values: dict[str, object], cutoff: datetime) -> None:
    assert nine_to_six(**values).late_cutoff == cutoff


def test_late_cutoff_pulls_to_lunch_start_when_half_ends_at_lunch_end() -> None:
    # 09:00~17:00, 점심 12:00~13:00 → 7시간, 절반 3시간 30분. 끝에서 거꾸로 13:30.
    day = nine_to_six(exit_minute=17 * 60, lunch_start_minute=12 * 60, lunch_end_minute=13 * 60)
    assert day.late_cutoff == kst(13, 30)
    # 09:00~18:00, 점심 13:00~14:00 → 절반 4시간이 딱 점심 끝(14:00)에서 끝남.
    # 점심 동안 남은 시간이 같으므로 13:00부터 50% 이하.
    day = nine_to_six(lunch_start_minute=13 * 60, lunch_end_minute=14 * 60)
    assert day.late_cutoff == kst(13)
    # 점심이 시작보다 앞에 붙은 경우: 남은 첫 조각의 시작
    day = nine_to_six(entry_minute=10 * 60, lunch_start_minute=9 * 60, lunch_end_minute=10 * 60)
    assert day.late_cutoff == kst(14)


@pytest.mark.parametrize(
    ("entered", "allowance"),
    [
        (None, m(80)),  # 입실 완료 전: 기본
        (kst(9, 10, 59), m(80)),  # 정상 입실: 8시간 × 10분
        (kst(10, 20), m(60)),  # 남은 6시간 40분 → 6 × 10분 (규정 예시)
        (kst(9, 11), m(70)),  # 남은 7시간 49분 → 7 × 10분
        (kst(14), m(30)),  # 점심 중이면 점심 끝부터 3시간 20분 → 30분
    ],
)
def test_daily_break_allowance(entered: datetime | None, allowance: timedelta) -> None:
    assert nine_to_six().daily_break_allowance(entered) == allowance


def test_daily_break_allowance_rounds_training_hours() -> None:
    assert DaySchedule.of(settings(), DAY).daily_break_allowance(None) == m(80)  # 7시간 50분 → 8
    s = settings(exit_minute=18 * 60 + 20)  # 7시간 20분 → 7
    assert DaySchedule.of(s, DAY).daily_break_allowance(None) == m(70)
    s = settings(exit_minute=18 * 60 + 30)  # 7시간 30분 → 8 (반올림)
    assert DaySchedule.of(s, DAY).daily_break_allowance(None) == m(80)


# ---------------------------------------------------------------- 설정 화면 '하루 흐름'
def test_day_guide_defaults() -> None:
    """기본 10:00~18:50, 점심 11:50~12:50."""
    g = DayGuide.of(settings())
    assert g.entry_deadline_minute == 10 * 60 + 10
    assert g.qr_check_minute == 10 * 60 + 5
    assert g.zep_check_minute == 10 * 60 + 11
    assert g.late_entry_from_minute == 10 * 60 + 11
    assert g.late_cutoff_minute == 14 * 60 + 55
    assert g.normal_checkout_from_minute == 18 * 60 + 40
    assert g.training_minutes == 470
    assert g.daily_break_limit_minutes == 80  # 7시간 50분 → 8시간 반올림
    assert g.break_until_minute == 18 * 60 + 50
    assert g.end_summary_minute == 18 * 60 + 51  # T89
    assert g.no_checkout_share_minute == 9 * 60


def test_day_guide_lunch_pulls_cutoff_and_edges() -> None:
    g = DayGuide.of(
        settings(
            entry_minute=9 * 60,
            exit_minute=18 * 60,
            lunch_start_minute=13 * 60 + 40,
            lunch_end_minute=14 * 60 + 40,
        )
    )
    assert g.late_cutoff_minute == 13 * 60  # 딱 맞으면 점심 시작 앞으로 당김
    # ZEP 입실 점검은 HRD 입실 QR 마감 뒤 분 (T80)
    assert g.zep_check_minute == g.late_entry_from_minute == 9 * 60 + 11
    assert g.training_minutes == 480
    assert g.daily_break_limit_minutes == 80

    late = DayGuide.of(settings(entry_minute=30, exit_minute=24 * 60))
    assert late.end_summary_minute == 24 * 60 + 1  # 종료가 24:00이면 다음 날 00:01


def test_zep_check_is_after_hrd_entry_deadline() -> None:
    """T80: ZEP 입실 점검은 HRD 입실 QR 마감(시작 + 10분) 뒤 분."""
    g = DayGuide.of(settings(entry_minute=10 * 60))
    assert g.late_entry_from_minute == g.zep_check_minute == 10 * 60 + 11


def test_break_start() -> None:
    """휴식 계산 시작 (T80 ④·T84 ②): 미연결은 정상 입실 마감, 연결은 QR 입실을 받은 뒤."""
    day = DaySchedule.of(settings(), DAY)
    assert day.break_start(False, None) == kst(10, 10)
    assert day.break_start(True, None) is None
    assert day.break_start(True, kst(9, 50)) == kst(10, 10)  # 정상 입실이면 마감부터
    assert day.break_start(True, kst(10, 30)) == kst(10, 30)  # 지각이면 QR 입실부터
