"""하루 마감 히스토리 (decisions T53·T80 ②: 미퇴실만)."""

import uuid
from datetime import date

import pytest

from app.contexts.attendance.domain.enums import HistoryType
from app.contexts.attendance.domain.hrd_sync import HrdDayValues
from app.contexts.attendance.domain.judgement import DayFacts, closing_histories, is_dropped
from app.contexts.attendance.domain.schedule import DaySchedule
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


def facts(hrd_values: HrdDayValues | None = None, *, linked: bool = True) -> DayFacts:
    return DayFacts(linked=linked, hrd=hrd_values or hrd())


def types(day_facts: DayFacts, recorded: set[HistoryType] | None = None) -> list[HistoryType]:
    return [h.type for h in closing_histories(day_facts, SCHEDULE, recorded or set())]


def test_normal_day_has_none() -> None:
    assert closing_histories(facts(), SCHEDULE) == []


def test_checkout() -> None:
    (missing,) = closing_histories(facts(hrd(exit=None)), SCHEDULE)
    assert (missing.type, missing.at) == (T.NO_CHECKOUT, SCHEDULE.day_end)
    assert types(facts(hrd(exit=hm(23, 59)))) == []  # 그날 안 QR 퇴실은 모두 정상 (T80)


def test_skip_recorded_types() -> None:
    assert types(facts(hrd(exit=None)), {T.NO_CHECKOUT}) == []


@pytest.mark.parametrize(
    "day_facts",
    [
        facts(hrd(exit=None), linked=False),  # HRD 미연결
        DayFacts(linked=True, hrd=None),  # HRD 행 없음
        facts(hrd("99", entry=hm(10), exit=None)),  # 중도탈락
        facts(hrd("02", entry=None, exit=None)),  # 입실 QR 없음
    ],
)
def test_not_judged(day_facts: DayFacts) -> None:
    assert closing_histories(day_facts, SCHEDULE) == []


def test_is_dropped() -> None:
    assert is_dropped(hrd("99"))
    assert not is_dropped(hrd("02"))
    assert not is_dropped(None)
