"""운영진 홈 처리할 일 조합 (decisions A124·F109).

가입 대기는 identity·organization, 멘토링 할 일·정산은 mentoring, 계약은 educator에서 센다.
권한마다 범위를 따로 보고, 권한이 없는 섹션은 None으로 둔다.
"""

import uuid

from app.contexts.academy.domain.enums import CohortStatus
from app.contexts.access.application.admin_home import (
    AdminHome,
    HomeApprovals,
    HomeCohort,
    HomeContracts,
    HomeMentoringTodo,
    HomeSettlementTodo,
)
from app.contexts.access.application.permissions import (
    PermissionChecker,
    PermissionScope,
    PermissionTarget,
)
from app.contexts.access.application.staff_access import ScopedCohort, ScopedCohortCatalog
from app.contexts.educator.application.contract_todos import ContractTodoQueries
from app.contexts.educator.infrastructure.repositories import TortoiseEducatorContractRepository
from app.contexts.identity.application.signup_review import PendingSignupQueries
from app.contexts.identity.infrastructure.repositories import TortoiseMemberSignupRepository
from app.contexts.mentoring.application.dashboard_queries import DashboardQueries, EnrolledRoster
from app.contexts.mentoring.application.home_todos import MentoringHomeTodos
from app.contexts.mentoring.infrastructure.repositories import (
    TortoiseBalanceAccountRepository,
    TortoiseCohortMentoringSettingsRepository,
    TortoiseCohortMentorRepository,
    TortoiseMentoringRequestRepository,
    TortoiseMentoringSessionRepository,
    TortoiseMentoringSettlementRepository,
    TortoiseMentoringTeamRepository,
)
from app.contexts.organization.domain.enums import EmployeeRegistrationStatus
from app.contexts.organization.infrastructure.repositories import (
    TortoiseEmployeeRegistrationRepository,
)
from app.core.clock import Clock

ANY = PermissionTarget.any_scope()


class AdminHomeComposer:
    def __init__(self, *, cohorts: ScopedCohortCatalog, roster: EnrolledRoster) -> None:
        self._cohorts = cohorts
        self._roster = roster

    async def read(
        self, user_id: uuid.UUID, *, checker: PermissionChecker, clock: Clock
    ) -> AdminHome:
        async def can(code: str) -> bool:
            return await checker.has(user_id, code, ANY)

        approvals: HomeApprovals | None = None
        member = await can("member.approval.read") or await can("educator.contract.read")
        staff = await can("staff.registration.read")
        if member or staff:
            signups = (
                await PendingSignupQueries(
                    signups=TortoiseMemberSignupRepository(), permissions=checker
                ).counts(user_id)
                if member
                else None
            )
            staff_total: int | None = None
            if staff:
                _, staff_total = await TortoiseEmployeeRegistrationRepository().list_by_status(
                    EmployeeRegistrationStatus.PENDING, limit=1, offset=0
                )
            approvals = HomeApprovals(
                students=signups.students if signups else None,
                mentors=signups.mentors if signups else None,
                staff=staff_total,
            )

        sessions = TortoiseMentoringSessionRepository()
        mentoring_todos = MentoringHomeTodos(
            dashboard=DashboardQueries(
                sessions=sessions,
                requests=TortoiseMentoringRequestRepository(),
                assignments=TortoiseCohortMentorRepository(),
                accounts=TortoiseBalanceAccountRepository(),
                teams=TortoiseMentoringTeamRepository(),
                settings=TortoiseCohortMentoringSettingsRepository(),
                roster=self._roster,
                clock=clock,
            ),
            requests=TortoiseMentoringRequestRepository(),
            sessions=sessions,
            settlements=TortoiseMentoringSettlementRepository(),
            clock=clock,
        )

        mentoring: list[HomeMentoringTodo] | None = None
        dashboard_scope = await checker.scope_of(user_id, "mentoring.dashboard.read")
        if not dashboard_scope.is_empty:
            ongoing = [
                c for c in await self._in_scope(dashboard_scope) if c.status == CohortStatus.ONGOING
            ]
            labels = {c.id: _label(c) for c in ongoing}
            mentoring = [
                HomeMentoringTodo(
                    cohort=labels[t.cohort_id],
                    pending_requests=t.pending_requests,
                    unrecorded=t.unrecorded,
                    low_balance=t.low_balance,
                    ungranted=t.ungranted,
                    unassigned=t.unassigned,
                    recording_failed=t.recording_failed,
                )
                for t in await mentoring_todos.cohort_todos([c.id for c in ongoing])
            ]

        contracts: HomeContracts | None = None
        if await can("educator.contract.read"):
            counts = await ContractTodoQueries(
                contracts=TortoiseEducatorContractRepository(), permissions=checker, clock=clock
            ).counts(user_id)
            contracts = HomeContracts(
                draft=counts.draft, in_progress=counts.in_progress, ending_soon=counts.ending_soon
            )

        settlements: list[HomeSettlementTodo] | None = None
        settlement_scope = await checker.scope_of(user_id, "mentoring.settlement.read")
        if not settlement_scope.is_empty:
            cohorts = await self._in_scope(settlement_scope)
            labels = {c.id: _label(c) for c in cohorts}
            settlements = [
                HomeSettlementTodo(
                    cohort=labels[b.cohort_id],
                    month=b.month,
                    open_settlements=b.open_settlements,
                    unsettled_sessions=b.unsettled_sessions,
                )
                for b in await mentoring_todos.settlement_backlog([c.id for c in cohorts])
            ]

        return AdminHome(
            approvals=approvals, mentoring=mentoring, contracts=contracts, settlements=settlements
        )

    async def _in_scope(self, scope: PermissionScope) -> list[ScopedCohort]:
        """보관 제외, 진행 중 → 예정 → 종료 → 비활성, 최근 시작 순 (A81)."""
        return await self._cohorts.cohorts_in_scope(
            all_cohorts=scope.is_global,
            bootcamp_ids=scope.bootcamp_ids,
            cohort_ids=scope.cohort_ids,
        )


def _label(cohort: ScopedCohort) -> HomeCohort:
    return HomeCohort(
        id=cohort.id, bootcamp_name=cohort.bootcamp_name, cohort_number=cohort.cohort_number
    )
