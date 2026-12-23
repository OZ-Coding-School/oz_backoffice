"""수강생 × 날짜 메모 쓰기·고치기·지우기 (decisions T90 ⑤⑥, 계획 R-5b).

- 쓰기 권한(그 기수 `attendance.monitor.manage`)은 라우터가 본다. 서비스는 기수·수강생이 맞는지,
  고치거나 지우는 사람이 작성자 본인인지 본다(최고 관리자도 본인 것만).
- 지우면 행을 지운다. 만들기·고치기·지우기는 `audit_logs`(target_type `attendance_day_note`)에
  전·후 값으로 남긴다.
- 목록은 수강생 출결 상세의 하루 응답에, 날짜별 개수는 월 응답에 붙는다.
"""

import uuid
from dataclasses import replace
from datetime import date
from typing import Any, Protocol

from app.contexts.attendance.application.roster import RosterStudent
from app.contexts.attendance.application.settings_service import AttendanceCohort
from app.contexts.attendance.domain.day_note import DayNote, clean_body, require_own
from app.contexts.audit.application.recorder import AuditRecorder
from app.core.clock import Clock
from app.core.uow import UnitOfWork
from app.shared.errors import NotFoundError
from app.shared.ids import new_id

TARGET_TYPE = "attendance_day_note"


class DayNoteDirectory(Protocol):
    """`app.composition.attendance_cohorts`가 구현한다."""

    async def cohort(self, cohort_id: uuid.UUID) -> AttendanceCohort | None: ...

    async def roster(self, cohort_id: uuid.UUID) -> list[RosterStudent]: ...


class DayNoteStore(Protocol):
    async def get(self, note_id: uuid.UUID, *, lock: bool = False) -> DayNote | None: ...

    async def add(self, note: DayNote) -> DayNote: ...

    async def update_body(self, note: DayNote) -> None: ...

    async def delete(self, note_id: uuid.UUID) -> None: ...


def snapshot(note: DayNote) -> dict[str, Any]:
    return {
        "cohort_id": str(note.cohort_id),
        "student_id": str(note.student_id),
        "date": note.day.isoformat(),
        "body": note.body,
        "author_id": str(note.author_id) if note.author_id else None,
    }


class DayNoteService:
    def __init__(
        self,
        *,
        directory: DayNoteDirectory,
        store: DayNoteStore,
        audit: AuditRecorder,
        clock: Clock,
        uow: UnitOfWork,
    ) -> None:
        self._directory = directory
        self._store = store
        self._audit = audit
        self._clock = clock
        self._uow = uow

    async def _check_student(self, cohort_id: uuid.UUID, student_id: uuid.UUID) -> None:
        if await self._directory.cohort(cohort_id) is None:
            raise NotFoundError("기수를 찾을 수 없습니다.", code="cohort_not_found")
        roster = await self._directory.roster(cohort_id)
        if not any(s.student_id == student_id for s in roster):
            raise NotFoundError("수강생을 찾을 수 없습니다.", code="student_not_found")

    async def create(
        self,
        cohort_id: uuid.UUID,
        student_id: uuid.UUID,
        day: date,
        body: str,
        *,
        actor_id: uuid.UUID,
    ) -> DayNote:
        text = clean_body(body)
        await self._check_student(cohort_id, student_id)
        now = self._clock.now()
        note = DayNote(
            id=new_id(),
            cohort_id=cohort_id,
            student_id=student_id,
            day=day,
            body=text,
            author_id=actor_id,
            created_at=now,
            updated_at=now,
        )
        async with self._uow:
            saved = await self._store.add(note)
            await self._audit.record(
                actor_user_id=actor_id,
                action="attendance.note.create",
                target_type=TARGET_TYPE,
                target_id=saved.id,
                after=snapshot(saved),
            )
        return saved

    async def update(
        self,
        cohort_id: uuid.UUID,
        student_id: uuid.UUID,
        day: date,
        note_id: uuid.UUID,
        body: str,
        *,
        actor_id: uuid.UUID,
    ) -> DayNote:
        text = clean_body(body)
        async with self._uow:
            note = require_own(
                await self._store.get(note_id, lock=True),
                cohort_id=cohort_id,
                student_id=student_id,
                day=day,
                actor_id=actor_id,
            )
            if note.body == text:
                return note
            updated = replace(note, body=text, updated_at=self._clock.now())
            await self._store.update_body(updated)
            await self._audit.record(
                actor_user_id=actor_id,
                action="attendance.note.update",
                target_type=TARGET_TYPE,
                target_id=note.id,
                before=snapshot(note),
                after=snapshot(updated),
            )
        return updated

    async def delete(
        self,
        cohort_id: uuid.UUID,
        student_id: uuid.UUID,
        day: date,
        note_id: uuid.UUID,
        *,
        actor_id: uuid.UUID,
    ) -> None:
        async with self._uow:
            note = require_own(
                await self._store.get(note_id, lock=True),
                cohort_id=cohort_id,
                student_id=student_id,
                day=day,
                actor_id=actor_id,
            )
            await self._store.delete(note.id)
            await self._audit.record(
                actor_user_id=actor_id,
                action="attendance.note.delete",
                target_type=TARGET_TYPE,
                target_id=note.id,
                before=snapshot(note),
            )
