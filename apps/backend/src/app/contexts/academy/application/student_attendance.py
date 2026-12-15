"""수강생 출결 연결 칸 조회·저장 (다른 컨텍스트용 공개 서비스, decisions T3·T18·T33).

출결 감시(수강생 연결 화면)가 쓴다. 유일성 같은 출결 규칙은 출결 서비스가 보고, 여기서는 칸 값의
형식만 검증하고 저장·감사 로그를 남긴다. 닉네임을 자동으로 되돌리면(닉네임·출처를 비워 저장)
그 기수의 자동 닉네임을 바로 다시 계산한다.
"""

import dataclasses
import uuid
from typing import Any, Protocol

from app.contexts.academy.application.zep_nicknames import ZepNicknameRefresher
from app.contexts.academy.domain.entities import Student, StudentAttendanceLink
from app.contexts.audit.application.recorder import AuditRecorder
from app.core.uow import UnitOfWork
from app.shared.errors import NotFoundError


class StudentAttendanceStore(Protocol):
    """`TortoiseStudentRepository`가 구현한다."""

    async def get(self, entity_id: uuid.UUID) -> Student | None: ...

    async def list_by_cohort(
        self, cohort_id: uuid.UUID, *, claimed: bool | None, include_removed: bool
    ) -> list[Student]: ...

    async def attendance_links(
        self, student_ids: list[uuid.UUID]
    ) -> dict[uuid.UUID, StudentAttendanceLink]: ...

    async def save_attendance_link(
        self, student_id: uuid.UUID, link: StudentAttendanceLink
    ) -> None: ...


def _snapshot(link: StudentAttendanceLink) -> dict[str, Any]:
    return {
        k: (v.isoformat() if hasattr(v, "isoformat") else v)
        for k, v in dataclasses.asdict(link).items()
        if k not in ("zep_nickname_changed_at", "hrd_trainee_id")  # HRD 연결은 따로 기록
    }


class StudentAttendanceService:
    def __init__(
        self,
        *,
        students: StudentAttendanceStore,
        nicknames: ZepNicknameRefresher,
        audit: AuditRecorder,
        uow: UnitOfWork,
    ) -> None:
        self._students = students
        self._nicknames = nicknames
        self._audit = audit
        self._uow = uow

    async def cohort_roster(
        self, cohort_id: uuid.UUID
    ) -> list[tuple[Student, StudentAttendanceLink]]:
        """기수 수강생(원천에서 삭제된 행 제외, 이름순)과 출결 연결."""
        students = await self._students.list_by_cohort(
            cohort_id, claimed=None, include_removed=False
        )
        links = await self._students.attendance_links([s.id for s in students])
        return [(s, links.get(s.id, StudentAttendanceLink())) for s in students]

    async def set_hrd_trainee_ids(
        self, changes: list[tuple[uuid.UUID, str | None]], *, actor_id: uuid.UUID | None
    ) -> None:
        """HRD 훈련생 ID를 한 트랜잭션에서 바꾼다 (T47, 자동 연결은 actor_id=None).

        같은 기수에 이미 연결된 훈련생 ID면 `attendance_hrd_trainee_taken`(409).
        """
        if not changes:
            return
        async with self._uow:
            before = await self._students.attendance_links([sid for sid, _ in changes])
            for student_id, trainee_id in changes:
                current = before.get(student_id)
                if current is None:
                    raise NotFoundError("수강생을 찾을 수 없습니다.", code="student_not_found")
                if current.hrd_trainee_id == trainee_id:
                    continue
                await self._students.save_attendance_link(
                    student_id, dataclasses.replace(current, hrd_trainee_id=trainee_id)
                )
                await self._audit.record(
                    actor_user_id=actor_id,
                    action="academy.student.hrd_trainee",
                    target_type="student",
                    target_id=student_id,
                    before={"hrd_trainee_id": current.hrd_trainee_id},
                    after={"hrd_trainee_id": trainee_id},
                )

    async def save_link(
        self, student_id: uuid.UUID, link: StudentAttendanceLink, *, actor_id: uuid.UUID
    ) -> None:
        async with self._uow:
            student = await self._students.get(student_id)
            if student is None:
                raise NotFoundError("수강생을 찾을 수 없습니다.", code="student_not_found")
            before = (await self._students.attendance_links([student_id])).get(
                student_id, StudentAttendanceLink()
            )
            # 자동 변경 시각은 자동 계산만 쓴다. 운영진 저장은 지우고(자동으로 되돌리면 다시 채움)
            # HRD 훈련생 ID는 set_hrd_trainee_ids만 바꾼다
            link = dataclasses.replace(
                link, zep_nickname_changed_at=None, hrd_trainee_id=before.hrd_trainee_id
            )
            if dataclasses.replace(before, zep_nickname_changed_at=None) == link:
                return
            await self._students.save_attendance_link(student_id, link)
            if link.zep_nickname is None:
                await self._nicknames.refresh([student.cohort_id])
            await self._audit.record(
                actor_user_id=actor_id,
                action="academy.student.attendance",
                target_type="student",
                target_id=student_id,
                before=_snapshot(before),
                after=_snapshot(link),
            )
