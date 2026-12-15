"""하루 마감 히스토리 (AT-10c, decisions T51·T53·T54)."""

import uuid
from datetime import date

import pytest

from app.contexts.attendance.domain.enums import HistoryType
from app.contexts.attendance.domain.hrd_sync import HrdDayValues
from app.contexts.attendance.domain.judgement import DayFacts, closing_histories, is_dropped
from app.contexts.attendance.domain.schedule import DaySchedule, at_minute
from app.contexts.attendance.domain.settings import AttendanceSettings

pytestmark = pytest.mark.unit

DAY = date(2026, 12, 10)
SCHEDULE = DaySchedule.of(AttendanceSettings(cohort_id=uuid.uuid4()), DAY)

T = HistoryType


def hm(hour: int, minute: int = 0) -> int:
    return hour * 60 + minute


def hrd(
    code: str | None = "01",
    *,
    entry: int | None = hm(9, 50),
    exit: int | None = hm(18, 50),
) -> HrdDayValues:
    return HrdDayValues(entry_minute=entry, exit_minute=exit, status_code=code, status_name=None)


def facts(
    hrd_values: HrdDayValues | None = None,
    *,
    linked: bool = True,
    zep: bool = True,
    ready: bool = True,
) -> DayFacts:
    return DayFacts(linked=linked, hrd=hrd_values or hrd(), zep_entered=zep, ready=ready)


def types(day_facts: DayFacts, recorded: set[HistoryType] | None = None) -> list[HistoryType]:
    return [h.type for h in closing_histories(day_facts, SCHEDULE, recorded or set())]


def test_normal_day_has_none() -> None:
    assert closing_histories(facts(), SCHEDULE) == []


def test_checkout() -> None:
    (missing,) = closing_histories(facts(hrd(exit=None)), SCHEDULE)
    assert (missing.type, missing.at, missing.needs_check) == (
        T.NO_CHECKOUT,
        SCHEDULE.checkout_deadline,
        True,
    )
    assert types(facts(hrd(exit=hm(19, 50)))) == []  # 퇴실 마감 그 시각까지
    (late,) = closing_histories(facts(hrd(exit=hm(19, 51))), SCHEDULE)
    assert (late.type, late.at) == (T.LATE_CHECKOUT, at_minute(DAY, hm(19, 51)))


def test_no_participation() -> None:
    (h,) = closing_histories(facts(zep=False, ready=False), SCHEDULE)
    assert (h.type, h.at, h.needs_check) == (T.NO_PARTICIPATION, SCHEDULE.end, True)
    assert types(facts(ready=False)) == [T.NO_PARTICIPATION]  # 카메라를 켜지 않음


def test_skip_recorded_types() -> None:
    found = types(facts(hrd(exit=None), zep=False, ready=False), {T.NO_CHECKOUT})
    assert found == [T.NO_PARTICIPATION]


@pytest.mark.parametrize(
    "day_facts",
    [
        facts(hrd(exit=None), linked=False, zep=False),  # HRD 미연결
        DayFacts(linked=True, hrd=None, zep_entered=False, ready=False),  # HRD 행 없음
        facts(hrd("99", entry=None, exit=None), zep=False),  # 중도탈락
        facts(hrd("02", entry=None, exit=None), zep=False),  # 입실 QR 없음
    ],
)
def test_not_judged(day_facts: DayFacts) -> None:
    assert closing_histories(day_facts, SCHEDULE) == []


def test_is_dropped() -> None:
    assert is_dropped(hrd("99"))
    assert not is_dropped(hrd("02"))
    assert not is_dropped(None)
