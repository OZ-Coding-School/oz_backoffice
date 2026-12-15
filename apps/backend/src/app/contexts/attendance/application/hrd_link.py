"""HRD 훈련생 ↔ 수강생 연결 (decisions T38·T46·T47, 계획 AT-7b).

- 자동 연결: 기수의 HRD 과정 ID·회차로 수강생 출결 상태 API를 한 번 불러 이름 + 생년월일로
  맞춘다(`domain/hrd_link.py`). [HRD 연결] 버튼(기수 단위)과 매일 03:30 진행 중 기수 작업이 쓴다.
  이미 연결된 수강생·훈련생은 건드리지 않는다.
- 수동 연결: 운영진이 HRD 훈련생 목록에서 골라 연결하거나 해제한다. 목록은 그때 HRD를 불러
  보여 주고 따로 저장하지 않는다.
- 결과(못 찾음·여럿·생년월일 없음·HRD에만 있음)는 응답으로만 돌려준다.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Protocol

from app.contexts.attendance.application.roster import RosterStudent
from app.contexts.attendance.domain.hrd_link import (
    LinkPlan,
    LinkStudent,
    LinkTrainee,
    UnlinkedReason,
    plan_links,
)
from app.integrations.hrd.client import HrdTrainee
from app.shared.errors import ConflictError, NotFoundError, ServiceUnavailableError


class HrdTraineeSource(Protocol):
    async def trainees(self, course_id: str, degree: int) -> list[HrdTrainee]: ...


class HrdLinkDirectory(Protocol):
    """`app.composition.attendance_cohorts`가 구현한다."""

    async def hrd_course(self, cohort_id: uuid.UUID) -> tuple[str, int] | None: ...

    async def roster(self, cohort_id: uuid.UUID) -> list[RosterStudent]: ...

    async def set_hrd_trainee_ids(
        self, changes: list[tuple[uuid.UUID, str | None]], *, actor_id: uuid.UUID | None
    ) -> None: ...

    async def ongoing_cohort_ids(self) -> list[uuid.UUID]: ...


@dataclass(frozen=True, slots=True)
class UnlinkedStudentView:
    student_id: uuid.UUID
    name: str
    reason: UnlinkedReason


@dataclass(frozen=True, slots=True)
class HrdTraineeView:
    trainee_id: str
    name: str
    birth_date: date | None
    status_name: str
    student_id: uuid.UUID | None  # 연결된 수강생 (없으면 None)


@dataclass(frozen=True, slots=True)
class HrdLinkResult:
    linked: int  # 이번에 새로 연결
    already_linked: int
    unlinked: tuple[UnlinkedStudentView, ...]
    hrd_only: tuple[HrdTraineeView, ...]


def _not_configured() -> ServiceUnavailableError:
    return ServiceUnavailableError("HRD-Net 연동이 설정되지 않았습니다.", code="hrd_not_configured")


class HrdLinkService:
    def __init__(self, *, directory: HrdLinkDirectory, source: HrdTraineeSource | None) -> None:
        self._directory = directory
        self._source = source

    async def auto_link(self, cohort_id: uuid.UUID, *, actor_id: uuid.UUID | None) -> HrdLinkResult:
        trainees = await self._trainees(cohort_id)
        students = await self._directory.roster(cohort_id)
        plan = plan_links(
            [
                LinkStudent(s.student_id, s.name, s.birth_date, s.link.hrd_trainee_id)
                for s in students
            ],
            [LinkTrainee(t.trainee_id, t.name, t.birth_date) for t in trainees],
        )
        await self._directory.set_hrd_trainee_ids(list(plan.links), actor_id=actor_id)
        return _result(plan, students, trainees)

    async def trainees(self, cohort_id: uuid.UUID) -> list[HrdTraineeView]:
        """HRD 훈련생 목록과 연결된 수강생 (수동 연결용)."""
        trainees = await self._trainees(cohort_id)
        linked = {
            s.link.hrd_trainee_id: s.student_id
            for s in await self._directory.roster(cohort_id)
            if s.link.hrd_trainee_id
        }
        return [_view(t, linked.get(t.trainee_id)) for t in trainees]

    async def set_link(
        self,
        cohort_id: uuid.UUID,
        student_id: uuid.UUID,
        trainee_id: str | None,
        *,
        actor_id: uuid.UUID,
    ) -> None:
        """수동 연결(trainee_id) 또는 해제(None). 다른 수강생에게 연결된 훈련생이면 409."""
        students = await self._directory.roster(cohort_id)
        if not any(s.student_id == student_id for s in students):
            raise NotFoundError("이 기수의 수강생이 아닙니다.", code="student_not_found")
        if trainee_id is not None:
            if trainee_id not in {t.trainee_id for t in await self._trainees(cohort_id)}:
                raise NotFoundError(
                    "이 기수의 HRD 훈련생이 아닙니다.", code="hrd_trainee_not_found"
                )
            owner = next((s for s in students if s.link.hrd_trainee_id == trainee_id), None)
            if owner is not None and owner.student_id != student_id:
                raise ConflictError(
                    f"같은 기수의 {owner.name} 수강생에게 연결된 HRD 훈련생입니다.",
                    code="attendance_hrd_trainee_taken",
                )
        await self._directory.set_hrd_trainee_ids([(student_id, trainee_id)], actor_id=actor_id)

    async def auto_link_ongoing(self) -> dict[uuid.UUID, HrdLinkResult | str]:
        """진행 중 기수 전부 (매일 03:30). 기수마다 결과나 실패 코드를 돌려주고 멈추지 않는다."""
        results: dict[uuid.UUID, HrdLinkResult | str] = {}
        for cohort_id in await self._directory.ongoing_cohort_ids():
            try:
                results[cohort_id] = await self.auto_link(cohort_id, actor_id=None)
            except (ServiceUnavailableError, NotFoundError, ConflictError) as e:
                results[cohort_id] = e.code
        return results

    async def _trainees(self, cohort_id: uuid.UUID) -> list[HrdTrainee]:
        if self._source is None:
            raise _not_configured()
        course = await self._directory.hrd_course(cohort_id)
        if course is None:
            raise NotFoundError("기수에 HRD 과정 ID·회차가 없습니다.", code="hrd_course_missing")
        return await self._source.trainees(*course)


def _view(t: HrdTrainee, student_id: uuid.UUID | None) -> HrdTraineeView:
    return HrdTraineeView(
        trainee_id=t.trainee_id,
        name=t.name,
        birth_date=t.birth_date,
        status_name=t.status_name,
        student_id=student_id,
    )


def _result(
    plan: LinkPlan, students: Sequence[RosterStudent], trainees: Sequence[HrdTrainee]
) -> HrdLinkResult:
    names = {s.student_id: s.name for s in students}
    by_id = {t.trainee_id: t for t in trainees}
    return HrdLinkResult(
        linked=len(plan.links),
        already_linked=plan.already_linked,
        unlinked=tuple(
            UnlinkedStudentView(u.student_id, names[u.student_id], u.reason) for u in plan.unlinked
        ),
        hrd_only=tuple(_view(by_id[t], None) for t in plan.hrd_only),
    )
