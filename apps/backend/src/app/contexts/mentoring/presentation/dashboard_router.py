"""멘토링 대시보드 API — 운영진 (decisions A122).

GET /admin/cohorts/{cohort_id}/mentoring/dashboard?month=YYYY-MM
권한 `mentoring.dashboard.read`(기수 범위)
"""

import uuid
from datetime import date
from typing import Annotated, cast

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field

from app.contexts.access.presentation.dependencies import require_permission
from app.contexts.identity.application.auth_service import UserQueries
from app.contexts.identity.domain.entities import User
from app.contexts.mentoring.application.assignment_service import MentorDirectory
from app.contexts.mentoring.application.dashboard_queries import DashboardQueries
from app.contexts.mentoring.domain.dashboard import BalanceTotals, StatusCounts
from app.contexts.mentoring.infrastructure.repositories import (
    TortoiseBalanceAccountRepository,
    TortoiseCohortMentorRepository,
    TortoiseMentoringRequestRepository,
    TortoiseMentoringSessionRepository,
)
from app.core.clock import Clock
from app.core.dependencies import get_clock

router = APIRouter(
    prefix="/admin/cohorts/{cohort_id}/mentoring/dashboard", tags=["admin-mentoring-dashboard"]
)

DashboardReader = Annotated[
    User, Depends(require_permission("mentoring.dashboard.read", cohort_param="cohort_id"))
]
MONTH_PATTERN = r"^\d{4}-(0[1-9]|1[0-2])$"


class StatusCountsResponse(BaseModel):
    scheduled: int = Field(description="예정 (진행 중 포함)")
    completed: int
    no_show: int
    canceled: int
    total: int = Field(description="취소를 뺀 세션 수")

    @classmethod
    def of(cls, c: StatusCounts) -> "StatusCountsResponse":
        return cls(
            scheduled=c.scheduled,
            completed=c.completed,
            no_show=c.no_show,
            canceled=c.canceled,
            total=c.total,
        )


class SummaryResponse(StatusCountsResponse):
    completion_rate: int = Field(description="완료 ÷ 합계 (%, 반올림)")
    pending_requests: int = Field(description="지금 승인 대기 중인 예약 (달과 무관)")
    unrecorded: int = Field(description="그 달에 시작했는데 기록이 없는 세션 (지금 기준)")


class MentorProgressResponse(BaseModel):
    mentor_id: uuid.UUID
    mentor_name: str = Field(description="실명 (가입 전 멘토는 빈 문자열)")
    mentor_display_name: str
    month: StatusCountsResponse
    cohort_total: int = Field(description="이 기수 누적 세션 수 (취소 제외)")


class DayResponse(StatusCountsResponse):
    date: date


class BalanceTotalsResponse(BaseModel):
    account_count: int
    total_minutes: int = Field(description="지급(조정 포함)")
    held_minutes: int = Field(description="차감 예정")
    used_minutes: int
    remaining_minutes: int

    @classmethod
    def of(cls, b: BalanceTotals) -> "BalanceTotalsResponse":
        return cls(
            account_count=b.account_count,
            total_minutes=b.total_minutes,
            held_minutes=b.held_minutes,
            used_minutes=b.used_minutes,
            remaining_minutes=b.remaining_minutes,
        )


class DashboardResponse(BaseModel):
    month: str = Field(description="YYYY-MM")
    summary: SummaryResponse
    mentors: list[MentorProgressResponse] = Field(description="누적 많은 순, 배정된 멘토는 0도")
    days: list[DayResponse] = Field(description="세션이 있는 날짜만, 날짜 순")
    one_on_one: BalanceTotalsResponse = Field(description="1:1 계좌 합계 (달과 무관)")
    team: BalanceTotalsResponse = Field(description="팀 계좌 합계 (달과 무관)")


def get_dashboard_queries(clock: Annotated[Clock, Depends(get_clock)]) -> DashboardQueries:
    return DashboardQueries(
        sessions=TortoiseMentoringSessionRepository(),
        requests=TortoiseMentoringRequestRepository(),
        assignments=TortoiseCohortMentorRepository(),
        accounts=TortoiseBalanceAccountRepository(),
        clock=clock,
    )


@router.get("", response_model=DashboardResponse)
async def get_dashboard(
    cohort_id: uuid.UUID,
    _: DashboardReader,
    request: Request,
    queries: Annotated[DashboardQueries, Depends(get_dashboard_queries)],
    month: Annotated[str, Query(pattern=MONTH_PATTERN, description="YYYY-MM (KST)")],
) -> DashboardResponse:
    year, m = month.split("-")
    result = await queries.get(cohort_id, date(int(year), int(m), 1))
    mentors_dir = cast("MentorDirectory", request.app.state.mentor_queries)
    users_q = cast("UserQueries", request.app.state.user_queries)
    mentors = await mentors_dir.get_many([p.mentor_id for p in result.mentors])
    users = await users_q.get_many([m.user_id for m in mentors.values() if m.user_id])
    rows: list[MentorProgressResponse] = []
    for p in result.mentors:
        mentor = mentors.get(p.mentor_id)
        user = users.get(mentor.user_id) if mentor and mentor.user_id else None
        real = user.name if user else ""
        rows.append(
            MentorProgressResponse(
                mentor_id=p.mentor_id,
                mentor_name=real,
                mentor_display_name=mentor.display_name(real) if mentor else "",
                month=StatusCountsResponse.of(p.month),
                cohort_total=p.cohort_total,
            )
        )
    s = result.summary
    return DashboardResponse(
        month=month,
        summary=SummaryResponse(
            **StatusCountsResponse.of(s).model_dump(),
            completion_rate=s.completion_rate,
            pending_requests=result.pending_requests,
            unrecorded=result.unrecorded,
        ),
        mentors=rows,
        days=[
            DayResponse(date=d, **StatusCountsResponse.of(c).model_dump())
            for d, c in result.days.items()
        ],
        one_on_one=BalanceTotalsResponse.of(result.one_on_one),
        team=BalanceTotalsResponse.of(result.team),
    )
