"""HRD 출결 저장소 (AT-8b, decisions T49·T53): 일자 행 만들기·바뀐 칸·조회 시각·재조회 시각."""

from datetime import UTC, date, datetime, timedelta

import pytest

from app.contexts.academy.infrastructure.repositories import TortoiseStudentRepository
from app.contexts.attendance.domain.hrd_sync import HrdDayValues
from app.contexts.attendance.infrastructure.models import AttendanceDayModel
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
