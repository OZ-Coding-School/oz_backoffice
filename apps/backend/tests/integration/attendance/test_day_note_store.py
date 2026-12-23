"""출결 메모 저장과 CHECK (R-5b, decisions T90 ⑥)."""

from dataclasses import replace
from datetime import UTC, date, datetime

import pytest
from tortoise.exceptions import IntegrityError

from app.contexts.academy.infrastructure.repositories import TortoiseStudentRepository
from app.contexts.attendance.domain.day_note import DayNote
from app.contexts.attendance.infrastructure.day_notes import TortoiseDayNoteStore
from app.contexts.attendance.infrastructure.models import AttendanceDayNoteModel
from app.shared.ids import new_id
from tests.factories.academy import create_cohort, make_student

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 17, 9, 0, tzinfo=UTC)


async def test_store_round_trip_and_counts() -> None:
    cohort = await create_cohort("DN", cohort_number=1)
    kim = make_student(cohort_id=cohort.id, name="김수강")
    await TortoiseStudentRepository().add(kim)
    store = TortoiseDayNoteStore()

    def note(day: date, body: str) -> DayNote:
        return DayNote(
            id=new_id(),
            cohort_id=cohort.id,
            student_id=kim.id,
            day=day,
            body=body,
            author_id=None,
            created_at=NOW,
            updated_at=NOW,
        )

    first = await store.add(note(date(2026, 12, 17), "첫 메모"))
    await store.add(note(date(2026, 12, 17), "둘째 메모"))
    await store.add(note(date(2026, 12, 31), "말일"))
    await store.add(note(date(2027, 1, 1), "다음 달"))

    assert [n.body for n in await store.of_day(cohort.id, kim.id, date(2026, 12, 17))] == [
        "첫 메모",
        "둘째 메모",
    ]
    counts = await store.counts(cohort.id, kim.id, date(2026, 12, 1), date(2027, 1, 1))
    assert counts == {date(2026, 12, 17): 2, date(2026, 12, 31): 1}

    await store.update_body(replace(first, body="고친 메모"))
    got = await store.get(first.id, lock=False)
    assert got is not None
    assert got.body == "고친 메모"
    await store.delete(first.id)
    assert await store.get(first.id) is None

    # 공백만이거나 1,000자를 넘으면 DB가 막는다
    for body in ("   ", "가" * 1001):
        with pytest.raises(IntegrityError):
            await AttendanceDayNoteModel.create(
                cohort_id=cohort.id, student_id=kim.id, attend_date=date(2026, 12, 17), body=body
            )
