"""멘토링 대시보드 API — 운영진 (decisions A122·A123).

GET /admin/cohorts/{cohort_id}/mentoring/dashboard?month=YYYY-MM&mentor_id=
권한 `mentoring.dashboard.read`(기수 범위)
"""

import uuid
from datetime import date, datetime
from typing import Annotated, Literal, cast

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field

from app.contexts.access.presentation.dependencies import require_permission
from app.contexts.identity.application.auth_service import UserQueries
from app.contexts.identity.domain.entities import User
from app.contexts.mentoring.application.assignment_service import MentorDirectory
from app.contexts.mentoring.application.dashboard_queries import (
    DashboardQueries,
    DashboardTodos,
    EnrolledRoster,
)
from app.contexts.mentoring.application.dashboard_queries import OwnerTodo as OwnerTodoItem
from app.contexts.mentoring.domain.dashboard import BalanceTotals, StatusCounts
from app.contexts.mentoring.domain.session import MentoringSession
from app.contexts.mentoring.infrastructure.repositories import (
    TortoiseBalanceAccountRepository,
    TortoiseCohortMentoringSettingsRepository,
    TortoiseCohortMentorRepository,
    TortoiseMentoringRequestRepository,
    TortoiseMentoringSessionRepository,
    TortoiseMentoringTeamRepository,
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


class SessionTodo(BaseModel):
    session_id: uuid.UUID
    request_id: uuid.UUID = Field(description="예약 관리 패널로 열 예약")
    mentor_id: uuid.UUID
    title: str
    starts_at: datetime

    @classmethod
    def of(cls, s: MentoringSession) -> "SessionTodo":
        return cls(
            session_id=s.id,
            request_id=s.request_id,
            mentor_id=s.mentor_id,
            title=s.title,
            starts_at=s.starts_at,
        )


class SessionTodoGroup(BaseModel):
    total: int
    items: list[SessionTodo] = Field(description="앞의 5개")


class OwnerTodo(BaseModel):
    kind: Literal["STUDENT", "TEAM"] = Field(description="1:1 수강생(students.id) 또는 팀")
    owner_id: uuid.UUID
    name: str
    remaining_minutes: int | None = Field(description="남은 시간 부족일 때만")


class OwnerTodoGroup(BaseModel):
    total: int
    items: list[OwnerTodo] = Field(description="앞의 5개")


class StudentTodo(BaseModel):
    student_id: uuid.UUID
    name: str


class StudentTodoGroup(BaseModel):
    total: int
    items: list[StudentTodo] = Field(description="앞의 5개 (이름순)")


class TodosResponse(BaseModel):
    unrecorded: SessionTodoGroup = Field(description="기록 미제출 세션 (지금 전 시작, 오래된 순)")
    low_balance: OwnerTodoGroup = Field(
        description="남은 시간이 1회 진행 시간보다 적은 계좌 (만료 제외, 적은 순)"
    )
    ungranted: OwnerTodoGroup = Field(
        description="계좌가 없는 수강 중 수강생(1:1 허용)·팀(팀 허용)"
    )
    unassigned: StudentTodoGroup = Field(description="팀 멘토링 허용 기수의 팀 없는 수강 중 수강생")
    recording_failed: SessionTodoGroup = Field(description="녹화 파일 정리에 실패한 세션 (최근 순)")

    @classmethod
    def of(cls, t: DashboardTodos) -> "TodosResponse":
        def owners(items: list[OwnerTodoItem]) -> list[OwnerTodo]:
            return [
                OwnerTodo(
                    kind=o.kind,
                    owner_id=o.owner_id,
                    name=o.name,
                    remaining_minutes=o.remaining_minutes,
                )
                for o in items
            ]

        return cls(
            unrecorded=SessionTodoGroup(
                total=t.unrecorded.total, items=[SessionTodo.of(s) for s in t.unrecorded.items]
            ),
            low_balance=OwnerTodoGroup(
                total=t.low_balance.total, items=owners(t.low_balance.items)
            ),
            ungranted=OwnerTodoGroup(total=t.ungranted.total, items=owners(t.ungranted.items)),
            unassigned=StudentTodoGroup(
                total=t.unassigned.total,
                items=[StudentTodo(student_id=s.id, name=s.name) for s in t.unassigned.items],
            ),
            recording_failed=SessionTodoGroup(
                total=t.recording_failed.total,
                items=[SessionTodo.of(s) for s in t.recording_failed.items],
            ),
        )


class DashboardResponse(BaseModel):
    month: str = Field(description="YYYY-MM")
    summary: SummaryResponse
    mentors: list[MentorProgressResponse] = Field(description="누적 많은 순, 배정된 멘토는 0도")
    days: list[DayResponse] = Field(
        description="세션이 있는 날짜만, 날짜 순. mentor_id가 있으면 그 멘토 세션만 (A123)"
    )
    one_on_one: BalanceTotalsResponse = Field(description="1:1 계좌 합계 (달과 무관)")
    team: BalanceTotalsResponse = Field(description="팀 계좌 합계 (달과 무관)")
    todos: TodosResponse = Field(description="운영진 할 일 (지금 기준, A123)")


def get_dashboard_queries(
    request: Request, clock: Annotated[Clock, Depends(get_clock)]
) -> DashboardQueries:
    return DashboardQueries(
        sessions=TortoiseMentoringSessionRepository(),
        requests=TortoiseMentoringRequestRepository(),
        assignments=TortoiseCohortMentorRepository(),
        accounts=TortoiseBalanceAccountRepository(),
        teams=TortoiseMentoringTeamRepository(),
        settings=TortoiseCohortMentoringSettingsRepository(),
        roster=cast("EnrolledRoster", request.app.state.student_queries),
        clock=clock,
    )


@router.get("", response_model=DashboardResponse)
async def get_dashboard(
    cohort_id: uuid.UUID,
    _: DashboardReader,
    request: Request,
    queries: Annotated[DashboardQueries, Depends(get_dashboard_queries)],
    month: Annotated[str, Query(pattern=MONTH_PATTERN, description="YYYY-MM (KST)")],
    mentor_id: Annotated[
        uuid.UUID | None, Query(description="달력 날짜별 수만 이 멘토로 거른다 (A123)")
    ] = None,
) -> DashboardResponse:
    year, m = month.split("-")
    result = await queries.get(cohort_id, date(int(year), int(m), 1), mentor_id=mentor_id)
    todos = await queries.todos(cohort_id)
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
        todos=TodosResponse.of(todos),
    )
