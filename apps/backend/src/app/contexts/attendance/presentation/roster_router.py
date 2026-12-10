"""출결 수강생 연결 API (decisions T3·T18·T31, 계획 AT-4a).

GET /admin/cohorts/{cohort_id}/attendance/roster                 수강생 연결 목록 (roster.read)
PUT /admin/cohorts/{cohort_id}/attendance/roster/{student_id}    ZEP 닉네임·Discord·일시 제외
                                                                 (roster.manage)
"""

import uuid
from datetime import date
from typing import Annotated, cast

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from app.contexts.access.presentation.dependencies import require_permission
from app.contexts.attendance.application.roster import (
    AttendanceRosterService,
    ExcludedReason,
    NicknameSource,
    RosterDirectory,
    RosterEntry,
    RosterLink,
)
from app.contexts.identity.domain.entities import User
from app.core.clock import Clock
from app.core.dependencies import get_clock

router = APIRouter(prefix="/admin", tags=["admin-attendance"])

RosterReader = Annotated[
    User, Depends(require_permission("attendance.roster.read", cohort_param="cohort_id"))
]
RosterManager = Annotated[
    User, Depends(require_permission("attendance.roster.manage", cohort_param="cohort_id"))
]


def get_roster_service(
    request: Request, clock: Annotated[Clock, Depends(get_clock)]
) -> AttendanceRosterService:
    return AttendanceRosterService(
        directory=cast("RosterDirectory", request.app.state.attendance_cohorts), clock=clock
    )


ServiceDep = Annotated[AttendanceRosterService, Depends(get_roster_service)]


class AttendanceRosterLinkFields(BaseModel):
    zep_nickname: str | None = Field(
        max_length=100,
        description="ZEP 닉네임. 비우거나 기본값(`과정코드_기수_이름`)과 같으면 기본값을 쓴다",
    )
    discord_user_id: str | None = Field(
        pattern=r"^\d{17,20}$", description="수강생 Discord 사용자 ID (숫자 17~20자리)"
    )
    paused_from: date | None = Field(description="일시 감시 제외 시작일 (null이면 제외 없음)")
    paused_until: date | None = Field(description="일시 감시 제외 끝일 (null이면 끝 없음)")
    pause_reason: str | None = Field(
        max_length=200, description="일시 감시 제외 사유 (시작일이 있으면 필수)"
    )


class AttendanceRosterEntryResponse(BaseModel):
    student_id: uuid.UUID
    name: str
    status: str = Field(description="수강 상태 (ENROLLED·COMPLETED·DROPPED…)")
    zep_nickname: str = Field(description="판정에 쓰는 닉네임 (저장값 또는 기본값)")
    zep_nickname_source: NicknameSource = Field(description="saved 저장값 · default 기본값")
    default_zep_nickname: str = Field(description="기본값 `과정코드_기수_이름`")
    needs_nickname: bool = Field(
        description="동명이인 - ZEP 닉네임 구분 필요 (닉네임을 저장하면 false)"
    )
    discord_user_id: str | None
    paused_from: date | None
    paused_until: date | None
    pause_reason: str | None
    monitored: bool = Field(description="오늘 감시 대상인지")
    excluded_reason: ExcludedReason | None = Field(
        description="not_enrolled 수강 중이 아님 · paused 일시 감시 제외 기간"
    )

    @classmethod
    def of(cls, e: RosterEntry) -> "AttendanceRosterEntryResponse":
        s, link = e.student, e.student.link
        return cls(
            student_id=s.student_id,
            name=s.name,
            status=s.status,
            zep_nickname=e.nickname,
            zep_nickname_source=e.nickname_source,
            default_zep_nickname=e.default_nickname,
            needs_nickname=e.needs_nickname,
            discord_user_id=link.discord_user_id,
            paused_from=link.paused_from,
            paused_until=link.paused_until,
            pause_reason=link.pause_reason,
            monitored=e.monitored,
            excluded_reason=e.excluded_reason,
        )


class AttendanceRosterCounts(BaseModel):
    total: int
    monitored: int = Field(description="오늘 감시 대상")
    needs_nickname: int = Field(description="동명이인 - ZEP 닉네임 구분 필요")


class AttendanceRosterResponse(BaseModel):
    items: list[AttendanceRosterEntryResponse]
    counts: AttendanceRosterCounts


@router.get("/cohorts/{cohort_id}/attendance/roster", response_model=AttendanceRosterResponse)
async def get_roster(
    cohort_id: uuid.UUID, _: RosterReader, service: ServiceDep
) -> AttendanceRosterResponse:
    """기수 수강생(원천에서 삭제된 행 제외, 이름순) 전체와 출결 연결. 한 기수라 페이지 없이 준다."""
    view = await service.roster(cohort_id)
    return AttendanceRosterResponse(
        items=[AttendanceRosterEntryResponse.of(e) for e in view.entries],
        counts=AttendanceRosterCounts(
            total=len(view.entries),
            monitored=view.monitored_count,
            needs_nickname=view.needs_nickname_count,
        ),
    )


@router.put(
    "/cohorts/{cohort_id}/attendance/roster/{student_id}",
    response_model=AttendanceRosterEntryResponse,
)
async def update_roster_link(
    cohort_id: uuid.UUID,
    student_id: uuid.UUID,
    body: AttendanceRosterLinkFields,
    admin: RosterManager,
    service: ServiceDep,
) -> AttendanceRosterEntryResponse:
    """수강생 한 명의 연결을 통째로 저장한다. 닉네임·Discord ID가 같은 기수 다른 수강생과
    겹치면 409 `attendance_nickname_taken`·`attendance_discord_taken`, 기간·사유가 맞지 않으면
    422 `invalid_student_attendance`. 다른 기수 수강생이면 404."""
    entry = await service.update(
        cohort_id,
        student_id,
        RosterLink(
            zep_nickname=body.zep_nickname,
            discord_user_id=body.discord_user_id,
            paused_from=body.paused_from,
            paused_until=body.paused_until,
            pause_reason=body.pause_reason,
        ),
        actor_id=admin.id,
    )
    return AttendanceRosterEntryResponse.of(entry)
