"""ZEP 닉네임 → 수강생 (decisions T18·T33, 계획 §4 `nickname.py`).

닉네임은 학사가 수강생마다 저장해 둔다(`과정코드_기수(2자리)_이름` + 동명이인 A·B·C, 또는 운영진
지정, T33). 판정은 **저장된 닉네임과 대소문자 무시로 같은 수강생**만 찾는다.

- 한 명이면 그 수강생.
- 저장값은 기수 안에서만 유일하므로, ZEP 로그 채널을 함께 쓰는 여러 기수에 같은 닉네임이 있으면
  누구인지 정할 수 없어 '확인 필요'(`Ambiguous`)로 둔다.
- 없으면 모르는 닉네임(강사·조교·녹화 계정 등, 이벤트를 버린다).

후보는 그 ZEP 로그 채널을 쓰는 감시 중 기수의 수강생(원천 삭제 제외)이다(AT-6이 넣는다).
"""

import uuid
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class NicknameCandidate:
    student_id: uuid.UUID
    cohort_id: uuid.UUID
    nickname: str


@dataclass(frozen=True, slots=True)
class Matched:
    student_id: uuid.UUID
    cohort_id: uuid.UUID


@dataclass(frozen=True, slots=True)
class Ambiguous:
    student_ids: tuple[uuid.UUID, ...]


@dataclass(frozen=True, slots=True)
class Unknown:
    pass


Resolution = Matched | Ambiguous | Unknown


def nickname_key(nickname: str) -> str:
    return nickname.strip().casefold()


class NicknameIndex:
    def __init__(self, candidates: Iterable[NicknameCandidate]) -> None:
        self._by_key: dict[str, list[NicknameCandidate]] = defaultdict(list)
        for c in candidates:
            key = nickname_key(c.nickname)
            if key:
                self._by_key[key].append(c)

    def resolve(self, nickname: str) -> Resolution:
        found = self._by_key.get(nickname_key(nickname))
        if not found:
            return Unknown()
        if len(found) == 1:
            return Matched(student_id=found[0].student_id, cohort_id=found[0].cohort_id)
        return Ambiguous(student_ids=tuple(c.student_id for c in found))
