"""신청 가능 시간 계산 (A37·A131): 하루 24시간 − 금지 시간대 − 불가 시간 − 세션 − 신청 마감."""

from datetime import UTC, date, datetime, time, timedelta
from typing import Any

import pytest

from app.contexts.mentoring.domain.availability import (
    AssignmentRange,
    Interval,
    available_intervals,
    subtract,
)
from app.contexts.mentoring.domain.enums import UnavailableRepeat
from app.contexts.mentoring.domain.schedule import MentorUnavailablePeriod
from app.contexts.mentoring.domain.settings import (
    BlockDays,
    CohortMentoringSettings,
    MentoringBlockTime,
)
from app.shared.ids import new_id
from app.shared.time import KST

pytestmark = pytest.mark.unit

MENTOR = new_id()
COHORT = new_id()
# 2026-11-16(월) ~ 11-22(일)
MON, TUE, SAT, SUN = date(2026, 11, 16), date(2026, 11, 17), date(2026, 11, 21), date(2026, 11, 22)
WEEK = [MON + timedelta(days=i) for i in range(7)]
BUSINESS = set(WEEK[:5])
EARLY = datetime(2026, 11, 1, tzinfo=UTC)  # 마감에 걸리지 않는 '지금'


def kst(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime.combine(day, time(hour, minute), KST)


def block(
    days: BlockDays,
    start: int,
    end: int,
    period: tuple[date, date] = (date(2026, 11, 1), date(2026, 11, 30)),
) -> MentoringBlockTime:
    """금지 시간대 (시각은 시 단위)."""
    return MentoringBlockTime(
        cohort_id=COHORT,
        period_start=period[0],
        period_end=period[1],
        start_minute=start * 60,
        end_minute=end * 60,
        days=days,
    )


# 예전 운영시간 10~19시와 같은 효과: 매일 00~10시·19~24시 금지
OFF_HOURS = [block(BlockDays.EVERYDAY, 0, 10), block(BlockDays.EVERYDAY, 19, 24)]


def _settings(**overrides: Any) -> CohortMentoringSettings:
    values: dict[str, Any] = {"cohort_id": COHORT, "allow_1_on_1": True, "allowed_duration": 30}
    values.update(overrides)
    return CohortMentoringSettings(**values)


def _run(days: list[date], **overrides: Any) -> list[tuple[str, str]]:
    values: dict[str, Any] = {
        "days": days,
        "settings": _settings(),
        "business_days": BUSINESS,
        "assignments": [AssignmentRange(date(2026, 11, 1), None)],
        "unavailable": [],
        "blocks": OFF_HOURS,
        "busy": [],
        "now": EARLY,
    }
    values.update(overrides)
    return [
        (i.start.astimezone(KST).strftime("%d %H:%M"), i.end.astimezone(KST).strftime("%d %H:%M"))
        for i in available_intervals(**values)
    ]


def test_whole_day_without_blocks() -> None:
    # 운영시간이 없어 금지 시간대가 없으면 하루 전체, 이어지는 날은 합친다 (A131)
    assert _run([MON, TUE], blocks=[]) == [("16 00:00", "18 00:00")]
    assert _run([MON, SAT]) == [("16 10:00", "16 19:00"), ("21 10:00", "21 19:00")]


def test_free_time_merges_across_midnight() -> None:
    day = [block(BlockDays.EVERYDAY, 2, 20)]
    # 금요일 20~24시와 토요일 00~02시는 이어진다
    assert _run([WEEK[4], SAT], blocks=day) == [
        ("20 00:00", "20 02:00"),
        ("20 20:00", "21 02:00"),
        ("21 20:00", "22 00:00"),
    ]


def test_unavailable_once_daily_weekly() -> None:
    lunch = MentorUnavailablePeriod(
        mentor_id=MENTOR,
        repeat=UnavailableRepeat.DAILY,
        starts_at=kst(date(2026, 11, 1), 12),
        ends_at=kst(date(2026, 11, 1), 13),
    )
    meeting = MentorUnavailablePeriod(
        mentor_id=MENTOR,
        repeat=UnavailableRepeat.WEEKLY,
        weekdays=frozenset({2}),
        starts_at=kst(date(2026, 11, 3), 15),
        ends_at=kst(date(2026, 11, 3), 16, 30),
    )
    dentist = MentorUnavailablePeriod(
        mentor_id=MENTOR, starts_at=kst(MON, 17), ends_at=kst(MON, 20)
    )
    assert _run([MON, TUE], unavailable=[lunch, meeting, dentist]) == [
        ("16 10:00", "16 12:00"),
        ("16 13:00", "16 17:00"),
        ("17 10:00", "17 12:00"),
        ("17 13:00", "17 15:00"),
        ("17 16:30", "17 19:00"),
    ]


def test_overnight_unavailable_from_previous_day() -> None:
    night = MentorUnavailablePeriod(
        mentor_id=MENTOR,
        repeat=UnavailableRepeat.DAILY,
        starts_at=kst(date(2026, 11, 1), 22),
        ends_at=kst(date(2026, 11, 2), 11),  # 매일 22시 ~ 다음 날 11시
    )
    assert _run([MON], unavailable=[night]) == [("16 11:00", "16 19:00")]


def test_block_days_everyday_weekday_weekend_holiday() -> None:
    lecture = block(BlockDays.WEEKDAY, 10, 14)
    weekend = block(BlockDays.WEEKEND_HOLIDAY, 15, 19)
    assert _run([MON, SAT], blocks=[*OFF_HOURS, lecture, weekend]) == [
        ("16 14:00", "16 19:00"),  # 평일: 강의 시간만
        ("21 10:00", "21 15:00"),  # 주말: 주말 금지만
    ]
    # 공휴일인 월요일은 주말·공휴일로 본다
    assert _run([MON], blocks=[*OFF_HOURS, lecture, weekend], business_days=set()) == [
        ("16 10:00", "16 15:00")
    ]
    # 기간 밖이면 적용하지 않고, 금지 시간대끼리 겹쳐도 된다
    later = block(BlockDays.EVERYDAY, 10, 19, period=(date(2026, 12, 1), date(2026, 12, 31)))
    overlap = [*OFF_HOURS, block(BlockDays.EVERYDAY, 9, 12), lecture]
    assert _run([MON], blocks=[*OFF_HOURS, later]) == [("16 10:00", "16 19:00")]
    assert _run([MON], blocks=overlap) == [("16 14:00", "16 19:00")]
    # 24:00까지 막을 수 있다
    assert _run(
        [MON], blocks=[block(BlockDays.EVERYDAY, 0, 10), block(BlockDays.EVERYDAY, 22, 24)]
    ) == [("16 10:00", "16 22:00")]


def test_sessions_lead_time_and_minimum_length() -> None:
    session = Interval(kst(MON, 14).astimezone(UTC), kst(MON, 15).astimezone(UTC))
    assert _run([MON], busy=[session]) == [("16 10:00", "16 14:00"), ("16 15:00", "16 19:00")]
    # 지금 월 07:10, 마감 6시간 → 13:10 이후, 30분 경계로 올려 13:30부터
    now = kst(MON, 7, 10).astimezone(UTC)
    assert _run([MON], now=now, settings=_settings(min_lead_hours=6)) == [("16 13:30", "16 19:00")]
    # 진행 단위(60분)보다 짧은 구간은 버린다
    short = MentorUnavailablePeriod(
        mentor_id=MENTOR, starts_at=kst(MON, 10, 30), ends_at=kst(MON, 19)
    )
    assert _run([MON], unavailable=[short], settings=_settings(allowed_duration=60)) == []
    assert _run([MON], unavailable=[short]) == [("16 10:00", "16 10:30")]


def test_assignment_ranges() -> None:
    ranges = [AssignmentRange(TUE, TUE), AssignmentRange(date(2026, 11, 19), None)]
    assert [s for s, _ in _run(WEEK[:5], assignments=ranges)] == [
        "17 10:00",
        "19 10:00",
        "20 10:00",
    ]
    assert _run([MON], assignments=[]) == []


def test_subtract_edges() -> None:
    a = Interval(kst(MON, 10), kst(MON, 12))
    assert subtract([a], [Interval(kst(MON, 12), kst(MON, 13))]) == [a]  # 맞닿음
    assert subtract([a], [Interval(kst(MON, 9), kst(MON, 13))]) == []
    assert subtract([a], [Interval(kst(MON, 11), kst(MON, 11))]) == [a]  # 길이 0
