"""수강생 ZEP 닉네임 자동 계산 (decisions T33).

- 자동 닉네임은 `과정코드_기수(2자리 이상)_이름`(예: `AH_07_홍길동`).
- 같은 기수에 같은 이름이 둘 이상이면 **모두** 이름 뒤에 A·B·C…를 붙인다(`AH_07_홍길동A`).
  순서는 명단에 들어온 순서(수강생 ID, uuid7)이고, 나중에 같은 이름이 들어오면 기존은 A로 바뀐다.
- 동명이인 판단과 순서에는 원천에서 삭제되지 않은 수강생 모두(운영진이 직접 정한 MANUAL 포함)를
  넣는다. MANUAL은 자기 차례 글자를 쓰지 않고 자기 값을 그대로 둔다.
- 원천에서 삭제된 수강생의 자동 닉네임은 비운다(다시 나타나면 다시 계산).
- 자동 값이 다른 수강생의 MANUAL 값과 같으면(대소문자 무시) 그 수강생은 비워 둔다.
"""

import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

from app.contexts.academy.domain.enums import ZepNicknameSource


def nickname_base(bootcamp_code: str, cohort_number: int, name: str) -> str:
    return f"{bootcamp_code}_{cohort_number:02d}_{name}"


def suffix(index: int) -> str:
    """0 → A, 25 → Z, 26 → AA (스프레드시트 열 이름처럼)."""
    letters = ""
    n = index + 1
    while n:
        n, rest = divmod(n - 1, 26)
        letters = chr(ord("A") + rest) + letters
    return letters


@dataclass(frozen=True, slots=True)
class NicknameState:
    student_id: uuid.UUID
    name: str
    is_removed: bool
    nickname: str | None
    source: ZepNicknameSource | None


def plan_auto_nicknames(
    bootcamp_code: str, cohort_number: int, students: Sequence[NicknameState]
) -> dict[uuid.UUID, str | None]:
    """한 기수의 자동 닉네임을 다시 계산해 **바뀌는 수강생만** {ID: 새 값(None이면 비움)}."""
    active = sorted((s for s in students if not s.is_removed), key=lambda s: s.student_id)
    by_name: dict[str, list[NicknameState]] = defaultdict(list)
    for s in active:
        by_name[s.name].append(s)
    manual = {
        s.nickname.casefold(): s.student_id
        for s in active
        if s.source is ZepNicknameSource.MANUAL and s.nickname
    }
    targets: dict[uuid.UUID, str | None] = {}
    for name, group in by_name.items():
        base = nickname_base(bootcamp_code, cohort_number, name)
        for index, s in enumerate(group):
            if s.source is ZepNicknameSource.MANUAL:
                continue
            value = base + suffix(index) if len(group) > 1 else base
            owner = manual.get(value.casefold())
            targets[s.student_id] = None if owner not in (None, s.student_id) else value
    for s in students:
        if s.is_removed and s.source is ZepNicknameSource.AUTO:
            targets[s.student_id] = None
    current = {s.student_id: s for s in students}
    return {
        sid: value
        for sid, value in targets.items()
        if (current[sid].nickname, current[sid].source)
        != (value, ZepNicknameSource.AUTO if value else None)
    }


def duplicate_names(names: Sequence[str]) -> set[str]:
    """같은 기수에서 둘 이상인 이름 (구분자를 붙인 이유 표시용)."""
    seen: dict[str, int] = defaultdict(int)
    for name in names:
        seen[name] += 1
    return {name for name, count in seen.items() if count > 1}
