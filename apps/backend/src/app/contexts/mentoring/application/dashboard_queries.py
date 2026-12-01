"""멘토링 대시보드 조회 (decisions A122·A123).

그 달 세션·지금 대기 예약·기수 계좌를 모아 집계하고, 운영진 할 일(기록 미제출·남은 시간 부족·
시간 미지급·팀 미배정·녹화 정리 실패)을 건수와 앞의 몇 개로 돌려준다.
"""

import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, time
from typing import Literal, Protocol

from app.contexts.academy.domain.entities import Student
from app.contexts.mentoring.domain.dashboard import Dashboard, build_dashboard
from app.contexts.mentoring.domain.enums import MentoringRequestStatus
from app.contexts.mentoring.domain.repositories import (
    BalanceAccountRepository,
    CohortMentoringSettingsRepository,
    CohortMentorRepository,
    MentoringRequestRepository,
    MentoringSessionRepository,
    MentoringTeamRepository,
)
from app.contexts.mentoring.domain.request import RequestQuery
from app.contexts.mentoring.domain.session import MentoringSession
from app.contexts.mentoring.domain.settlement import month_start, next_month
from app.core.clock import Clock
from app.shared.time import KST, business_date

TODO_LIMIT = 5
DEFAULT_SESSION_MINUTES = 30  # 기수 설정이 없을 때 1회 진행 시간


class EnrolledRoster(Protocol):
    """academy `StudentQueries`."""

    async def enrolled_in_cohort(self, cohort_id: uuid.UUID) -> list[Student]: ...


@dataclass(frozen=True, slots=True)
class OwnerTodo:
    kind: Literal["STUDENT", "TEAM"]
    owner_id: uuid.UUID
    name: str
    remaining_minutes: int | None = None


@dataclass(frozen=True, slots=True)
class TodoGroup[T]:
    total: int = 0
    items: list[T] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class DashboardTodos:
    unrecorded: TodoGroup[MentoringSession]
    low_balance: TodoGroup[OwnerTodo]
    ungranted: TodoGroup[OwnerTodo]
    unassigned: TodoGroup[Student]
    recording_failed: TodoGroup[MentoringSession]


def _group[T](items: list[T]) -> TodoGroup[T]:
    return TodoGroup(total=len(items), items=items[:TODO_LIMIT])


class DashboardQueries:
    def __init__(
        self,
        *,
        sessions: MentoringSessionRepository,
        requests: MentoringRequestRepository,
        assignments: CohortMentorRepository,
        accounts: BalanceAccountRepository,
        teams: MentoringTeamRepository,
        settings: CohortMentoringSettingsRepository,
        roster: EnrolledRoster,
        clock: Clock,
    ) -> None:
        self._sessions = sessions
        self._requests = requests
        self._assignments = assignments
        self._accounts = accounts
        self._teams = teams
        self._settings = settings
        self._roster = roster
        self._clock = clock

    async def get(
        self, cohort_id: uuid.UUID, month: date, *, mentor_id: uuid.UUID | None = None
    ) -> Dashboard:
        """그 달(KST)에 시작한 세션 기준. 대기 예약 수·계좌는 지금 값 (달과 무관).

        `mentor_id`는 달력 날짜별 수만 거른다 (A123).
        """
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
            day_mentor_id=mentor_id,
        )

    async def todos(self, cohort_id: uuid.UUID) -> DashboardTodos:
        """운영진 할 일 (A123). 지금 기준, 달과 무관."""
        now = self._clock.now()
        today = business_date(now)
        settings = await self._settings.get_by_cohort(cohort_id)
        allow_one = bool(settings and settings.allow_1_on_1)
        allow_team = bool(settings and settings.allow_team_mentoring)
        one_session = settings.allowed_duration if settings else DEFAULT_SESSION_MINUTES

        unrecorded, unrecorded_total = await self._sessions.list_unrecorded(
            cohort_id, before=now, limit=TODO_LIMIT, offset=0
        )
        failed, failed_total = await self._sessions.list_with_failed_artifacts(
            cohort_id, limit=TODO_LIMIT
        )
        enrolled = await self._roster.enrolled_in_cohort(cohort_id)
        enrolled_by_id = {s.id: s for s in enrolled}
        teams = await self._teams.list_by_cohort(cohort_id)
        teams_by_id = {t.id: t for t in teams}
        accounts = await self._accounts.list_by_cohort(cohort_id)

        # 남은 시간 부족: 만료되지 않은 계좌 중 남은 시간 < 1회 진행 시간 (1:1은 수강 중만), 적은 순
        low: list[OwnerTodo] = []
        for a in accounts:
            if a.is_expired(today) or a.remaining_minutes >= one_session:
                continue
            if a.student_id is not None and a.student_id in enrolled_by_id:
                name = enrolled_by_id[a.student_id].name
                low.append(OwnerTodo("STUDENT", a.student_id, name, a.remaining_minutes))
            elif a.team_id is not None and a.team_id in teams_by_id:
                team = teams_by_id[a.team_id]
                low.append(OwnerTodo("TEAM", a.team_id, team.label, a.remaining_minutes))
        low.sort(key=lambda t: (t.remaining_minutes or 0, t.name))

        # 시간 미지급: 1:1 허용이면 계좌 없는 수강 중 수강생, 팀 허용이면 계좌 없는 팀
        student_accounts = {a.student_id for a in accounts if a.student_id is not None}
        team_accounts = {a.team_id for a in accounts if a.team_id is not None}
        ungranted: list[OwnerTodo] = []
        if allow_one:
            ungranted += [
                OwnerTodo("STUDENT", s.id, s.name) for s in enrolled if s.id not in student_accounts
            ]
        if allow_team:
            ungranted += [
                OwnerTodo("TEAM", t.id, t.label) for t in teams if t.id not in team_accounts
            ]

        # 팀 미배정: 팀 멘토링 허용 기수의 팀 없는 수강 중 수강생 (이름순)
        unassigned: list[Student] = []
        if allow_team:
            in_team = await self._teams.team_of_students([s.id for s in enrolled])
            unassigned = sorted((s for s in enrolled if s.id not in in_team), key=lambda s: s.name)

        return DashboardTodos(
            unrecorded=TodoGroup(total=unrecorded_total, items=unrecorded),
            low_balance=_group(low),
            ungranted=_group(ungranted),
            unassigned=_group(unassigned),
            recording_failed=TodoGroup(total=failed_total, items=failed),
        )
