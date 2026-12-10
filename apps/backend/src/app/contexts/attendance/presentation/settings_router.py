"""출결 감시 설정·시작/중지·운영 상태·과정 알림 채널·변경 이력·점검 API (계획 AT-3a·AT-3b).

GET  /admin/cohorts/{cohort_id}/attendance/settings     감시 설정 + 알림 담당 (settings.read)
PUT  /admin/cohorts/{cohort_id}/attendance/settings     설정 저장, revision (settings.manage)
POST /admin/cohorts/{cohort_id}/attendance/start        감시 시작 (monitor.manage)
POST /admin/cohorts/{cohort_id}/attendance/stop         감시·발송 중지 (monitor.manage)
POST /admin/cohorts/{cohort_id}/attendance/status       운영 상태 전환 (settings.manage)
GET  /admin/cohorts/{cohort_id}/attendance/changes      설정 변경 이력 (settings.read, T29)
POST /admin/cohorts/{cohort_id}/attendance/setup-check  저장된 설정 점검 (settings.read, T29)
GET  /admin/bootcamps/{bootcamp_id}/attendance/slack-channel   과정 알림 채널 (settings.read)
PUT  /admin/bootcamps/{bootcamp_id}/attendance/slack-channel   (settings.manage, 과정 범위)
POST /admin/bootcamps/{bootcamp_id}/attendance/slack-channel   알림 채널 만들기 (T27)
POST /admin/cohorts/{cohort_id}/attendance/zep-log-channel      ZEP 로그 채널 만들기 (T27)

하루 중 시각은 한국 시각 "HH:MM"(24:00까지)으로 주고받는다.
"""

import uuid
from datetime import date, datetime
from typing import Annotated, Any, Literal, cast

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field

from app.contexts.access.presentation.dependencies import (
    PermissionCheckerDep,
    require_permission,
)
from app.contexts.attendance.application.channel_setup import (
    AttendanceChannelService,
    ChannelDirectory,
    CreatedChannel,
)
from app.contexts.attendance.application.connection import AttendanceConnectionService
from app.contexts.attendance.application.history import (
    AttendanceHistoryService,
    AuditReader,
    HistoryEntry,
    HistoryKind,
)
from app.contexts.attendance.application.settings_service import (
    AlertStaffMember,
    AttendanceDirectory,
    AttendanceSettingsService,
    ReadScope,
    SettingsView,
)
from app.contexts.attendance.application.setup_check import (
    AttendanceSetupChecker,
    CheckKey,
    CheckState,
)
from app.contexts.attendance.domain.enums import AdminBasis, AttendanceStatus
from app.contexts.attendance.infrastructure.repositories import (
    TortoiseAttendanceSettingsRepository,
)
from app.contexts.attendance.presentation.connection_router import get_connection_service
from app.contexts.audit.application.recorder import AuditRecorder
from app.contexts.identity.application.auth_service import UserQueries
from app.contexts.identity.domain.entities import User
from app.core.clock import Clock
from app.core.dependencies import get_clock
from app.core.uow import UnitOfWork
from app.shared.errors import BusinessRuleViolation

router = APIRouter(prefix="/admin", tags=["admin-attendance"])

SETTINGS_READ = "attendance.settings.read"
SETTINGS_MANAGE = "attendance.settings.manage"
CohortReader = Annotated[User, Depends(require_permission(SETTINGS_READ, cohort_param="cohort_id"))]
CohortManager = Annotated[
    User, Depends(require_permission(SETTINGS_MANAGE, cohort_param="cohort_id"))
]
MonitorManager = Annotated[
    User, Depends(require_permission("attendance.monitor.manage", cohort_param="cohort_id"))
]
AnyReader = Annotated[User, Depends(require_permission(SETTINGS_READ, any_scope=True))]
BootcampManager = Annotated[
    User, Depends(require_permission(SETTINGS_MANAGE, bootcamp_param="bootcamp_id"))
]


def get_settings_service(
    request: Request,
    connection: Annotated[AttendanceConnectionService, Depends(get_connection_service)],
    clock: Annotated[Clock, Depends(get_clock)],
) -> AttendanceSettingsService:
    return AttendanceSettingsService(
        settings=TortoiseAttendanceSettingsRepository(),
        directory=cast("AttendanceDirectory", request.app.state.attendance_cohorts),
        slack=connection,
        audit=cast("AuditRecorder", request.app.state.audit_recorder),
        clock=clock,
        uow=UnitOfWork(),
    )


ServiceDep = Annotated[AttendanceSettingsService, Depends(get_settings_service)]


def get_history_service(request: Request) -> AttendanceHistoryService:
    return AttendanceHistoryService(
        settings=TortoiseAttendanceSettingsRepository(),
        directory=cast("AttendanceDirectory", request.app.state.attendance_cohorts),
        audit=cast("AuditReader", request.app.state.audit_queries),
    )


def get_setup_checker(
    request: Request,
    connection: Annotated[AttendanceConnectionService, Depends(get_connection_service)],
) -> AttendanceSetupChecker:
    return AttendanceSetupChecker(
        settings=TortoiseAttendanceSettingsRepository(),
        directory=cast("AttendanceDirectory", request.app.state.attendance_cohorts),
        probe=connection,
    )


def get_channel_service(
    request: Request,
    connection: Annotated[AttendanceConnectionService, Depends(get_connection_service)],
    settings_service: ServiceDep,
) -> AttendanceChannelService:
    return AttendanceChannelService(
        settings=TortoiseAttendanceSettingsRepository(),
        settings_service=settings_service,
        directory=cast("ChannelDirectory", request.app.state.attendance_cohorts),
        slack=connection,
    )


ChannelServiceDep = Annotated[AttendanceChannelService, Depends(get_channel_service)]


def get_user_queries(request: Request) -> UserQueries:
    return cast("UserQueries", request.app.state.user_queries)


TIME_PATTERN = r"^\d{2}:\d{2}$"
CHANNEL_PATTERN = r"^[CG][A-Z0-9]{8,31}$"
DmCategory = Literal[
    "LATE_ENTRY", "NO_ENTRY", "EARLY_EXIT", "BREAK_OVER_LIMIT", "DAILY_BREAK_OVER_LIMIT"
]


def _minute(text: str) -> int:
    hour, minute = int(text[:2]), int(text[3:])
    if minute >= 60 or hour * 60 + minute > 24 * 60:
        raise BusinessRuleViolation("시각은 00:00~24:00입니다.", code="invalid_attendance_settings")
    return hour * 60 + minute


def _label(minute: int) -> str:
    return f"{minute // 60:02d}:{minute % 60:02d}"


# ---------------------------------------------------------------- 스키마
class AttendanceSettingsFields(BaseModel):
    """설정 한 문서 (PUT). 값 제한은 도메인·DB가 다시 검사한다."""

    notifications_enabled: bool = Field(description="발송 (감시 중일 때만 켤 수 있다, T15)")
    notify_slack: bool = Field(description="과정 Slack 알림 채널로 운영진 알림")
    notify_discord: bool = Field(description="수강생 Discord DM")
    zep_log_channel_id: str | None = Field(
        pattern=CHANNEL_PATTERN, description="ZEP 로그 Slack 채널 ID (여러 기수가 같은 채널 가능)"
    )
    class_days: list[int] = Field(min_length=1, max_length=7, description="수업 요일 ISO 1~7")
    entry_time: str = Field(pattern=TIME_PATTERN, description="입실 시간 (정규 일정 시작)")
    exit_time: str = Field(pattern=TIME_PATTERN, description="퇴실 시간 (정규 일정 종료)")
    late_grace_minutes: int = Field(ge=0, le=600, description="지각 유예(분)")
    lunch_start_time: str = Field(pattern=TIME_PATTERN)
    lunch_end_time: str = Field(pattern=TIME_PATTERN)
    closed_days: list[date] = Field(max_length=366, description="출결 휴강일 (T7)")
    break_limit_minutes: int = Field(ge=1, le=600, description="회당 휴식 제한(분)")
    daily_break_limit_minutes: int = Field(ge=1, le=1440, description="하루 휴식 총량(분)")
    admin_basis: AdminBasis = Field(description="행정 처리 기준: 고른 쪽 초과가 '조치 필요'")
    reentry_wait_minutes: int = Field(ge=0, le=600, description="재입실 대기(분)")
    dm_messages: dict[DmCategory, str] = Field(
        description="구분 5개 → 수강생 Discord DM 문구 (1,000자까지)"
    )

    def to_values(self) -> dict[str, object]:
        return {
            "notifications_enabled": self.notifications_enabled,
            "notify_slack": self.notify_slack,
            "notify_discord": self.notify_discord,
            "zep_log_channel_id": self.zep_log_channel_id,
            "class_days": tuple(self.class_days),
            "entry_minute": _minute(self.entry_time),
            "exit_minute": _minute(self.exit_time),
            "late_grace_minutes": self.late_grace_minutes,
            "lunch_start_minute": _minute(self.lunch_start_time),
            "lunch_end_minute": _minute(self.lunch_end_time),
            "closed_days": tuple(self.closed_days),
            "break_limit_minutes": self.break_limit_minutes,
            "daily_break_limit_minutes": self.daily_break_limit_minutes,
            "admin_basis": self.admin_basis,
            "reentry_wait_minutes": self.reentry_wait_minutes,
            "dm_messages": dict(self.dm_messages),
        }


class AttendanceSettingsUpdateRequest(AttendanceSettingsFields):
    revision: int = Field(ge=0, description="조회한 설정의 revision (다르면 409)")


class AttendanceRevisionRequest(BaseModel):
    revision: int = Field(ge=0, description="조회한 설정의 revision (다르면 409)")


class AttendanceStatusRequest(AttendanceRevisionRequest):
    status: Literal[AttendanceStatus.DRAFT, AttendanceStatus.COMPLETED, AttendanceStatus.ARCHIVED]


class AttendanceAlertStaffMemberResponse(BaseModel):
    employee_id: uuid.UUID
    name: str
    slack_member_id: str | None = Field(description="없으면 Slack에서 태그할 수 없다")


class AttendanceAlertStaffResponse(BaseModel):
    assistants: list[AttendanceAlertStaffMemberResponse] = Field(description="조교 = 기수 담당자")
    managers: list[AttendanceAlertStaffMemberResponse] = Field(
        description="매니저 = 과정 담당자 중 직위 '운영 매니저'"
    )


class AttendanceSettingsResponse(AttendanceSettingsFields):
    cohort_id: uuid.UUID
    configured: bool = Field(description="저장된 설정이 있는지 (없으면 기본값)")
    status: AttendanceStatus = Field(description="운영 상태")
    monitoring_enabled: bool
    activated_at: datetime | None = Field(description="마지막 감시 시작 시각")
    revision: int
    updated_at: datetime | None
    bootcamp_id: uuid.UUID
    bootcamp_slack_channel_id: str | None = Field(description="과정 Slack 알림 채널 (과정별)")
    alert_staff: AttendanceAlertStaffResponse = Field(
        description="알림 담당 (담당 배정에서 계산, T4)"
    )

    @classmethod
    def of(cls, view: SettingsView) -> "AttendanceSettingsResponse":
        s = view.settings

        def members(rows: tuple[AlertStaffMember, ...]) -> list[AttendanceAlertStaffMemberResponse]:
            return [
                AttendanceAlertStaffMemberResponse(
                    employee_id=m.employee_id, name=m.name, slack_member_id=m.slack_member_id
                )
                for m in rows
            ]

        return cls(
            cohort_id=s.cohort_id,
            configured=view.configured,
            status=s.status,
            monitoring_enabled=s.monitoring_enabled,
            notifications_enabled=s.notifications_enabled,
            notify_slack=s.notify_slack,
            notify_discord=s.notify_discord,
            activated_at=s.activated_at,
            zep_log_channel_id=s.zep_log_channel_id,
            class_days=list(s.class_days),
            entry_time=_label(s.entry_minute),
            exit_time=_label(s.exit_minute),
            late_grace_minutes=s.late_grace_minutes,
            lunch_start_time=_label(s.lunch_start_minute),
            lunch_end_time=_label(s.lunch_end_minute),
            closed_days=list(s.closed_days),
            break_limit_minutes=s.break_limit_minutes,
            daily_break_limit_minutes=s.daily_break_limit_minutes,
            admin_basis=s.admin_basis,
            reentry_wait_minutes=s.reentry_wait_minutes,
            dm_messages=cast("dict[DmCategory, str]", s.dm_messages),
            revision=s.revision,
            updated_at=s.updated_at,
            bootcamp_id=view.bootcamp_id,
            bootcamp_slack_channel_id=view.bootcamp_channel_id,
            alert_staff=AttendanceAlertStaffResponse(
                assistants=members(view.alert_staff.assistants),
                managers=members(view.alert_staff.managers),
            ),
        )


class AttendanceSlackChannelRequest(BaseModel):
    slack_channel_id: str | None = Field(
        pattern=CHANNEL_PATTERN, description="과정 Slack 알림 채널 ID (null이면 비움)"
    )


class AttendanceSlackChannelResponse(BaseModel):
    bootcamp_id: uuid.UUID
    slack_channel_id: str | None


class AttendanceFieldChangeResponse(BaseModel):
    field: str = Field(description="바뀐 칸 (DM 문구는 `dm_messages.LATE_ENTRY` 형식)")
    label: str = Field(description="칸 이름 (예: 입실 시간)")
    before: str | None = Field(description="보기 좋게 바꾼 이전 값 (시각 HH:MM, 켜짐/꺼짐 등)")
    after: str | None


class AttendanceChangeResponse(BaseModel):
    id: uuid.UUID
    kind: HistoryKind = Field(
        description="update 설정 저장 · start 감시 시작 · stop 중지 · status 운영 상태 · "
        "alert_channel 과정 알림 채널"
    )
    actor_user_id: uuid.UUID | None
    actor_name: str | None
    created_at: datetime
    changes: list[AttendanceFieldChangeResponse]
    before: dict[str, Any] | None = Field(description="변경 전 스냅샷 (처음 저장이면 null)")
    after: dict[str, Any] | None

    @classmethod
    def of(cls, entry: HistoryEntry, names: dict[uuid.UUID, str]) -> "AttendanceChangeResponse":
        return cls(
            id=entry.id,
            kind=entry.kind,
            actor_user_id=entry.actor_user_id,
            actor_name=names.get(entry.actor_user_id) if entry.actor_user_id else None,
            created_at=entry.created_at,
            changes=[
                AttendanceFieldChangeResponse(
                    field=c.field, label=c.label, before=c.before, after=c.after
                )
                for c in entry.changes
            ],
            before=entry.before,
            after=entry.after,
        )


class AttendanceChangePageResponse(BaseModel):
    items: list[AttendanceChangeResponse]
    next_before: uuid.UUID | None = Field(description="다음 페이지 커서 (없으면 마지막)")


class AttendanceSetupCheckItemResponse(BaseModel):
    key: CheckKey
    label: str
    state: CheckState = Field(description="ok · error · skipped(확인하지 않음)")
    detail: str


class AttendanceSetupCheckResponse(BaseModel):
    ok: bool = Field(description="error 항목이 없으면 true")
    checks: list[AttendanceSetupCheckItemResponse]


class AttendanceInviteeResponse(BaseModel):
    name: str
    slack_member_id: str | None
    error: str | None = Field(
        description="null이면 초대함. `no_slack_id`(Slack 멤버 ID 없음) 또는 Slack 오류 코드"
    )


class AttendanceCreatedChannelResponse(BaseModel):
    channel_id: str
    channel_name: str = Field(description="Slack이 정한 채널 이름 (소문자)")
    invitees: list[AttendanceInviteeResponse] = Field(
        description="만든 사람 + 과정 운영진 전체와 초대 결과"
    )
    revision: int | None = Field(
        default=None, description="ZEP 로그 채널이면 저장 후 기수 설정 revision"
    )

    @classmethod
    def of(cls, created: CreatedChannel) -> "AttendanceCreatedChannelResponse":
        return cls(
            channel_id=created.channel_id,
            channel_name=created.channel_name,
            invitees=[
                AttendanceInviteeResponse(
                    name=i.name, slack_member_id=i.slack_member_id, error=i.error
                )
                for i in created.invitees
            ],
            revision=created.revision,
        )


# ---------------------------------------------------------------- 기수 설정
@router.get("/cohorts/{cohort_id}/attendance/settings", response_model=AttendanceSettingsResponse)
async def get_settings(
    cohort_id: uuid.UUID, _: CohortReader, service: ServiceDep
) -> AttendanceSettingsResponse:
    """저장 전이면 기본값(준비 중, `configured=false`, `revision=0`)을 준다."""
    return AttendanceSettingsResponse.of(await service.get(cohort_id))


@router.put("/cohorts/{cohort_id}/attendance/settings", response_model=AttendanceSettingsResponse)
async def save_settings(
    cohort_id: uuid.UUID,
    body: AttendanceSettingsUpdateRequest,
    admin: CohortManager,
    service: ServiceDep,
) -> AttendanceSettingsResponse:
    """설정 한 문서를 저장한다(처음이면 만든다). revision이 다르면 409
    `attendance_settings_conflict`. 발송은 감시 중일 때만 켤 수 있다(422
    `attendance_not_monitoring`)."""
    view = await service.save(
        cohort_id, body.to_values(), revision=body.revision, actor_id=admin.id
    )
    return AttendanceSettingsResponse.of(view)


@router.post("/cohorts/{cohort_id}/attendance/start", response_model=AttendanceSettingsResponse)
async def start_monitoring(
    cohort_id: uuid.UUID,
    body: AttendanceRevisionRequest,
    admin: MonitorManager,
    service: ServiceDep,
) -> AttendanceSettingsResponse:
    """감시 시작(운영 상태 '감시 중'). 조건이 안 되면 422: 종료·보관 `attendance_closed`,
    ZEP 로그 채널 `attendance_zep_channel_missing`, 과정 알림 채널
    `attendance_alert_channel_missing`, Slack 봇 `attendance_slack_not_connected`."""
    return AttendanceSettingsResponse.of(
        await service.start(cohort_id, revision=body.revision, actor_id=admin.id)
    )


@router.post("/cohorts/{cohort_id}/attendance/stop", response_model=AttendanceSettingsResponse)
async def stop_monitoring(
    cohort_id: uuid.UUID,
    body: AttendanceRevisionRequest,
    admin: MonitorManager,
    service: ServiceDep,
) -> AttendanceSettingsResponse:
    """감시·발송을 모두 끄고 운영 상태를 '중지'로 바꾼다(종료·보관이면 상태는 그대로)."""
    return AttendanceSettingsResponse.of(
        await service.stop(cohort_id, revision=body.revision, actor_id=admin.id)
    )


@router.post("/cohorts/{cohort_id}/attendance/status", response_model=AttendanceSettingsResponse)
async def change_status(
    cohort_id: uuid.UUID, body: AttendanceStatusRequest, admin: CohortManager, service: ServiceDep
) -> AttendanceSettingsResponse:
    """운영 상태를 준비 중·종료·보관으로 바꾼다. 감시·발송은 모두 꺼진다(T15)."""
    return AttendanceSettingsResponse.of(
        await service.change_status(
            cohort_id, AttendanceStatus(body.status), revision=body.revision, actor_id=admin.id
        )
    )


@router.get("/cohorts/{cohort_id}/attendance/changes", response_model=AttendanceChangePageResponse)
async def list_changes(
    cohort_id: uuid.UUID,
    _: CohortReader,
    service: Annotated[AttendanceHistoryService, Depends(get_history_service)],
    users: Annotated[UserQueries, Depends(get_user_queries)],
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    before: Annotated[uuid.UUID | None, Query(description="이전 응답의 next_before")] = None,
) -> AttendanceChangePageResponse:
    """설정 변경 이력 (최신순). 그 기수 설정의 저장·시작·중지·운영 상태와 과정 알림 채널 변경을
    함께 보여 준다. 복원은 하지 않는다(T29)."""
    page = await service.page(cohort_id, limit=limit, before=before)
    actor_ids = list({e.actor_user_id for e in page.items if e.actor_user_id})
    found = await users.get_many(actor_ids) if actor_ids else {}
    names = {uid: u.name or "" for uid, u in found.items()}
    return AttendanceChangePageResponse(
        items=[AttendanceChangeResponse.of(e, names) for e in page.items],
        next_before=page.next_before,
    )


@router.post(
    "/cohorts/{cohort_id}/attendance/setup-check", response_model=AttendanceSetupCheckResponse
)
async def setup_check(
    cohort_id: uuid.UUID,
    _: CohortReader,
    checker: Annotated[AttendanceSetupChecker, Depends(get_setup_checker)],
) -> AttendanceSetupCheckResponse:
    """저장된 설정 기준으로 Slack 봇·ZEP 로그 채널·과정 알림 채널·알림 담당 Slack ID·
    수강생 Discord 서버를 확인한다. 아무것도 바꾸지 않는다."""
    checks = await checker.check(cohort_id)
    return AttendanceSetupCheckResponse(
        ok=all(c.state != "error" for c in checks),
        checks=[
            AttendanceSetupCheckItemResponse(
                key=c.key, label=c.label, state=c.state, detail=c.detail
            )
            for c in checks
        ],
    )


@router.post(
    "/cohorts/{cohort_id}/attendance/zep-log-channel",
    response_model=AttendanceCreatedChannelResponse,
    status_code=201,
)
async def create_zep_log_channel(
    cohort_id: uuid.UUID,
    body: AttendanceRevisionRequest,
    admin: CohortManager,
    service: ChannelServiceDep,
) -> AttendanceCreatedChannelResponse:
    """비공개 채널 `{과정코드}-{기수}기-zep-monitoring`을 만들어 이 기수의 ZEP 로그 채널로
    저장하고(revision +1), 만든 사람과 과정 운영진을 초대한다(T27).

    채널이 이미 지정돼 있으면 409 `attendance_channel_already_set`, 같은 이름의 Slack 채널이
    있으면 409 `slack_channel_name_taken`, 워크스페이스·봇 권한 문제는 422
    `slack_restricted_action`·`slack_missing_scope`, Slack 연결이 없으면 503
    `slack_not_configured`. 과정 알림 채널 만들기도 같다."""
    return AttendanceCreatedChannelResponse.of(
        await service.create_zep_log_channel(cohort_id, revision=body.revision, actor_id=admin.id)
    )


# ---------------------------------------------------------------- 과정 알림 채널
@router.get(
    "/bootcamps/{bootcamp_id}/attendance/slack-channel",
    response_model=AttendanceSlackChannelResponse,
)
async def get_bootcamp_channel(
    bootcamp_id: uuid.UUID, user: AnyReader, checker: PermissionCheckerDep, service: ServiceDep
) -> AttendanceSlackChannelResponse:
    """그 과정 담당이거나 과정에 속한 기수 하나라도 담당이면 본다."""
    scope = await checker.scope_of(user.id, SETTINGS_READ)
    channel = await service.bootcamp_channel(
        bootcamp_id,
        ReadScope(
            is_global=scope.is_global,
            bootcamp_ids=scope.bootcamp_ids,
            cohort_ids=scope.cohort_ids,
        ),
    )
    return AttendanceSlackChannelResponse(bootcamp_id=bootcamp_id, slack_channel_id=channel)


@router.put(
    "/bootcamps/{bootcamp_id}/attendance/slack-channel",
    response_model=AttendanceSlackChannelResponse,
)
async def set_bootcamp_channel(
    bootcamp_id: uuid.UUID,
    body: AttendanceSlackChannelRequest,
    admin: BootcampManager,
    service: ServiceDep,
) -> AttendanceSlackChannelResponse:
    """과정 Slack 알림 채널을 바꾼다 (데이터 범위 전체 또는 그 과정 담당)."""
    channel = await service.set_bootcamp_channel(
        bootcamp_id, body.slack_channel_id, actor_id=admin.id
    )
    return AttendanceSlackChannelResponse(bootcamp_id=bootcamp_id, slack_channel_id=channel)


@router.post(
    "/bootcamps/{bootcamp_id}/attendance/slack-channel",
    response_model=AttendanceCreatedChannelResponse,
    status_code=201,
)
async def create_bootcamp_channel(
    bootcamp_id: uuid.UUID, admin: BootcampManager, service: ChannelServiceDep
) -> AttendanceCreatedChannelResponse:
    """비공개 채널 `{과정코드}-출결알림`을 만들어 과정 알림 채널로 저장하고, 만든 사람과 과정
    운영진을 초대한다(T27)."""
    return AttendanceCreatedChannelResponse.of(
        await service.create_alert_channel(bootcamp_id, actor_id=admin.id)
    )
