"""운영진 홈 처리할 일 (GET /admin/home, decisions A124·F109).

운영진(STAFF)만 부른다. 섹션마다 해당 권한이 있을 때만 채우고, 없으면 null이다.
건수만 돌려주고 목록은 각 화면에서 본다.
"""

import uuid
from datetime import date
from typing import Annotated, cast

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from app.contexts.access.application.admin_home import (
    AdminHomeReader,
    HomeCohort,
)
from app.contexts.access.presentation.dependencies import ApprovedUser, PermissionCheckerDep
from app.contexts.identity.domain.enums import AccountType
from app.core.clock import Clock
from app.core.dependencies import get_clock
from app.shared.errors import PermissionDeniedError

router = APIRouter(prefix="/admin/home", tags=["admin-home"])


class HomeCohortResponse(BaseModel):
    id: uuid.UUID
    bootcamp_name: str
    cohort_number: int

    @classmethod
    def of(cls, c: HomeCohort) -> "HomeCohortResponse":
        return cls(id=c.id, bootcamp_name=c.bootcamp_name, cohort_number=c.cohort_number)


class HomeApprovalsResponse(BaseModel):
    students: int | None = Field(description="수강생 가입 대기 (볼 수 없으면 null)")
    mentors: int | None = Field(description="멘토 가입 대기 (볼 수 없으면 null)")
    staff: int | None = Field(
        description="운영진 가입 대기 (`staff.registration.read` 없으면 null)"
    )


class HomeMentoringTodoResponse(BaseModel):
    cohort: HomeCohortResponse
    pending_requests: int = Field(description="승인 대기 예약")
    unrecorded: int = Field(description="기록 미제출 세션")
    low_balance: int = Field(description="남은 시간 부족")
    ungranted: int = Field(description="시간 미지급")
    unassigned: int = Field(description="팀 미배정 수강생")
    recording_failed: int = Field(description="녹화 수집 실패 세션")


class HomeContractsResponse(BaseModel):
    draft: int = Field(description="작성 중")
    in_progress: int = Field(description="진행 중 (서명 대기)")
    ending_soon: int = Field(description="서명 완료·이행 중이면서 종료일이 오늘부터 30일 안")


class HomeSettlementTodoResponse(BaseModel):
    cohort: HomeCohortResponse
    month: str = Field(description="YYYY-MM")
    open_settlements: int = Field(description="마감 안 한 정산서")
    unsettled_sessions: int = Field(description="어떤 정산서에도 들지 않은 기록된 세션 (집계 필요)")


class AdminHomeResponse(BaseModel):
    approvals: HomeApprovalsResponse | None
    mentoring: list[HomeMentoringTodoResponse] | None = Field(
        description="담당 진행 중 기수 중 할 일이 있는 기수 (`mentoring.dashboard.read`)"
    )
    contracts: HomeContractsResponse | None = Field(description="`educator.contract.read`")
    settlements: list[HomeSettlementTodoResponse] | None = Field(
        description="이번 달 이전 (기수, 월)별, 오래된 달부터 (`mentoring.settlement.read`)"
    )


def get_admin_home_reader(request: Request) -> AdminHomeReader:
    return cast("AdminHomeReader", request.app.state.admin_home)


def _month(value: date) -> str:
    return value.strftime("%Y-%m")


@router.get("", response_model=AdminHomeResponse)
async def admin_home(
    user: ApprovedUser,
    checker: PermissionCheckerDep,
    reader: Annotated[AdminHomeReader, Depends(get_admin_home_reader)],
    clock: Annotated[Clock, Depends(get_clock)],
) -> AdminHomeResponse:
    if user.account_type is not AccountType.STAFF:
        raise PermissionDeniedError("운영진만 볼 수 있습니다.", code="staff_only")
    home = await reader.read(user.id, checker=checker, clock=clock)
    a = home.approvals
    c = home.contracts
    return AdminHomeResponse(
        approvals=HomeApprovalsResponse(students=a.students, mentors=a.mentors, staff=a.staff)
        if a
        else None,
        mentoring=[
            HomeMentoringTodoResponse(
                cohort=HomeCohortResponse.of(t.cohort),
                pending_requests=t.pending_requests,
                unrecorded=t.unrecorded,
                low_balance=t.low_balance,
                ungranted=t.ungranted,
                unassigned=t.unassigned,
                recording_failed=t.recording_failed,
            )
            for t in home.mentoring
        ]
        if home.mentoring is not None
        else None,
        contracts=HomeContractsResponse(
            draft=c.draft, in_progress=c.in_progress, ending_soon=c.ending_soon
        )
        if c
        else None,
        settlements=[
            HomeSettlementTodoResponse(
                cohort=HomeCohortResponse.of(s.cohort),
                month=_month(s.month),
                open_settlements=s.open_settlements,
                unsettled_sessions=s.unsettled_sessions,
            )
            for s in home.settlements
        ]
        if home.settlements is not None
        else None,
    )
