"""운영진 홈의 멘토링·정산 할 일 건수 (decisions A124).

멘토링 할 일은 대시보드 할 일(A123)과 같은 기준에 승인 대기 예약을 더한 건수다.
정산은 이번 달 이전의 (기수, 월)마다 마감 안 한 정산서 수와 집계 안 된 세션 수다.
"""

import uuid
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, time

from app.contexts.mentoring.application.dashboard_queries import DashboardQueries
from app.contexts.mentoring.domain.enums import MentoringRequestStatus
from app.contexts.mentoring.domain.repositories import (
    MentoringRequestRepository,
    MentoringSessionRepository,
    MentoringSettlementRepository,
)
from app.contexts.mentoring.domain.request import RequestQuery
from app.contexts.mentoring.domain.settlement import month_start
from app.core.clock import Clock
from app.shared.time import KST, business_date


@dataclass(frozen=True, slots=True)
class CohortTodoCounts:
    cohort_id: uuid.UUID
    pending_requests: int
    unrecorded: int
    low_balance: int
    ungranted: int
    unassigned: int
    recording_failed: int

    @property
    def is_empty(self) -> bool:
        return not any(
            (
                self.pending_requests,
                self.unrecorded,
                self.low_balance,
                self.ungranted,
                self.unassigned,
                self.recording_failed,
            )
        )


@dataclass(frozen=True, slots=True)
class SettlementBacklog:
    cohort_id: uuid.UUID
    month: date  # 그 달 1일
    open_settlements: int  # 마감 안 한 정산서
    unsettled_sessions: int  # 어떤 정산서에도 들지 않은 기록된 완료·노쇼 세션


class MentoringHomeTodos:
    def __init__(
        self,
        *,
        dashboard: DashboardQueries,
        requests: MentoringRequestRepository,
        sessions: MentoringSessionRepository,
        settlements: MentoringSettlementRepository,
        clock: Clock,
    ) -> None:
        self._dashboard = dashboard
        self._requests = requests
        self._sessions = sessions
        self._settlements = settlements
        self._clock = clock

    async def cohort_todos(self, cohort_ids: list[uuid.UUID]) -> list[CohortTodoCounts]:
        """기수마다 할 일 건수. 모두 0인 기수는 뺀다 (주어진 순서 유지)."""
        now = self._clock.now()
        found: list[CohortTodoCounts] = []
        for cohort_id in cohort_ids:
            todos = await self._dashboard.todos(cohort_id)
            counts, _ = await self._requests.count_by_cohort(
                cohort_id, RequestQuery(), unrecorded_before=now
            )
            row = CohortTodoCounts(
                cohort_id=cohort_id,
                pending_requests=counts.get(MentoringRequestStatus.PENDING, 0),
                unrecorded=todos.unrecorded.total,
                low_balance=todos.low_balance.total,
                ungranted=todos.ungranted.total,
                unassigned=todos.unassigned.total,
                recording_failed=todos.recording_failed.total,
            )
            if not row.is_empty:
                found.append(row)
        return found

    async def settlement_backlog(self, cohort_ids: list[uuid.UUID]) -> list[SettlementBacklog]:
        """이번 달(KST) 이전 모든 달. 오래된 달부터, 같은 달은 주어진 기수 순서."""
        this_month = month_start(business_date(self._clock.now()))
        before = datetime.combine(this_month, time(), KST)
        open_counts = await self._settlements.count_open_by_month(cohort_ids, before=this_month)
        unsettled = Counter(
            (cohort_id, month_start(business_date(starts_at)))
            for cohort_id, starts_at in await self._sessions.unsettled_starts(
                cohort_ids, before=before
            )
        )
        order = {c: i for i, c in enumerate(cohort_ids)}
        keys = sorted(set(open_counts) | set(unsettled), key=lambda k: (k[1], order[k[0]]))
        return [
            SettlementBacklog(
                cohort_id=c,
                month=m,
                open_settlements=open_counts.get((c, m), 0),
                unsettled_sessions=unsettled.get((c, m), 0),
            )
            for c, m in keys
        ]
