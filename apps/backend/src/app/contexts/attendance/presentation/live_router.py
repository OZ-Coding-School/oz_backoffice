"""출결 실시간 현황 API (decisions T69·F170, 계획 AT-14c).

GET /admin/cohorts/{cohort_id}/attendance/live   오늘 일정·연동 경고·요약·수강생 현재 상태
                                                 (monitor.read, 외부 호출 없음)
"""

import uuid
from datetime import date, datetime
from typing import Annotated, cast

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from app.contexts.access.presentation.dependencies import require_permission
from app.contexts.attendance.application.live_status import (
    AttendanceLiveService,
    LiveDirectory,
    LiveStudent,
    LiveView,
    NoClassReason,
    WarningCode,
)
from app.contexts.attendance.domain.live_status import LivePhase, LiveStatus
from app.contexts.attendance.domain.schedule import DaySchedule
from app.contexts.attendance.infrastructure.live_status import TortoiseLiveStatusStore
from app.contexts.attendance.infrastructure.repositories import (
    TortoiseAttendanceSettingsRepository,
)
from app.contexts.identity.domain.entities import User
from app.core.clock import Clock
from app.core.config import Settings
from app.core.dependencies import get_app_settings, get_clock
from app.shared.time import KST

router = APIRouter(prefix="/admin", tags=["admin-attendance"])

MonitorReader = Annotated[
    User, Depends(require_permission("attendance.monitor.read", cohort_param="cohort_id"))
]


def get_live_service(
    request: Request,
    clock: Annotated[Clock, Depends(get_clock)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> AttendanceLiveService:
    slack_configured = settings.slack_driver == "console" or bool(
        settings.slack_bot_token.get_secret_value()
    )
    return AttendanceLiveService(
        directory=cast("LiveDirectory", request.app.state.attendance_cohorts),
        settings=TortoiseAttendanceSettingsRepository(),
        store=TortoiseLiveStatusStore(),
        clock=clock,
        slack_configured=slack_configured,
    )


ServiceDep = Annotated[AttendanceLiveService, Depends(get_live_service)]


def _label(day: date, at: datetime) -> str:
    local = at.astimezone(KST)
    if local.date() > day:
        return "24:00"
    return f"{local.hour:02d}:{local.minute:02d}"


def _minute(minute: int | None) -> str | None:
    return None if minute is None else f"{minute // 60:02d}:{minute % 60:02d}"


class LiveScheduleResponse(BaseModel):
    """오늘 기준 시각 ("HH:MM", 24:00까지)."""

    watch_start: str = Field(description="감시 시작 (일정 시작 1시간 전)")
    start: str = Field(description="수업 시작")
    zep_late_from: str = Field(description="ZEP 입실 마감: 이 시각부터 ZEP 입실 지연·미입실")
    late_entry_from: str = Field(description="HRD 지각: 이 시각부터 지각")
    lunch_start: str
    lunch_end: str
    end: str = Field(description="수업 종료")
    normal_checkout_from: str = Field(
        description="정상 퇴실 시작: 이 시각부터 퇴실 QR이 정상 (종료 10분 전)"
    )
    checkout_deadline: str = Field(description="퇴실 마감")

    @classmethod
    def of(cls, s: DaySchedule) -> "LiveScheduleResponse":
        d = s.day
        return cls(
            watch_start=_label(d, s.watch_start),
            start=_label(d, s.start),
            zep_late_from=_label(d, s.zep_late_from),
            late_entry_from=_label(d, s.late_entry_from),
            lunch_start=_label(d, s.lunch_start),
            lunch_end=_label(d, s.lunch_end),
            end=_label(d, s.end),
            normal_checkout_from=_label(d, s.normal_checkout_from),
            checkout_deadline=_label(d, s.checkout_deadline),
        )


class LiveTodayResponse(BaseModel):
    date: date
    now: datetime = Field(description="서버가 계산한 시각")
    monitoring_day: bool = Field(description="오늘이 감시일인지")
    no_class_reason: NoClassReason | None = Field(
        description="감시일이 아닌 까닭: not_class_day 수업 요일 아님 · public_holiday 공휴일 · "
        "closed_day 휴강일"
    )
    phase: LivePhase = Field(
        description="지금 구간: NO_CLASS · OFF_HOURS 감시 시작 전 · BEFORE_CLASS 수업 전 · "
        "CLASS 수업 · LUNCH 점심 · CHECKOUT 종료 ~ 퇴실 마감 · AFTER 퇴실 마감 뒤"
    )
    schedule: LiveScheduleResponse
    last_zep_event_at: datetime | None = Field(description="이 기수의 마지막 ZEP 로그 반영 시각")
    hrd_fetched_at: datetime | None = Field(description="오늘 HRD-Net 마지막 조회 시각")


class LiveWarningResponse(BaseModel):
    code: WarningCode
    message: str


class LiveSummaryResponse(BaseModel):
    total: int = Field(description="수강 중 수강생 (일시 감시 제외 포함)")
    monitored: int = Field(description="감시 대상 (일시 감시 제외 빼고)")
    ready: int = Field(description="오늘 수강 준비 완료")
    on_break_camera: int = Field(description="휴식 중 (카메라 OFF)")
    on_break_zep: int = Field(description="ZEP 중도 퇴실")
    absent: int = Field(description="미입실 (ZEP 입실 마감 지남)")
    hrd_entered: int = Field(description="HRD-Net 입실")
    hrd_exited: int = Field(description="HRD-Net 퇴실")
    pending_today: int = Field(description="확인 필요 (오늘)")
    pending_past: int = Field(description="확인 필요 (지난 날)")


class LiveNotesResponse(BaseModel):
    month_break_warnings: int = Field(description="이번 달 휴식 경고 수 (취소 제외)")
    pending_checks: int = Field(description="확인 필요 히스토리 수 (날짜 무관)")
    nickname_missing: bool = Field(description="ZEP 닉네임이 없음")
    duplicate_name: bool = Field(description="동명이인이라 닉네임 확인 필요")
    discord_missing: bool = Field(description="수강생 DM을 쓰는데 Discord 사용자 ID가 없음")
    hrd_unlinked: bool = Field(description="HRD-Net 훈련생 ID가 없음")


class LiveStudentResponse(BaseModel):
    student_id: uuid.UUID
    name: str
    zep_nickname: str | None
    status: LiveStatus = Field(
        description="현재 상태: NO_CLASS · PAUSED 일시 감시 제외 · OFF_HOURS · BEFORE_ENTRY 입실 "
        "전 · READY 수강 준비 완료 · ATTENDING 수강 중 · ON_BREAK 휴식 중 · ZEP_AWAY ZEP 중도 퇴실 "
        "· ABSENT 미입실 · HRD_NOT_ENTERED HRD-Net 미입실(ZEP 입실 완료, 수업 중) · LUNCH 점심 · "
        "CHECKED_OUT 퇴실 · NOT_CHECKED_OUT 퇴실 전 · "
        "HRD_ABSENT 결석(종료까지 HRD-Net 입실 없음) · NO_PARTICIPATION 종일 미참여. "
        "HRD_* 는 HRD 훈련생 ID가 있고 오늘 HRD를 받은 수강생만(T72)"
    )
    status_since: datetime | None
    zep_online: bool | None = Field(description="ZEP 접속 (현재 상태가 없으면 null)")
    zep_changed_at: datetime | None
    camera_on: bool | None = Field(description="카메라 ON (현재 상태가 없으면 null)")
    camera_changed_at: datetime | None
    hrd_entry_time: str | None = Field(description="HRD-Net 입실 HH:MM")
    hrd_exit_time: str | None = Field(description="HRD-Net 퇴실 HH:MM")
    zep_entered_at: datetime | None = Field(description="오늘 처음 ZEP 입실")
    ready_at: datetime | None = Field(description="오늘 처음 ZEP 입실 + 카메라 ON")
    break_minutes: int = Field(description="오늘 휴식 분")
    break_limit_minutes: int = Field(description="오늘 하루 휴식 제한 분")
    break_since: datetime | None = Field(description="진행 중 카메라 OFF 시작")
    notes: LiveNotesResponse
    paused_from: date | None
    paused_until: date | None
    pause_reason: str | None

    @classmethod
    def of(cls, s: LiveStudent) -> "LiveStudentResponse":
        link = s.student.link
        p = s.presence
        return cls(
            student_id=s.student.student_id,
            name=s.student.name,
            zep_nickname=link.zep_nickname,
            status=s.status,
            status_since=s.status_since,
            zep_online=p.online if p else None,
            zep_changed_at=p.online_at if p else None,
            camera_on=p.camera_on if p else None,
            camera_changed_at=p.camera_at if p else None,
            hrd_entry_time=_minute(s.hrd_entry_minute),
            hrd_exit_time=_minute(s.hrd_exit_minute),
            zep_entered_at=s.zep_entered_at,
            ready_at=s.ready_at,
            break_minutes=s.break_minutes,
            break_limit_minutes=s.break_limit_minutes,
            break_since=s.break_since,
            notes=LiveNotesResponse(
                month_break_warnings=s.month_warnings,
                pending_checks=s.pending_today + s.pending_past,
                nickname_missing=not link.zep_nickname,
                duplicate_name=s.duplicate_name,
                discord_missing=s.discord_required and not link.discord_user_id,
                hrd_unlinked=not s.student.hrd_trainee_id,
            ),
            paused_from=link.paused_from if s.paused else None,
            paused_until=link.paused_until if s.paused else None,
            pause_reason=link.pause_reason if s.paused else None,
        )


class AttendanceLiveResponse(BaseModel):
    today: LiveTodayResponse
    warnings: list[LiveWarningResponse] = Field(description="빠진 연동 설정 (저장된 값 기준)")
    summary: LiveSummaryResponse
    students: list[LiveStudentResponse] = Field(description="수강 중 수강생, 이름순")

    @classmethod
    def of(cls, view: LiveView) -> "AttendanceLiveResponse":
        t = view.today
        m = view.summary
        return cls(
            today=LiveTodayResponse(
                date=t.day,
                now=t.now,
                monitoring_day=t.monitoring_day,
                no_class_reason=t.no_class_reason,
                phase=t.phase,
                schedule=LiveScheduleResponse.of(t.schedule),
                last_zep_event_at=t.last_zep_event_at,
                hrd_fetched_at=t.hrd_fetched_at,
            ),
            warnings=[LiveWarningResponse(code=w.code, message=w.message) for w in view.warnings],
            summary=LiveSummaryResponse(
                total=m.total,
                monitored=m.monitored,
                ready=m.ready,
                on_break_camera=m.on_break_camera,
                on_break_zep=m.on_break_zep,
                absent=m.absent,
                hrd_entered=m.hrd_entered,
                hrd_exited=m.hrd_exited,
                pending_today=m.pending_today,
                pending_past=m.pending_past,
            ),
            students=[LiveStudentResponse.of(s) for s in view.students],
        )


@router.get(
    "/cohorts/{cohort_id}/attendance/live",
    response_model=AttendanceLiveResponse,
    summary="출결 실시간 현황",
    description="오늘 일정·지금 구간, 빠진 연동 설정, 요약, 수강 중 수강생의 현재 상태. "
    "저장된 값만 읽는다.",
)
async def get_live(
    cohort_id: uuid.UUID, _: MonitorReader, service: ServiceDep
) -> AttendanceLiveResponse:
    return AttendanceLiveResponse.of(await service.live(cohort_id))
