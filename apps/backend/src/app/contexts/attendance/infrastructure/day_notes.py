"""수강생 × 날짜 메모 저장 (decisions T90 ⑤⑥)."""

import uuid
from collections import defaultdict
from datetime import date

from app.contexts.attendance.domain.day_note import DayNote
from app.contexts.attendance.infrastructure.models import AttendanceDayNoteModel


def note_of(row: AttendanceDayNoteModel) -> DayNote:
    return DayNote(
        id=row.id,
        cohort_id=row.cohort_id,  # type: ignore[attr-defined]  # FK의 _id 칸
        student_id=row.student_id,  # type: ignore[attr-defined]  # FK의 _id 칸
        day=row.attend_date,
        body=row.body,
        author_id=row.author_id,  # type: ignore[attr-defined]  # FK의 _id 칸
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


class TortoiseDayNoteStore:
    async def get(self, note_id: uuid.UUID, *, lock: bool = False) -> DayNote | None:
        query = AttendanceDayNoteModel.filter(id=note_id)
        if lock:
            query = query.select_for_update()
        row = await query.first()
        return note_of(row) if row else None

    async def add(self, note: DayNote) -> DayNote:
        row = await AttendanceDayNoteModel.create(
            id=note.id,
            cohort_id=note.cohort_id,
            student_id=note.student_id,
            attend_date=note.day,
            body=note.body,
            author_id=note.author_id,
            created_at=note.created_at,
            updated_at=note.updated_at,
        )
        return note_of(row)

    async def update_body(self, note: DayNote) -> None:
        await AttendanceDayNoteModel.filter(id=note.id).update(
            body=note.body, updated_at=note.updated_at
        )

    async def delete(self, note_id: uuid.UUID) -> None:
        await AttendanceDayNoteModel.filter(id=note_id).delete()

    async def of_day(self, cohort_id: uuid.UUID, student_id: uuid.UUID, day: date) -> list[DayNote]:
        rows = await AttendanceDayNoteModel.filter(
            cohort_id=cohort_id, student_id=student_id, attend_date=day
        ).order_by("created_at", "id")
        return [note_of(r) for r in rows]

    async def counts(
        self, cohort_id: uuid.UUID, student_id: uuid.UUID, first: date, end: date
    ) -> dict[date, int]:
        """[first, end) 날짜별 메모 수."""
        out: dict[date, int] = defaultdict(int)
        for (attend_date,) in await AttendanceDayNoteModel.filter(
            cohort_id=cohort_id, student_id=student_id, attend_date__gte=first, attend_date__lt=end
        ).values_list("attend_date"):
            out[attend_date] += 1
        return dict(out)
