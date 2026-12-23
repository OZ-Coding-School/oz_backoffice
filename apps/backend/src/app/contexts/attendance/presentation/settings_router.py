"""출결 감시 설정·과정 알림 채널·변경 이력·점검 API (계획 AT-3a·AT-3b, T53).

GET  /admin/cohorts/{cohort_id}/attendance/settings     감시 설정 + 알림 담당 (settings.read)
PUT  /admin/cohorts/{cohort_id}/attendance/settings     설정 저장, revision (settings.manage)
POST /admin/cohorts/{cohort_id}/attendance/settings/preview  고친 값의 하루 기준 시각 (read)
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
from typing import Annotated, Any, cast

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
from app.contexts.attendance.domain.enums import DmKind, SlackAlertKind
from app.contexts.attendance.domain.schedule import DayGuide
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.attendance.infrastructure.repositories import (
    TortoiseAttendanceSettingsRepository,
)
from app.contexts.attendance.presentation.connection_router import get_connection_service
from app.contexts.audit.application.recorder import AuditRecorder
from app.contexts.identity.application.auth_service import UserQueries
from app.contexts.identity.domain.entities import User
from app.core.uow import UnitOfWork
from app.shared.errors import BusinessRuleViolation

router = APIRouter(prefix="/admin", tags=["admin-attendance"])

SETTINGS_READ = "attendance.settings.read"
SETTINGS_MANAGE = "attendance.settings.manage"
CohortReader = Annotated[User, Depends(require_permission(SETTINGS_READ, cohort_param="cohort_id"))]
CohortManager = Annotated[
    User, Depends(require_permission(SETTINGS_MANAGE, cohort_param="cohort_id"))
]
AnyReader = Annotated[User, Depends(require_permission(SETTINGS_READ, any_scope=True))]
BootcampManager = Annotated[
    User, Depends(require_permission(SETTINGS_MANAGE, bootcamp_param="bootcamp_id"))
]


def get_settings_service(
    request: Request,
) -> AttendanceSettingsService:
    return AttendanceSettingsService(
        settings=TortoiseAttendanceSettingsRepository(),
        directory=cast("AttendanceDirectory", request.app.state.attendance_cohorts),
        audit=cast("AuditRecorder", request.app.state.audit_recorder),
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


def _minute(text: str) -> int:
    hour, minute = int(text[:2]), int(text[3:])
    if minute >= 60 or hour * 60 + minute > 24 * 60:
        raise BusinessRuleViolation("시각은 00:00~24:00입니다.", code="invalid_attendance_settings")
    return hour * 60 + minute


def _label(minute: int) -> str:
    """24:00은 그대로, 그보다 늦으면 다음 날 시각 (종료 24:00의 종료 요약 → 00:01)."""
    if minute > 24 * 60:
        minute -= 24 * 60
    return f"{minute // 60:02d}:{minute % 60:02d}"


# ---------------------------------------------------------------- 스키마
class AttendanceSettingsFields(BaseModel):
    """설정 한 문서 (PUT). 값 제한은 도메인·DB가 다시 검사한다."""

    slack_alerts_enabled: bool = Field(
        description="과정 Slack 알림 채널로 운영진 알림 (수업 중 확인 필요 즉시, T58)"
    )
    student_dm_enabled: bool = Field(
        description="수강생 Discord DM (고정 문구, 즉시 판정·휴식 복귀 등, T58·T62)"
    )
    slack_alert_kinds_off: list[SlackAlertKind] | None = Field(
        default=None,
        max_length=len(SlackAlertKind),
        description="종류별로 끈 Slack 운영진 알림 (T87 ①). 보내지 않으면 지금 값 그대로",
    )
    dm_kinds_off: list[DmKind] | None = Field(
        default=None,
        max_length=len(DmKind),
        description="종류별로 끈 수강생 DM (T87 ①). 보내지 않으면 지금 값 그대로",
    )
    zep_log_channel_id: str | None = Field(
        pattern=CHANNEL_PATTERN, description="ZEP 로그 Slack 채널 ID (여러 기수가 같은 채널 가능)"
    )
    class_days: list[int] = Field(min_length=1, max_length=7, description="수업 요일 ISO 1~7")
    entry_time: str = Field(pattern=TIME_PATTERN, description="정규 일정 시작")
    exit_time: str = Field(pattern=TIME_PATTERN, description="정규 일정 종료")
    lunch_start_time: str = Field(pattern=TIME_PATTERN)
    lunch_end_time: str = Field(pattern=TIME_PATTERN)
    closed_days: list[date] = Field(max_length=366, description="출결 휴강일 (T7)")
    break_limit_minutes: int = Field(ge=10, le=30, description="1회 휴식 제한(분, 10~30)")

    def to_values(self) -> dict[str, object]:
        kinds: dict[str, object] = {}
        if self.slack_alert_kinds_off is not None:
            kinds["slack_alert_kinds_off"] = tuple(self.slack_alert_kinds_off)
        if self.dm_kinds_off is not None:
            kinds["dm_kinds_off"] = tuple(self.dm_kinds_off)
        return kinds | {
            "slack_alerts_enabled": self.slack_alerts_enabled,
            "student_dm_enabled": self.student_dm_enabled,
            "zep_log_channel_id": self.zep_log_channel_id,
            "class_days": tuple(self.class_days),
            "entry_minute": _minute(self.entry_time),
            "exit_minute": _minute(self.exit_time),
            "lunch_start_minute": _minute(self.lunch_start_time),
            "lunch_end_minute": _minute(self.lunch_end_time),
            "closed_days": tuple(self.closed_days),
            "break_limit_minutes": self.break_limit_minutes,
        }


class AttendanceSettingsUpdateRequest(AttendanceSettingsFields):
    revision: int = Field(ge=0, description="조회한 설정의 revision (다르면 409)")


class AttendanceRevisionRequest(BaseModel):
    revision: int = Field(ge=0, description="조회한 설정의 revision (다르면 409)")


class AttendanceAlertStaffMemberResponse(BaseModel):
    employee_id: uuid.UUID
    name: str
    slack_member_id: str | None = Field(description="없으면 Slack에서 태그할 수 없다")


class AttendanceAlertStaffResponse(BaseModel):
    assistants: list[AttendanceAlertStaffMemberResponse] = Field(description="조교 = 기수 담당자")
    managers: list[AttendanceAlertStaffMemberResponse] = Field(
        description="매니저 = 과정 담당자 중 직위 '운영 매니저'"
    )


class AttendanceDayGuideResponse(BaseModel):
    """설정으로 계산한 하루 기준 시각 ("HH:MM", 24:00까지). 규칙은 decisions T45·T80·T81·T89."""

    entry_deadline_time: str = Field(
        description="정상 입실 마감 (시작 + 10분). 휴식 계산은 이때부터 (T80 ②④)"
    )
    qr_check_time: str = Field(description="HRD 입실 QR 점검 (정상 입실 마감 5분 전, T81 ①)")
    zep_check_time: str = Field(description="ZEP 입실 점검 (정상 입실 마감 1분 뒤, T81 ①)")
    late_entry_from_time: str = Field(description="이 시각부터 지각 (시작 + 11분)")
    late_cutoff_time: str = Field(description="지각 처리 마감 (이후 입실은 결석)")
    normal_checkout_from_time: str = Field(description="이 시각부터 정상 퇴실 (종료 10분 전)")
    break_until_time: str = Field(description="휴식 계산 끝 (정규 일정 종료, 점심은 빠짐)")
    end_summary_time: str = Field(description="종료 요약 Slack (정규 일정 종료 1분 뒤, T89)")
    no_checkout_share_time: str = Field(
        description="미퇴실 공유 Slack·미퇴실 DM (미퇴실 날 다음 감시일, T89 ⑥)"
    )
    training_minutes: int = Field(description="소정훈련시간(분, 점심 제외)")
    daily_break_limit_minutes: int = Field(description="1일 휴식 제한(분, 정상 입실 기준)")

    @classmethod
    def of(cls, guide: DayGuide) -> "AttendanceDayGuideResponse":
        return cls(
            entry_deadline_time=_label(guide.entry_deadline_minute),
            qr_check_time=_label(guide.qr_check_minute),
            zep_check_time=_label(guide.zep_check_minute),
            late_entry_from_time=_label(guide.late_entry_from_minute),
            late_cutoff_time=_label(guide.late_cutoff_minute),
            normal_checkout_from_time=_label(guide.normal_checkout_from_minute),
            break_until_time=_label(guide.break_until_minute),
            end_summary_time=_label(guide.end_summary_minute),
            no_checkout_share_time=_label(guide.no_checkout_share_minute),
            training_minutes=guide.training_minutes,
            daily_break_limit_minutes=guide.daily_break_limit_minutes,
        )


class AttendanceChannelSuggestionsResponse(BaseModel):
    zep_log: str | None = Field(
        description="이 기수 ZEP 로그 채널 추천 이름 (과정 코드 없으면 null)"
    )
    bootcamp_alert: str | None = Field(description="과정 알림 채널 추천 이름")


class AttendanceSettingsResponse(AttendanceSettingsFields):
    slack_alert_kinds_off: list[SlackAlertKind] = Field(
        description="종류별로 끈 Slack 운영진 알림 (T87 ①)"
    )  # 응답에는 항상 있다 (요청에서만 생략 가능)
    dm_kinds_off: list[DmKind] = Field(description="종류별로 끈 수강생 DM (T87 ①)")
    cohort_id: uuid.UUID
    configured: bool = Field(description="저장된 설정이 있는지 (없으면 기본값)")
    revision: int
    updated_at: datetime | None
    bootcamp_id: uuid.UUID
    bootcamp_slack_channel_id: str | None = Field(description="과정 Slack 알림 채널 (과정별)")
    alert_staff: AttendanceAlertStaffResponse = Field(
        description="알림 담당 (담당 배정에서 계산, T4)"
    )
    day_guide: AttendanceDayGuideResponse = Field(description="저장된 설정의 하루 기준 시각")
    channel_suggestions: AttendanceChannelSuggestionsResponse = Field(
        description="채널 이름 규칙(T27)대로의 추천 이름 — 채널 고르기에서 맨 위에 보여 준다"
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
            slack_alerts_enabled=s.slack_alerts_enabled,
            student_dm_enabled=s.student_dm_enabled,
            slack_alert_kinds_off=list(s.slack_alert_kinds_off),
            dm_kinds_off=list(s.dm_kinds_off),
            zep_log_channel_id=s.zep_log_channel_id,
            class_days=list(s.class_days),
            entry_time=_label(s.entry_minute),
            exit_time=_label(s.exit_minute),
            lunch_start_time=_label(s.lunch_start_minute),
            lunch_end_time=_label(s.lunch_end_minute),
            closed_days=list(s.closed_days),
            break_limit_minutes=s.break_limit_minutes,
            revision=s.revision,
            updated_at=s.updated_at,
            bootcamp_id=view.bootcamp_id,
            bootcamp_slack_channel_id=view.bootcamp_channel_id,
            alert_staff=AttendanceAlertStaffResponse(
                assistants=members(view.alert_staff.assistants),
                managers=members(view.alert_staff.managers),
            ),
            day_guide=AttendanceDayGuideResponse.of(view.guide),
            channel_suggestions=AttendanceChannelSuggestionsResponse(
                zep_log=view.zep_log_channel_suggestion,
                bootcamp_alert=view.bootcamp_channel_suggestion,
            ),
        )


class AttendanceCopySourceResponse(BaseModel):
    cohort_id: uuid.UUID
    cohort_number: int
    start_date: date
    end_date: date
    saved_at: datetime | None = Field(description="설정을 마지막으로 저장한 때")


class AttendanceCopySourcesResponse(BaseModel):
    items: list[AttendanceCopySourceResponse] = Field(
        description="같은 과정에서 설정을 저장한 다른 기수 (종료 포함, 최근 기수부터, T90 ②)"
    )


class AttendanceSettingsCopyResponse(BaseModel):
    """고른 기수의 설정 중 화면 입력칸에 채울 값 (ZEP 로그 채널·휴강일 제외, 저장하지 않음)."""

    source_cohort_id: uuid.UUID
    slack_alerts_enabled: bool
    student_dm_enabled: bool
    slack_alert_kinds_off: list[SlackAlertKind]
    dm_kinds_off: list[DmKind]
    class_days: list[int]
    entry_time: str
    exit_time: str
    lunch_start_time: str
    lunch_end_time: str
    break_limit_minutes: int

    @classmethod
    def of(cls, s: AttendanceSettings) -> "AttendanceSettingsCopyResponse":
        return cls(
            source_cohort_id=s.cohort_id,
            slack_alerts_enabled=s.slack_alerts_enabled,
            student_dm_enabled=s.student_dm_enabled,
            slack_alert_kinds_off=list(s.slack_alert_kinds_off),
            dm_kinds_off=list(s.dm_kinds_off),
            class_days=list(s.class_days),
            entry_time=_label(s.entry_minute),
            exit_time=_label(s.exit_minute),
            lunch_start_time=_label(s.lunch_start_minute),
            lunch_end_time=_label(s.lunch_end_minute),
            break_limit_minutes=s.break_limit_minutes,
        )


class AttendanceSlackChannelRequest(BaseModel):
    slack_channel_id: str | None = Field(
        pattern=CHANNEL_PATTERN, description="과정 Slack 알림 채널 ID (null이면 비움)"
    )


class AttendanceSlackChannelResponse(BaseModel):
    bootcamp_id: uuid.UUID
    slack_channel_id: str | None


class AttendanceFieldChangeResponse(BaseModel):
    field: str = Field(description="바뀐 칸")
    label: str = Field(description="칸 이름 (예: 입실 시간)")
    before: str | None = Field(description="보기 좋게 바꾼 이전 값 (시각 HH:MM, 켜짐/꺼짐 등)")
    after: str | None


class AttendanceChangeResponse(BaseModel):
    id: uuid.UUID
    kind: HistoryKind = Field(
        description="update 설정 저장 · alert_channel 과정 알림 채널 · "
        "start·stop·status는 감시 켜기를 없애기 전(T53) 기록"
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
    """저장 전이면 기본값(`configured=false`, `revision=0`)을 준다."""
    return AttendanceSettingsResponse.of(await service.get(cohort_id))


@router.put("/cohorts/{cohort_id}/attendance/settings", response_model=AttendanceSettingsResponse)
async def save_settings(
    cohort_id: uuid.UUID,
    body: AttendanceSettingsUpdateRequest,
    admin: CohortManager,
    service: ServiceDep,
) -> AttendanceSettingsResponse:
    """설정 한 문서를 저장한다(처음이면 만든다). revision이 다르면 409
    `attendance_settings_conflict`."""
    view = await service.save(
        cohort_id, body.to_values(), revision=body.revision, actor_id=admin.id
    )
    return AttendanceSettingsResponse.of(view)


@router.post(
    "/cohorts/{cohort_id}/attendance/settings/preview", response_model=AttendanceDayGuideResponse
)
async def preview_settings(
    cohort_id: uuid.UUID,
    body: AttendanceSettingsFields,
    _: CohortReader,
    service: ServiceDep,
) -> AttendanceDayGuideResponse:
    """저장하지 않고 고친 값으로 하루 기준 시각을 계산한다. 저장과 같은 검증(422
    `invalid_attendance_settings`)이며 아무것도 바꾸지 않는다."""
    return AttendanceDayGuideResponse.of(await service.preview(cohort_id, body.to_values()))


@router.get(
    "/cohorts/{cohort_id}/attendance/settings/copy-sources",
    response_model=AttendanceCopySourcesResponse,
)
async def list_copy_sources(
    cohort_id: uuid.UUID, _: CohortManager, service: ServiceDep
) -> AttendanceCopySourcesResponse:
    """[이전 기수에서 복사] 후보: 같은 과정에서 설정을 저장한 다른 기수 (T90 ②·③).
    지금 기수 설정 관리 권한만 본다."""
    sources = await service.copy_sources(cohort_id)
    return AttendanceCopySourcesResponse(
        items=[
            AttendanceCopySourceResponse(
                cohort_id=s.cohort.cohort_id,
                cohort_number=s.cohort.cohort_number,
                start_date=s.cohort.start_date,
                end_date=s.cohort.end_date,
                saved_at=s.saved_at,
            )
            for s in sources
        ]
    )


@router.get(
    "/cohorts/{cohort_id}/attendance/settings/copy",
    response_model=AttendanceSettingsCopyResponse,
)
async def get_copy_values(
    cohort_id: uuid.UUID,
    _: CohortManager,
    service: ServiceDep,
    source: Annotated[uuid.UUID, Query(alias="from", description="복사할 기수 id")],
) -> AttendanceSettingsCopyResponse:
    """고른 기수의 설정 값 (ZEP 로그 채널·휴강일 제외). 저장하지 않으며 화면은 [저장]으로
    저장한다. 같은 과정의 다른 기수이고 저장된 설정이 있어야 하며, 아니면 404
    `attendance_copy_source_not_found`."""
    return AttendanceSettingsCopyResponse.of(await service.copy_values(cohort_id, source))


@router.get("/cohorts/{cohort_id}/attendance/changes", response_model=AttendanceChangePageResponse)
async def list_changes(
    cohort_id: uuid.UUID,
    _: CohortReader,
    service: Annotated[AttendanceHistoryService, Depends(get_history_service)],
    users: Annotated[UserQueries, Depends(get_user_queries)],
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    before: Annotated[uuid.UUID | None, Query(description="이전 응답의 next_before")] = None,
) -> AttendanceChangePageResponse:
    """설정 변경 이력 (최신순). 그 기수 설정의 저장과 과정 알림 채널 변경을 함께 보여 준다.
    복원은 하지 않는다(T29)."""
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
