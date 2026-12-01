"""멘토링 대시보드 조회 (decisions A122): 그 달 세션·지금 대기 예약·기수 계좌를 모아 집계한다."""

import uuid
from datetime import date, datetime, time

from app.contexts.mentoring.domain.dashboard import Dashboard, build_dashboard
from app.contexts.mentoring.domain.enums import MentoringRequestStatus
from app.contexts.mentoring.domain.repositories import (
    BalanceAccountRepository,
    CohortMentorRepository,
    MentoringRequestRepository,
    MentoringSessionRepository,
)
from app.contexts.mentoring.domain.request import RequestQuery
from app.contexts.mentoring.domain.settlement import month_start, next_month
from app.core.clock import Clock
from app.shared.time import KST


class DashboardQueries:
    def __init__(
        self,
        *,
        sessions: MentoringSessionRepository,
        requests: MentoringRequestRepository,
        assignments: CohortMentorRepository,
        accounts: BalanceAccountRepository,
        clock: Clock,
    ) -> None:
        self._sessions = sessions
        self._requests = requests
        self._assignments = assignments
        self._accounts = accounts
        self._clock = clock

    async def get(self, cohort_id: uuid.UUID, month: date) -> Dashboard:
        """그 달(KST)에 시작한 세션 기준. 대기 예약 수·계좌는 지금 값 (달과 무관)."""
        now = self._clock.now()
        since = datetime.combine(month_start(month), time(), KST)
        before = datetime.combine(next_month(month), time(), KST)
        sessions = await self._sessions.list_started_between(cohort_id, since=since, before=before)
        totals = await self._sessions.count_active_by_mentor(cohort_id)
        assignments = await self._assignments.list_by_cohort(cohort_id, include_inactive=True)
        # 그 달에 걸친 배정만 (끝난 배정이 오래 전이면 넣지 않는다)
        first, last = month_start(month), next_month(month)
        assigned = [
            a.mentor_id
            for a in assignments
            if a.start_date < last and (a.end_date is None or a.end_date >= first)
        ]
        counts, _ = await self._requests.count_by_cohort(
            cohort_id, RequestQuery(), unrecorded_before=now
        )
        accounts = await self._accounts.list_by_cohort(cohort_id)
        return build_dashboard(
            sessions=sessions,
            cohort_totals=totals,
            assigned_mentor_ids=assigned,
            pending_requests=counts.get(MentoringRequestStatus.PENDING, 0),
            accounts=accounts,
            now=now,
        )
