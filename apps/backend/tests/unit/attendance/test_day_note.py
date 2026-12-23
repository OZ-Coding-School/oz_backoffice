"""출결 메모 규칙 (R-5b, decisions T90 ⑤)."""

import uuid
from dataclasses import replace
from datetime import UTC, date, datetime

import pytest

from app.contexts.attendance.domain.day_note import DayNote, clean_body, require_own
from app.shared.errors import BusinessRuleViolation, NotFoundError, PermissionDeniedError

pytestmark = pytest.mark.unit

COHORT, STUDENT, AUTHOR = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
DAY = date(2026, 12, 17)
NOW = datetime(2026, 12, 17, tzinfo=UTC)
NOTE = DayNote(
    id=uuid.uuid4(),
    cohort_id=COHORT,
    student_id=STUDENT,
    day=DAY,
    body="메모",
    author_id=AUTHOR,
    created_at=NOW,
    updated_at=NOW,
)


def test_clean_body() -> None:
    assert clean_body("  메모 \n") == "메모"
    assert clean_body(" " + "가" * 1000 + " ") == "가" * 1000
    with pytest.raises(BusinessRuleViolation) as blank:
        clean_body(" \n ")
    assert blank.value.code == "note_body_required"
    with pytest.raises(BusinessRuleViolation) as long:
        clean_body("가" * 1001)
    assert long.value.code == "note_body_too_long"


def test_require_own() -> None:
    def own(note: DayNote | None, actor: uuid.UUID) -> DayNote:
        return require_own(note, cohort_id=COHORT, student_id=STUDENT, day=DAY, actor_id=actor)

    assert own(NOTE, AUTHOR) is NOTE
    with pytest.raises(PermissionDeniedError):
        own(NOTE, uuid.uuid4())
    with pytest.raises(NotFoundError):
        own(None, AUTHOR)
    with pytest.raises(NotFoundError):
        require_own(
            NOTE, cohort_id=COHORT, student_id=STUDENT, day=date(2026, 12, 18), actor_id=AUTHOR
        )
    # 작성자 계정이 지워진 메모는 아무도 고치지 못한다
    with pytest.raises(PermissionDeniedError):
        own(replace(NOTE, author_id=None), AUTHOR)
