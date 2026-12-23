"""수강생 × 날짜 메모 (재설계 계획 §0-14, decisions T90 ⑤⑥). 순수 규칙만 둔다.

- 한 수강생의 한 날짜에 여러 개 남긴다. 본문은 앞뒤 공백을 빼고 1~1,000자.
- 그 기수 `attendance.monitor.manage` 권한이 있으면 쓰고(권한은 라우터), 작성자 본인만
  고치거나 지운다(최고 관리자도 본인 것만).
"""

import uuid
from dataclasses import dataclass
from datetime import date, datetime

from app.shared.errors import BusinessRuleViolation, NotFoundError, PermissionDeniedError

NOTE_MAX_LENGTH = 1000


@dataclass(frozen=True, slots=True)
class DayNote:
    id: uuid.UUID
    cohort_id: uuid.UUID
    student_id: uuid.UUID
    day: date
    body: str
    author_id: uuid.UUID | None  # 작성자 계정이 지워지면 None
    created_at: datetime
    updated_at: datetime


def clean_body(body: str) -> str:
    text = body.strip()
    if not text:
        raise BusinessRuleViolation("메모 내용을 입력하세요.", code="note_body_required")
    if len(text) > NOTE_MAX_LENGTH:
        raise BusinessRuleViolation(
            f"메모는 {NOTE_MAX_LENGTH:,}자까지 쓸 수 있습니다.", code="note_body_too_long"
        )
    return text


def require_own(
    note: DayNote | None,
    *,
    cohort_id: uuid.UUID,
    student_id: uuid.UUID,
    day: date,
    actor_id: uuid.UUID,
) -> DayNote:
    """그 수강생·날짜의 메모이고 작성자 본인일 때만 고치거나 지운다."""
    if note is None or (note.cohort_id, note.student_id, note.day) != (cohort_id, student_id, day):
        raise NotFoundError("메모를 찾을 수 없습니다.", code="note_not_found")
    if note.author_id != actor_id:
        raise PermissionDeniedError(
            "본인이 쓴 메모만 고치거나 지울 수 있습니다.", code="note_not_author"
        )
    return note
