"""출결 실시간 현황 API (decisions T69·F170, 계획 AT-14c).

GET /admin/cohorts/{cohort_id}/attendance/live   오늘 일정·연동 경고·요약·수강생 현재 상태
                                                 (monitor.read, 외부 호출 없음)
"""

import datetime as dt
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
from app.contexts.attendance.domain.live_status import HrdStatus, LivePhase, ZepStatus
from app.contexts.attendance.domain.schedule import END_SUMMARY_DELAY, DaySchedule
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

    start: str = Field(description="수업 시작")
    entry_deadline: str = Field(description="정상 입실 마감 (시작 + 10분)")
    qr_check: str = Field(description="QR 점검 (정상 입실 마감 5분 전)")
    zep_check: str = Field(
        description="ZEP 입실 점검: 이 시각부터 ZEP 미입실 (정상 입실 마감 + 1분, T80)"
    )
    late_entry_from: str = Field(description="HRD 지각: 이 시각부터 지각")
    lunch_start: str
    lunch_end: str
    end: str = Field(description="수업 종료")
    normal_checkout_from: str = Field(
        description="정상 퇴실 시작: 이 시각부터 퇴실 QR이 정상 (종료 10분 전)"
    )
    end_summary: str = Field(description="종료 요약 (종료 1분 뒤)")

    @classmethod
    def of(cls, s: DaySchedule) -> "LiveScheduleResponse":
        d = s.day
        return cls(
            start=_label(d, s.start),
            entry_deadline=_label(d, s.entry_deadline),
            qr_check=_label(d, s.qr_check_at),
            zep_check=_label(d, s.zep_check_at),
            late_entry_from=_label(d, s.late_entry_from),
            lunch_start=_label(d, s.lunch_start),
            lunch_end=_label(d, s.lunch_end),
            end=_label(d, s.end),
            normal_checkout_from=_label(d, s.normal_checkout_from),
            end_summary=_label(d, s.end + END_SUMMARY_DELAY),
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
        description="지금 구간: NO_CLASS 감시일 아님 · BEFORE_CLASS 0시 ~ 시작 · "
        "CLASS 수업 · LUNCH 점심 · AFTER 종료 뒤"
    )
    schedule: LiveScheduleResponse
    last_zep_event_at: datetime | None = Field(description="이 기수의 마지막 ZEP 로그 반영 시각")
    hrd_fetched_at: datetime | None = Field(description="오늘 HRD-Net 마지막 조회 시각")
    previous_class_day: dt.date | None = Field(
        description="직전 감시일 (확인 필요의 미퇴실 기준, 31일 안에 없으면 null)"
    )


class LiveWarningResponse(BaseModel):
    code: WarningCode
    message: str


class LiveSummaryResponse(BaseModel):
    total: int = Field(description="수강 중 수강생 (일시 감시 제외 포함)")
    monitored: int = Field(description="감시 대상 (일시 감시 제외 빼고)")
    ready: int = Field(description="오늘 수강 준비 완료")
    on_break_camera: int = Field(description="ZEP 휴식중 (접속, 카메라 OFF)")
    on_break_zep: int = Field(description="ZEP 휴식중 (ZEP 퇴장)")
    absent: int = Field(description="ZEP 미입실 (정상 입실 마감 지남)")
    hrd_entered: int = Field(description="HRD-Net 입실")
    hrd_exited: int = Field(description="HRD-Net 퇴실")
    pending_today: int = Field(description="1회 휴식 초과 경고 결정 대기 (오늘)")
    pending_past: int = Field(description="1회 휴식 초과 경고 결정 대기 (이번 달 지난 날)")
    outing_target: int = Field(description="오늘 외출 처리 대상")
    absence_target: int = Field(description="오늘 결석 처리 대상")
    no_checkout: int = Field(description="직전 감시일 미퇴실")
    needs_check: int = Field(description="확인 필요 수강생 수")


class LiveNotesResponse(BaseModel):
    month_break_warnings: int = Field(description="이번 달 휴식 경고 수 (경고 처리한 1회 초과)")
    pending_checks: int = Field(description="경고 결정 대기 1회 휴식 초과 수 (이번 달)")
    outing_target: bool = Field(description="오늘 외출 처리 대상 (그달 경고 2회 이상)")
    absence_target: bool = Field(description="오늘 결석 처리 대상 (불참 ≥ 소정 절반)")
    no_checkout: bool = Field(description="직전 감시일 미퇴실 (HRD-Net 퇴실 없음)")
    nickname_missing: bool = Field(description="ZEP 닉네임이 없음")
    duplicate_name: bool = Field(description="동명이인이라 닉네임 확인 필요")
    discord_missing: bool = Field(description="수강생 DM을 쓰는데 Discord 사용자 ID가 없음")
    hrd_unlinked: bool = Field(description="HRD-Net 훈련생 ID가 없음")


class LiveStudentResponse(BaseModel):
    student_id: uuid.UUID
    name: str
    zep_nickname: str | None
    hrd_status: HrdStatus = Field(
        description="HRD-Net 출결 상태 (T92): NO_CLASS 수업 없음 · PAUSED 감시 제외 · "
        "UNKNOWN HRD 값 모름(미연결·오늘 아직 못 받음) · VACATION 휴가 · OUTING 외출 · "
        "NOT_ENTERED 미입실 · ENTERED 정상 입실 · LATE 지각 · EARLY_LEAVE 조퇴 · "
        "ABSENT 결석 · NOT_CHECKED_OUT 미퇴실 · ATTENDED 정상 출석"
    )
    zep_status: ZepStatus = Field(
        description="ZEP 수강 상태 (T92): NO_CLASS · PAUSED · NOT_ENTERED 미입실 · "
        "ENTERED 입실 완료(수업 전 접속만) · READY 수강 준비 완료 · ATTENDING 수강중 · "
        "ON_BREAK 휴식중(카메라 OFF·ZEP 퇴장) · LUNCH 점심 · ONLINE 접속중 · LEFT 퇴실"
    )
    zep_status_since: datetime | None = Field(description="ZEP 수강 상태가 시작된 시각")
    zep_online: bool | None = Field(description="ZEP 접속 (현재 상태가 없으면 null)")
    zep_changed_at: datetime | None
    camera_on: bool | None = Field(description="카메라 ON (현재 상태가 없으면 null)")
    camera_changed_at: datetime | None
    hrd_entry_time: str | None = Field(description="HRD-Net 입실 HH:MM")
    hrd_exit_time: str | None = Field(description="HRD-Net 퇴실 HH:MM")
    zep_entered_at: datetime | None = Field(description="오늘 처음 ZEP 입실")
    ready_at: datetime | None = Field(description="오늘 처음 ZEP 입실 + 카메라 ON")
    break_minutes: int = Field(description="오늘 휴식 분 (퇴장·카메라 OFF, 수업 시간 안)")
    break_limit_minutes: int = Field(description="오늘 1일 휴식 제한 분 (HRD QR 입실 기준)")
    break_since: datetime | None = Field(description="진행 중 휴식 시작")
    non_participation_minutes: int = Field(description="오늘 불참 분 (1일 휴식 제한을 넘은 휴식)")
    needs_check: bool = Field(
        description="확인 필요 (경고 결정 대기·외출 처리 대상·결석 처리 대상·직전 감시일 미퇴실)"
    )
    notes: LiveNotesResponse
    paused_from: date | None = Field(description="일시 감시 제외 시작일 (일시 감시 제외일 때만)")
    paused_until: date | None
    pause_reason: str | None
    vacation: bool = Field(
        description="오늘 승인된 휴가라 자동 감시 제외 (V18). 상태는 PAUSED로 나온다"
    )

    @classmethod
    def of(cls, s: LiveStudent) -> "LiveStudentResponse":
        link = s.student.link
        p = s.presence
        return cls(
            student_id=s.student.student_id,
            name=s.student.name,
            zep_nickname=link.zep_nickname,
            hrd_status=s.hrd_status,
            zep_status=s.zep_status,
            zep_status_since=s.zep_status_since,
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
            non_participation_minutes=s.non_participation_minutes,
            needs_check=s.needs_check,
            notes=LiveNotesResponse(
                month_break_warnings=s.month_warnings,
                pending_checks=s.pending_today + s.pending_past,
                outing_target=s.outing_target,
                absence_target=s.absence_target,
                no_checkout=s.no_checkout,
                nickname_missing=not link.zep_nickname,
                duplicate_name=s.duplicate_name,
                discord_missing=s.discord_required and not link.discord_user_id,
                hrd_unlinked=not s.student.hrd_trainee_id,
            ),
            paused_from=link.paused_from if s.paused and not s.vacation else None,
            paused_until=link.paused_until if s.paused and not s.vacation else None,
            pause_reason=link.pause_reason if s.paused and not s.vacation else None,
            vacation=s.vacation,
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
                previous_class_day=t.previous_day,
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
                outing_target=m.outing_target,
                absence_target=m.absence_target,
                no_checkout=m.no_checkout,
                needs_check=m.needs_check,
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
