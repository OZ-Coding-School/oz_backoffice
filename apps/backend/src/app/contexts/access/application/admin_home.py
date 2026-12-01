"""운영진 홈 처리할 일 (decisions A124·F109).

composition(`app.composition.admin_home`)이 각 컨텍스트의 건수를 모아 채운다. 권한이 없는
섹션은 None이다.
"""

import uuid
from dataclasses import dataclass
from datetime import date
from typing import Protocol

from app.contexts.access.application.permissions import PermissionChecker
from app.core.clock import Clock


@dataclass(frozen=True, slots=True)
class HomeCohort:
    id: uuid.UUID
    bootcamp_name: str
    cohort_number: int


@dataclass(frozen=True, slots=True)
class HomeApprovals:
    students: int | None  # 수강생·멘토는 `member.approval.read`(멘토는 계약 조회도) 없으면 None
    mentors: int | None
    staff: int | None  # `staff.registration.read`가 없으면 None


@dataclass(frozen=True, slots=True)
class HomeMentoringTodo:
    cohort: HomeCohort
    pending_requests: int
    unrecorded: int
    low_balance: int
    ungranted: int
    unassigned: int
    recording_failed: int


@dataclass(frozen=True, slots=True)
class HomeContracts:
    draft: int
    in_progress: int
    ending_soon: int


@dataclass(frozen=True, slots=True)
class HomeSettlementTodo:
    cohort: HomeCohort
    month: date
    open_settlements: int
    unsettled_sessions: int


@dataclass(frozen=True, slots=True)
class AdminHome:
    approvals: HomeApprovals | None
    mentoring: list[HomeMentoringTodo] | None
    contracts: HomeContracts | None
    settlements: list[HomeSettlementTodo] | None


class AdminHomeReader(Protocol):
    async def read(
        self, user_id: uuid.UUID, *, checker: PermissionChecker, clock: Clock
    ) -> AdminHome: ...
