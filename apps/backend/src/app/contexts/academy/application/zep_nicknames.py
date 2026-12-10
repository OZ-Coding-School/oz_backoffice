"""수강생 ZEP 닉네임 자동 채우기 (decisions T33).

명단 동기화가 끝날 때(같은 트랜잭션), 운영진이 닉네임을 자동으로 되돌릴 때, CLI
`fill-zep-nicknames`(기존 수강생 채우기)가 기수 단위로 다시 계산한다. 규칙은
`domain/zep_nickname.py`. 처음 채우는 값은 감사 로그를 남기지 않고, 이미 있던 자동 값이 바뀌면
(동명이인이 늘거나 이름이 바뀜) `academy.student.zep_nickname_auto`로 남긴다.

트랜잭션은 부르는 쪽이 연다.
"""

import uuid
from collections.abc import Collection
from datetime import datetime
from typing import Protocol

from app.contexts.academy.domain.repositories import BootcampRepository, CohortRepository
from app.contexts.academy.domain.zep_nickname import NicknameState, plan_auto_nicknames
from app.contexts.audit.application.recorder import AuditRecorder
from app.core.clock import Clock


class ZepNicknameStore(Protocol):
    """`TortoiseStudentRepository`가 구현한다."""

    async def nickname_states(
        self, cohort_ids: list[uuid.UUID]
    ) -> dict[uuid.UUID, list[NicknameState]]: ...

    async def apply_auto_nicknames(
        self, values: dict[uuid.UUID, str | None], *, changed: set[uuid.UUID], now: datetime
    ) -> None: ...


class ZepNicknameRefresher:
    def __init__(
        self,
        *,
        students: ZepNicknameStore,
        cohorts: CohortRepository,
        bootcamps: BootcampRepository,
        audit: AuditRecorder,
        clock: Clock,
    ) -> None:
        self._students = students
        self._cohorts = cohorts
        self._bootcamps = bootcamps
        self._audit = audit
        self._clock = clock

    async def refresh(self, cohort_ids: Collection[uuid.UUID]) -> int:
        """기수들의 자동 닉네임을 다시 계산해 반영하고, 바뀐 수강생 수를 돌려준다."""
        cohorts = await self._cohorts.list_by_ids(list(set(cohort_ids)))
        if not cohorts:
            return 0
        codes: dict[uuid.UUID, str] = {}
        for bootcamp_id in {c.bootcamp_id for c in cohorts}:
            bootcamp = await self._bootcamps.get(bootcamp_id)
            if bootcamp is not None:
                codes[bootcamp_id] = bootcamp.code
        states = await self._students.nickname_states([c.id for c in cohorts])
        values: dict[uuid.UUID, str | None] = {}
        previous: dict[uuid.UUID, str | None] = {}
        for cohort in cohorts:
            code = codes.get(cohort.bootcamp_id)
            if not code:
                continue
            rows = states.get(cohort.id, [])
            planned = plan_auto_nicknames(code, cohort.cohort_number, rows)
            values |= planned
            previous |= {s.student_id: s.nickname for s in rows if s.student_id in planned}
        changed = {sid for sid, value in values.items() if previous.get(sid) and value}
        await self._students.apply_auto_nicknames(values, changed=changed, now=self._clock.now())
        for student_id, value in values.items():
            if previous.get(student_id) is None:
                continue
            await self._audit.record(
                actor_user_id=None,
                action="academy.student.zep_nickname_auto",
                target_type="student",
                target_id=student_id,
                before={"zep_nickname": previous[student_id]},
                after={"zep_nickname": value},
            )
        return len(values)
