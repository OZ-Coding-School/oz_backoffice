"""수강생 ZEP 닉네임 자동 계산 (AT-4c, decisions T33)."""

import pytest

from app.contexts.academy.domain.enums import ZepNicknameSource
from app.contexts.academy.domain.zep_nickname import (
    NicknameState,
    duplicate_names,
    nickname_base,
    plan_auto_nicknames,
    suffix,
)
from app.shared.ids import new_id

pytestmark = pytest.mark.unit

AUTO, MANUAL = ZepNicknameSource.AUTO, ZepNicknameSource.MANUAL


def st(
    name: str,
    nickname: str | None = None,
    source: ZepNicknameSource | None = None,
    removed: bool = False,
) -> NicknameState:
    return NicknameState(
        student_id=new_id(), name=name, is_removed=removed, nickname=nickname, source=source
    )


def test_base_and_suffix() -> None:
    assert nickname_base("AH", 7, "홍길동") == "AH_07_홍길동"
    assert nickname_base("AH", 123, "홍길동") == "AH_123_홍길동"
    assert [suffix(i) for i in (0, 1, 25, 26, 27, 51, 52)] == [
        "A",
        "B",
        "Z",
        "AA",
        "AB",
        "AZ",
        "BA",
    ]


def test_first_fill_with_duplicates_in_roster_order() -> None:
    kim, hong1, hong2 = st("김수강"), st("홍길동"), st("홍길동")
    plan = plan_auto_nicknames("AH", 7, [hong2, kim, hong1])  # 순서는 ID(명단에 들어온 순서)
    assert plan == {
        kim.student_id: "AH_07_김수강",
        hong1.student_id: "AH_07_홍길동A",
        hong2.student_id: "AH_07_홍길동B",
    }
    assert duplicate_names(["홍길동", "김수강", "홍길동"]) == {"홍길동"}


def test_late_duplicate_renames_existing() -> None:
    hong1 = st("홍길동", "AH_07_홍길동", AUTO)
    hong2 = st("홍길동")
    plan = plan_auto_nicknames("AH", 7, [hong1, hong2])
    assert plan == {hong1.student_id: "AH_07_홍길동A", hong2.student_id: "AH_07_홍길동B"}


def test_unchanged_is_not_in_plan_and_rename() -> None:
    kim = st("김수강", "AH_07_김수강", AUTO)
    renamed = st("박새이름", "AH_07_박옛이름", AUTO)
    assert plan_auto_nicknames("AH", 7, [kim, renamed]) == {renamed.student_id: "AH_07_박새이름"}


def test_manual_keeps_value_and_slot() -> None:
    hong1 = st("홍길동", "길동이", MANUAL)
    hong2 = st("홍길동", "AH_07_홍길동B", AUTO)
    assert plan_auto_nicknames("AH", 7, [hong1, hong2]) == {}  # 수동은 A 자리를 차지


def test_removed_and_collisions() -> None:
    gone = st("홍길동", "AH_07_홍길동A", AUTO, removed=True)
    stay = st("홍길동", "AH_07_홍길동B", AUTO)
    blocker = st("김막음", "ah_07_이겹침", MANUAL)
    clash = st("이겹침")
    plan = plan_auto_nicknames("AH", 7, [gone, stay, blocker, clash])
    assert plan == {
        gone.student_id: None,  # 원천 삭제 → 비움
        stay.student_id: "AH_07_홍길동",  # 남은 한 명이라 구분자 없음
    }  # clash는 다른 수강생의 수동 값과 겹쳐(대소문자 무시) 비운 채 그대로라 바뀌지 않음
    clash_had = st("이겹침", "AH_07_이겹침", AUTO)
    assert plan_auto_nicknames("AH", 7, [blocker, clash_had]) == {clash_had.student_id: None}
