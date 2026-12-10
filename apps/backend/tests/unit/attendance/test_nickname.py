"""ZEP 닉네임 → 수강생 (AT-5a, decisions T18·T33): 저장값만, 대소문자 무시."""

import uuid

import pytest

from app.contexts.attendance.domain.nickname import (
    Ambiguous,
    Matched,
    NicknameCandidate,
    NicknameIndex,
    Unknown,
)

pytestmark = pytest.mark.unit

AH7, AH8 = uuid.uuid4(), uuid.uuid4()


def cand(nickname: str, cohort: uuid.UUID = AH7) -> NicknameCandidate:
    return NicknameCandidate(student_id=uuid.uuid4(), cohort_id=cohort, nickname=nickname)


def test_resolve() -> None:
    kim = cand("AH_07_김수강")
    manual = cand("길동이")
    same_a, same_b = cand("같은닉"), cand("같은닉", AH8)
    index = NicknameIndex([kim, manual, same_a, same_b, cand("  ")])

    assert index.resolve("AH_07_김수강") == Matched(kim.student_id, AH7)
    assert index.resolve(" ah_07_김수강 ") == Matched(kim.student_id, AH7)  # 대소문자·공백 무시
    assert index.resolve("길동이") == Matched(manual.student_id, AH7)
    assert index.resolve("같은닉") == Ambiguous((same_a.student_id, same_b.student_id))
    assert index.resolve("AH_7_김수강") == Unknown()  # 형식 해석은 하지 않는다
    assert index.resolve("김수강") == Unknown()
    assert index.resolve("") == Unknown()
