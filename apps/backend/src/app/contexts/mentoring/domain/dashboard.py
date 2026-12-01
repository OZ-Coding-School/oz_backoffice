"""멘토링 대시보드 집계 (decisions A122, 기존 멘토링 툴 '진행 현황').

세션 상태를 예정(진행 중 포함)·완료·노쇼·취소 네 칸으로 센다. 합계는 취소를 뺀 수, 완료율은
완료 ÷ 합계(기존 툴 `buildCampCohortRows`)다. 순수 계산만 두고 조회는 서비스가 한다.
"""

import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime

from app.contexts.mentoring.domain.balance import BalanceAccount
from app.contexts.mentoring.domain.enums import MentoringSessionStatus
from app.contexts.mentoring.domain.session import MentoringSession
from app.shared.time import business_date

_UPCOMING = (MentoringSessionStatus.SCHEDULED, MentoringSessionStatus.IN_PROGRESS)


@dataclass(slots=True)
class StatusCounts:
    scheduled: int = 0  # 진행 중 포함
    completed: int = 0
    no_show: int = 0
    canceled: int = 0

    def add(self, status: MentoringSessionStatus) -> None:
        if status in _UPCOMING:
            self.scheduled += 1
        elif status is MentoringSessionStatus.COMPLETED:
            self.completed += 1
        elif status is MentoringSessionStatus.NO_SHOW:
            self.no_show += 1
        else:
            self.canceled += 1

    @property
    def total(self) -> int:
        """취소를 뺀 세션 수."""
        return self.scheduled + self.completed + self.no_show

    @property
    def completion_rate(self) -> int:
        """완료 ÷ 합계 (%, 반올림). 세션이 없으면 0."""
        return 0 if self.total == 0 else round(self.completed * 100 / self.total)


@dataclass(frozen=True, slots=True)
class MentorProgress:
    mentor_id: uuid.UUID
    month: StatusCounts
    cohort_total: int  # 그 기수 누적 (취소 제외)


@dataclass(frozen=True, slots=True)
class BalanceTotals:
    account_count: int = 0
    total_minutes: int = 0
    held_minutes: int = 0
    used_minutes: int = 0

    @property
    def remaining_minutes(self) -> int:
        return self.total_minutes - self.held_minutes - self.used_minutes


@dataclass(frozen=True, slots=True)
class Dashboard:
    summary: StatusCounts
    pending_requests: int
    unrecorded: int  # 그 달에 시작했는데 기록이 없는 세션 (지금 기준)
    mentors: list[MentorProgress]
    days: dict[date, StatusCounts] = field(default_factory=dict)
    one_on_one: BalanceTotals = field(default_factory=BalanceTotals)
    team: BalanceTotals = field(default_factory=BalanceTotals)


def balance_totals(accounts: Iterable[BalanceAccount]) -> tuple[BalanceTotals, BalanceTotals]:
    """(1:1, 팀) 계좌 합계."""
    sums: dict[bool, list[int]] = {True: [0, 0, 0, 0], False: [0, 0, 0, 0]}
    for a in accounts:
        row = sums[a.team_id is None]
        row[0] += 1
        row[1] += a.total_minutes
        row[2] += a.held_minutes
        row[3] += a.used_minutes
    one, team = (BalanceTotals(*sums[True]), BalanceTotals(*sums[False]))
    return one, team


def build_dashboard(
    *,
    sessions: Iterable[MentoringSession],
    cohort_totals: dict[uuid.UUID, int],
    assigned_mentor_ids: Iterable[uuid.UUID],
    pending_requests: int,
    accounts: Iterable[BalanceAccount],
    now: datetime,
    day_mentor_id: uuid.UUID | None = None,
) -> Dashboard:
    """그 달 세션으로 요약·멘토별·날짜별을 센다. 배정된 멘토는 세션이 없어도 0으로 넣는다.

    `day_mentor_id`가 있으면 날짜별 수만 그 멘토로 거른다 (달력 멘토 필터, A123).
    """
    summary = StatusCounts()
    by_mentor: dict[uuid.UUID, StatusCounts] = {m: StatusCounts() for m in assigned_mentor_ids}
    days: dict[date, StatusCounts] = {}
    unrecorded = 0
    for s in sessions:
        summary.add(s.status)
        by_mentor.setdefault(s.mentor_id, StatusCounts()).add(s.status)
        if day_mentor_id is None or s.mentor_id == day_mentor_id:
            days.setdefault(business_date(s.starts_at), StatusCounts()).add(s.status)
        if s.status in _UPCOMING and s.starts_at < now:
            unrecorded += 1
    mentors = sorted(
        (
            MentorProgress(mentor_id=m, month=c, cohort_total=cohort_totals.get(m, 0))
            for m, c in by_mentor.items()
        ),
        key=lambda p: (-p.cohort_total, -p.month.total, str(p.mentor_id)),
    )
    one, team = balance_totals(accounts)
    return Dashboard(
        summary=summary,
        pending_requests=pending_requests,
        unrecorded=unrecorded,
        mentors=mentors,
        days=dict(sorted(days.items())),
        one_on_one=one,
        team=team,
    )
