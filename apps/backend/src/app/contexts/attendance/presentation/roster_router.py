"""출결 수강생 연결 API (decisions T3·T18·T31·T33, 계획 AT-4a·AT-4c).

GET /admin/cohorts/{cohort_id}/attendance/roster                 수강생 연결 목록 (roster.read)
PUT /admin/cohorts/{cohort_id}/attendance/roster/{student_id}    ZEP 닉네임·Discord·일시 제외
                                                                 (roster.manage)
GET  /admin/cohorts/{cohort_id}/attendance/discord/members        기수 디스코드 서버 멤버
                                                                 (roster.read, AT-4b)
POST /admin/cohorts/{cohort_id}/attendance/discord/test           시험 DM — 운영진 본인에게만
                                                                 (roster.manage, T31)
POST /admin/cohorts/{cohort_id}/attendance/hrd/sync               날짜별 HRD 다시 동기화
                                                                 (monitor.manage, T49)
"""

import datetime as dt
import uuid
from datetime import date, datetime
from typing import Annotated, cast

import httpx
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from app.contexts.access.presentation.dependencies import require_permission
from app.contexts.attendance.application.connection import AttendanceConnectionService
from app.contexts.attendance.application.discord_tools import (
    AttendanceDiscordService,
    DiscordToolsDirectory,
)
from app.contexts.attendance.application.hrd_sync import (
    HrdAttendanceSyncService,
    HrdSyncDirectory,
)
from app.contexts.attendance.application.roster import (
    AttendanceRosterService,
    ExcludedReason,
    NicknameSource,
    RosterDirectory,
    RosterEntry,
    RosterLink,
)
from app.contexts.attendance.domain.enums import DmTemplate
from app.contexts.attendance.infrastructure.repositories import (
    TortoiseAttendanceRecordStore,
    TortoiseAttendanceSettingsRepository,
    TortoiseCorrectionStore,
    TortoiseDayHistoryStore,
)
from app.contexts.attendance.presentation.connection_router import get_connection_service
from app.contexts.audit.application.recorder import AuditRecorder
from app.contexts.identity.domain.entities import User
from app.core.clock import Clock
from app.core.config import Settings
from app.core.dependencies import get_app_settings, get_clock, get_http_client
from app.core.hrd import build_hrd_client
from app.core.uow import UnitOfWork
from app.shared.time import business_date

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


def get_discord_service(
    request: Request,
    connection: Annotated[AttendanceConnectionService, Depends(get_connection_service)],
) -> AttendanceDiscordService:
    return AttendanceDiscordService(
        directory=cast("DiscordToolsDirectory", request.app.state.attendance_cohorts),
        settings=TortoiseAttendanceSettingsRepository(),
        access=connection,
    )


DiscordDep = Annotated[AttendanceDiscordService, Depends(get_discord_service)]


MonitorManager = Annotated[
    User, Depends(require_permission("attendance.monitor.manage", cohort_param="cohort_id"))
]


def get_hrd_sync_service(
    request: Request,
    settings: Annotated[Settings, Depends(get_app_settings)],
    http: Annotated[httpx.AsyncClient, Depends(get_http_client)],
    clock: Annotated[Clock, Depends(get_clock)],
) -> HrdAttendanceSyncService:
    return HrdAttendanceSyncService(
        directory=cast("HrdSyncDirectory", request.app.state.attendance_cohorts),
        settings=TortoiseAttendanceSettingsRepository(),
        store=TortoiseAttendanceRecordStore(),
        histories=TortoiseDayHistoryStore(),
        corrections=TortoiseCorrectionStore(),
        source=build_hrd_client(settings, http),
        audit=cast("AuditRecorder", request.app.state.audit_recorder),
        clock=clock,
        uow=UnitOfWork(),
    )


HrdSyncDep = Annotated[HrdAttendanceSyncService, Depends(get_hrd_sync_service)]


class AttendanceRosterLinkFields(BaseModel):
    zep_nickname: str | None = Field(
        max_length=100,
        description="ZEP 닉네임. 비우면 자동(`과정코드_기수(2자리)_이름` + 동명이인 A·B·C)으로 "
        "되돌리고, 지금 값과 다르면 직접 지정(manual)",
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
    zep_nickname: str | None = Field(
        description="판정에 쓰는 ZEP 닉네임 "
        "(없으면 null — 자동 값이 다른 수강생의 직접 지정 값과 겹침)"
    )
    zep_nickname_source: NicknameSource | None = Field(description="auto 자동 · manual 운영진 지정")
    zep_nickname_changed_at: datetime | None = Field(
        description="자동 닉네임이 처음 채운 뒤 바뀐 시각 (동명이인 추가·이름 변경). "
        "수강생이 ZEP 닉네임을 바꿔야 한다는 뜻"
    )
    duplicate_name: bool = Field(
        description="같은 기수에 같은 이름이 있어 자동 닉네임에 A·B·C 구분자를 붙임"
    )
    discord_user_id: str | None
    paused_from: date | None
    paused_until: date | None
    pause_reason: str | None
    hrd_trainee_id: str | None = Field(
        description="HRD-Net 훈련생 ID. 명단 동기화가 Airtable `고유 ID`로 채움 (없으면 null, T50)"
    )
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
            zep_nickname=link.zep_nickname,
            zep_nickname_source=link.zep_nickname_source,
            zep_nickname_changed_at=link.zep_nickname_changed_at,
            duplicate_name=e.duplicate_name,
            discord_user_id=link.discord_user_id,
            paused_from=link.paused_from,
            paused_until=link.paused_until,
            pause_reason=link.pause_reason,
            hrd_trainee_id=s.hrd_trainee_id,
            monitored=e.monitored,
            excluded_reason=e.excluded_reason,
        )


class AttendanceRosterCounts(BaseModel):
    total: int
    monitored: int = Field(description="오늘 감시 대상")
    duplicate_name: int = Field(description="동명이인 (자동 닉네임에 구분자)")
    no_nickname: int = Field(description="닉네임 없음")
    hrd_unlinked: int = Field(description="HRD 훈련생과 연결 안 됨")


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
            duplicate_name=view.duplicate_name_count,
            no_nickname=view.no_nickname_count,
            hrd_unlinked=view.hrd_unlinked_count,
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


class AttendanceDiscordMemberResponse(BaseModel):
    id: str = Field(description="Discord 사용자 ID")
    name: str = Field(description="서버 별명 > 표시 이름 > 사용자 이름")
    username: str
    student_id: uuid.UUID | None = Field(description="이 ID로 연결된 이 기수 수강생 (없으면 null)")
    student_name: str | None


class AttendanceDiscordMembersResponse(BaseModel):
    items: list[AttendanceDiscordMemberResponse]


@router.get(
    "/cohorts/{cohort_id}/attendance/discord/members",
    response_model=AttendanceDiscordMembersResponse,
)
async def get_discord_members(
    cohort_id: uuid.UUID, _: RosterReader, service: DiscordDep
) -> AttendanceDiscordMembersResponse:
    """기수 디스코드 서버의 멤버(봇 제외, 이름순). 서버가 연결되지 않았으면 422
    `discord_guild_not_linked`, 봇이 서버에 없으면 422 `discord_bot_not_in_guild`,
    Discord 설정이 없거나 호출이 실패하면 503. console이면 빈 목록."""
    members = await service.members(cohort_id)
    return AttendanceDiscordMembersResponse(
        items=[
            AttendanceDiscordMemberResponse(
                id=m.id,
                name=m.name,
                username=m.username,
                student_id=m.student_id,
                student_name=m.student_name,
            )
            for m in members
        ]
    )


class AttendanceDiscordTestRequest(BaseModel):
    template: DmTemplate = Field(
        description="고정 문구 (즉시 DM 10종: 미입실·지각·휴식 복귀·1회 초과 첫 번째/두 번째부터·"
        "하루 초과·참여 시간 절반 미만·조퇴 예정·결석 예정·중도 퇴실, 처리 결과 4종: 휴식 처리·"
        "휴식 + 경고·경고 취소·정정 불필요, 정정 3종: 정정 처리·변경·취소, T62 ⑥·T63 ⑧)"
    )
    student_id: uuid.UUID | None = Field(
        default=None, description="문구의 `{이름}`에 넣을 수강생 (없으면 운영진 이름)"
    )


class AttendanceDiscordTestResponse(BaseModel):
    sent: bool = Field(description="실제로 보냈는지 (Discord가 console이면 false)")
    content: str = Field(description="보낸 문구")


@router.post(
    "/cohorts/{cohort_id}/attendance/discord/test",
    response_model=AttendanceDiscordTestResponse,
)
async def send_discord_test(
    cohort_id: uuid.UUID,
    body: AttendanceDiscordTestRequest,
    admin: RosterManager,
    service: DiscordDep,
    clock: Annotated[Clock, Depends(get_clock)],
) -> AttendanceDiscordTestResponse:
    """고른 고정 문구에 그 기수 설정 기준 예시 값을 넣어 **요청한 운영진 본인**에게 `[시험]` DM을
    보낸다(T31·T62 ⑥). 직원 디스코드 ID가 없으면 422 `staff_discord_id_missing`, DM이 막혔으면
    422 `discord_dm_blocked`."""
    result = await service.send_test(
        cohort_id,
        template=body.template,
        student_id=body.student_id,
        actor_id=admin.id,
        today=business_date(clock.now()),
    )
    return AttendanceDiscordTestResponse(sent=result.sent, content=result.content)


# ---------------------------------------------------------------- HRD 다시 동기화 (AT-8b, T49)
class HrdSyncRequest(BaseModel):
    date: dt.date = Field(description="다시 동기화할 날짜 (한국 날짜, 오늘까지)")


class HrdSyncResultResponse(BaseModel):
    date: dt.date
    hrd_rows: int = Field(description="그날 HRD 출결 행 수")
    created: int = Field(description="새로 만든 일자 행")
    updated: int = Field(description="HRD 값이 바뀐 일자 행")
    unlinked: int = Field(description="수강생과 연결되지 않아 저장하지 않은 HRD 행")
    reflected: int = Field(description="'반영됨'이 된 출결 정정 (지난 날만, AT-12b)")


@router.post("/cohorts/{cohort_id}/attendance/hrd/sync", response_model=HrdSyncResultResponse)
async def resync_hrd_attendance(
    cohort_id: uuid.UUID, body: HrdSyncRequest, admin: MonitorManager, service: HrdSyncDep
) -> HrdSyncResultResponse:
    """그날 HRD 출결을 다시 받아 일자 행을 덮어쓴다(T49·T53).
    오늘 이후 날짜면 422 `attendance_hrd_sync_future`, 기수에 HRD 과정 ID가 없으면 404
    `hrd_course_missing`, HRD 설정이 없으면 503 `hrd_not_configured`,
    호출이 실패하면 503 `hrd_unavailable`."""
    result = await service.resync(cohort_id, body.date, actor_id=admin.id)
    return HrdSyncResultResponse(
        date=result.day,
        hrd_rows=result.hrd_rows,
        created=result.created,
        updated=result.updated,
        unlinked=result.unlinked,
        reflected=result.reflected,
    )
