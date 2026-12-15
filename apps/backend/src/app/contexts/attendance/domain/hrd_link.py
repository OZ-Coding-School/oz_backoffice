"""HRD 훈련생 ↔ 수강생 자동 연결 규칙 (decisions T38·T46·T47). 순수 함수만 둔다.

- 열쇠는 (이름, 생년월일). 이름은 공백을 빼고 대소문자를 무시해 비교한다.
- 이미 연결된 수강생과, 이미 누군가에게 연결된 HRD 훈련생은 건드리지 않는다(수동 연결 보존).
- 열쇠가 양쪽에서 정확히 하나씩 맞을 때만 연결한다. 생년월일이 없거나, 못 찾거나, 여럿이
  맞으면 연결하지 않고 이유를 남긴다. 연결 뒤 아무와도 연결되지 않은 HRD 훈련생은 'HRD에만 있음'.
"""

import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from typing import Literal

UnlinkedReason = Literal["no_birth_date", "not_found", "ambiguous"]


@dataclass(frozen=True, slots=True)
class LinkStudent:
    student_id: uuid.UUID
    name: str
    birth_date: date | None
    hrd_trainee_id: str | None


@dataclass(frozen=True, slots=True)
class LinkTrainee:
    trainee_id: str
    name: str
    birth_date: date | None


@dataclass(frozen=True, slots=True)
class UnlinkedStudent:
    student_id: uuid.UUID
    reason: UnlinkedReason


@dataclass(frozen=True, slots=True)
class LinkPlan:
    links: tuple[tuple[uuid.UUID, str], ...]  # 새로 연결할 (수강생, 훈련생 ID)
    already_linked: int  # 이미 연결돼 있던 수강생
    unlinked: tuple[UnlinkedStudent, ...]
    hrd_only: tuple[str, ...]  # 어느 수강생과도 연결되지 않은 HRD 훈련생 ID


def name_key(name: str) -> str:
    return "".join(name.split()).casefold()


def plan_links(students: list[LinkStudent], trainees: list[LinkTrainee]) -> LinkPlan:
    taken = {s.hrd_trainee_id for s in students if s.hrd_trainee_id}
    open_trainees = [t for t in trainees if t.trainee_id not in taken]
    open_students = [s for s in students if not s.hrd_trainee_id]

    trainees_by_key: dict[tuple[str, date], list[LinkTrainee]] = defaultdict(list)
    for t in open_trainees:
        if t.birth_date is not None:
            trainees_by_key[(name_key(t.name), t.birth_date)].append(t)
    students_by_key: dict[tuple[str, date], int] = defaultdict(int)
    for s in open_students:
        if s.birth_date is not None:
            students_by_key[(name_key(s.name), s.birth_date)] += 1

    links: list[tuple[uuid.UUID, str]] = []
    unlinked: list[UnlinkedStudent] = []
    for s in open_students:
        if s.birth_date is None:
            unlinked.append(UnlinkedStudent(s.student_id, "no_birth_date"))
            continue
        key = (name_key(s.name), s.birth_date)
        found = trainees_by_key.get(key, [])
        if not found:
            unlinked.append(UnlinkedStudent(s.student_id, "not_found"))
        elif len(found) > 1 or students_by_key[key] > 1:
            unlinked.append(UnlinkedStudent(s.student_id, "ambiguous"))
        else:
            links.append((s.student_id, found[0].trainee_id))

    linked_now = {trainee_id for _, trainee_id in links}
    return LinkPlan(
        links=tuple(links),
        already_linked=len(students) - len(open_students),
        unlinked=tuple(unlinked),
        hrd_only=tuple(t.trainee_id for t in open_trainees if t.trainee_id not in linked_now),
    )
