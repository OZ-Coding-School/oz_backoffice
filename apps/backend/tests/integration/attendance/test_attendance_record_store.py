"""HRD 출결 저장소 (AT-8b, decisions T49·T53): 일자 행 만들기·바뀐 칸·조회 시각·재조회 시각."""

from datetime import UTC, date, datetime, timedelta

import pytest

from app.contexts.academy.infrastructure.repositories import TortoiseStudentRepository
from app.contexts.attendance.domain.enums import HistoryType
from app.contexts.attendance.domain.hrd_sync import HrdDayValues
from app.contexts.attendance.domain.schedule import at_minute
from app.contexts.attendance.infrastructure.models import AttendanceDayModel, AttendanceHistoryModel
from app.contexts.attendance.infrastructure.repositories import TortoiseAttendanceRecordStore
from tests.factories.academy import create_cohort, make_student

pytestmark = pytest.mark.integration

DAY = date(2026, 12, 14)
NOW = datetime(2026, 12, 14, 1, 0, tzinfo=UTC)
ABSENT = HrdDayValues(None, None, "02", "결석")
PRESENT = HrdDayValues(600, None, "01", "출석")


async def test_save_hrd_creates_updates_and_stamps() -> None:
    cohort = await create_cohort()
    kim, lee, park = (make_student(cohort_id=cohort.id) for _ in range(3))
    for s in (kim, lee, park):
        await TortoiseStudentRepository().add(s)
    # 박은 HRD 값 없이 먼저 있던 행
    await AttendanceDayModel.create(cohort_id=cohort.id, student_id=park.id, attend_date=DAY)
    store = TortoiseAttendanceRecordStore()

    await store.save_hrd(
        cohort.id, DAY, created={kim.id: ABSENT, lee.id: ABSENT}, changed={}, seen=[],
        now=NOW, recheck=False,
    )  # fmt: skip
    assert set((await store.hrd_values(cohort.id, DAY)).values()) == {
        ABSENT,
        HrdDayValues(None, None, None, None),
    }

    later = NOW + timedelta(minutes=5)
    await store.save_hrd(
        cohort.id, DAY, created={}, changed={kim.id: PRESENT, park.id: ABSENT},
        seen=[kim.id, lee.id, park.id], now=later, recheck=True,
    )  # fmt: skip
    values = await store.hrd_values(cohort.id, DAY)
    assert (values[kim.id], values[lee.id], values[park.id]) == (PRESENT, ABSENT, ABSENT)
    rows = {
        r.student_id: r  # type: ignore[attr-defined]  # FK의 _id 칸
        for r in await AttendanceDayModel.filter(cohort_id=cohort.id)
    }
    assert rows[kim.id].hrd_first_fetched_at == NOW  # 처음 받은 시각은 그대로
    assert rows[park.id].hrd_first_fetched_at == later  # HRD 값은 이번에 처음
    assert {r.hrd_fetched_at for r in rows.values()} == {later}
    assert {r.hrd_rechecked_at for r in rows.values()} == {later}


async def test_save_hrd_keeps_entry_and_exit_histories() -> None:
    """T94 ①·T95 ①: HRD 입실·퇴실 완료는 하루 한 건, 시각이 바뀌면 고치고 없어지면 지운다."""
    cohort = await create_cohort()
    kim = make_student(cohort_id=cohort.id)
    await TortoiseStudentRepository().add(kim)
    store = TortoiseAttendanceRecordStore()

    async def histories() -> dict[HistoryType, datetime]:
        rows = await AttendanceHistoryModel.filter(student_id=kim.id, attend_date=DAY)
        return {HistoryType(r.type): r.occurred_at for r in rows}

    await store.save_hrd(
        cohort.id, DAY, created={kim.id: PRESENT}, changed={}, seen=[], now=NOW, recheck=False
    )
    assert await histories() == {HistoryType.HRD_ENTERED: at_minute(DAY, 600)}

    done = HrdDayValues(598, 1135, "01", "출석")  # 입실 시각도 바뀜
    await store.save_hrd(
        cohort.id, DAY, created={}, changed={kim.id: done}, seen=[kim.id], now=NOW, recheck=False
    )
    assert await histories() == {
        HistoryType.HRD_ENTERED: at_minute(DAY, 598),
        HistoryType.HRD_EXITED: at_minute(DAY, 1135),
    }
    assert await AttendanceHistoryModel.filter(student_id=kim.id).count() == 2

    await store.save_hrd(
        cohort.id, DAY, created={}, changed={kim.id: ABSENT}, seen=[kim.id], now=NOW, recheck=False
    )
    assert await histories() == {}
