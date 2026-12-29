"""실시간 현황 조회 (decisions T69·F170, 계획 AT-14c).

- 오늘 일정: 감시일 여부·사유, 지금 구간, 기준 시각, 마지막 ZEP 로그·HRD 조회 시각.
- 연동 경고: 저장된 값만 본다(외부 호출 없음). 빠진 설정이 있을 때만 화면이 띄운다.
- 수강생: 수강 중인 수강생만, 이름순. HRD-Net 출결 상태·ZEP 수강 상태는 서버가 정한다(T92).
- 탭(전체·확인 필요)과 검색은 화면이 거른다. 확인 필요는 경고 결정 대기 · 오늘 외출 처리 대상 ·
  오늘 결석 처리 대상 · 직전 감시일 미퇴실(09:00 공유와 같은 대상) 중 하나라도 있는 수강생(T90 ⑧).
"""

import uuid
from collections.abc import Collection
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from typing import Literal, Protocol

from app.contexts.attendance.application.roster import ENROLLED, RosterStudent, build_entries
from app.contexts.attendance.application.settings_service import AlertStaff, AttendanceCohort
from app.contexts.attendance.domain.live_status import (
    HrdStatus,
    LiveDayData,
    LivePhase,
    StudentDay,
    ZepStatus,
    break_minutes,
    daily_break_limit,
    hrd_status,
    live_phase,
    month_warning_count,
    non_participation_minutes,
    ongoing_break_since,
    zep_status,
)
from app.contexts.attendance.domain.schedule import (
    DaySchedule,
    at_minute,
    previous_monitoring_day,
)
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.attendance.domain.state import Presence
from app.core.clock import Clock
from app.shared.errors import NotFoundError
from app.shared.time import business_date

NoClassReason = Literal["not_class_day", "public_holiday", "closed_day"]
WarningCode = Literal[
    "slack_not_configured",
    "zep_log_channel_missing",
    "alert_channel_missing",
    "assistant_missing",
    "staff_slack_missing",
    "discord_guild_missing",
]


class LiveStatusStore(Protocol):
    async def day_data(
        self, cohort_id: uuid.UUID, day: date, previous_day: date | None = None
    ) -> LiveDayData: ...


class LiveSettingsRepository(Protocol):
    async def get_by_cohort(self, cohort_id: uuid.UUID) -> AttendanceSettings | None: ...


class LiveDirectory(Protocol):
    """`app.composition.attendance_cohorts`가 구현한다."""

    async def cohort(self, cohort_id: uuid.UUID) -> AttendanceCohort | None: ...

    async def roster(self, cohort_id: uuid.UUID) -> list[RosterStudent]: ...

    async def alert_staff(self, cohort_id: uuid.UUID) -> AlertStaff: ...

    async def public_holidays(self, start: date, end: date) -> set[date]: ...


@dataclass(frozen=True, slots=True)
class LiveWarning:
    code: WarningCode
    message: str


@dataclass(frozen=True, slots=True)
class LiveToday:
    day: date
    now: datetime
    monitoring_day: bool
    no_class_reason: NoClassReason | None
    phase: LivePhase
    schedule: DaySchedule
    last_zep_event_at: datetime | None
    hrd_fetched_at: datetime | None
    previous_day: date | None  # 직전 감시일 (미퇴실 기준)


@dataclass(frozen=True, slots=True)
class LiveStudent:
    student: RosterStudent
    duplicate_name: bool
    paused: bool  # 감시 제외 (일시 감시 제외·승인된 휴가)
    hrd_status: HrdStatus
    zep_status: ZepStatus
    zep_status_since: datetime | None
    presence: Presence | None
    hrd_entry_minute: int | None
    hrd_exit_minute: int | None
    zep_entered_at: datetime | None
    ready_at: datetime | None
    break_minutes: int
    break_limit_minutes: int
    break_since: datetime | None
    non_participation_minutes: int  # 1일 제한을 넘은 휴식 분 (T84 ⑤)
    month_warnings: int
    pending_today: int
    pending_past: int
    outing_target: bool  # 오늘 외출 처리 대상
    absence_target: bool  # 오늘 결석 처리 대상
    no_checkout: bool  # 직전 감시일 미퇴실
    discord_required: bool  # 수강생 DM을 쓰는 기수라 Discord ID가 필요
    vacation: bool = False  # 오늘 승인된 휴가로 감시 제외 (V18)

    @property
    def needs_check(self) -> bool:
        return bool(
            self.pending_today
            or self.pending_past
            or self.outing_target
            or self.absence_target
            or self.no_checkout
        )


@dataclass(frozen=True, slots=True)
class LiveSummary:
    total: int
    monitored: int
    ready: int
    on_break_camera: int
    on_break_zep: int
    absent: int
    hrd_entered: int
    hrd_exited: int
    pending_today: int
    pending_past: int
    outing_target: int
    absence_target: int
    no_checkout: int
    needs_check: int  # 확인 필요 수강생 수


@dataclass(frozen=True, slots=True)
class LiveView:
    today: LiveToday
    warnings: tuple[LiveWarning, ...]
    summary: LiveSummary
    students: tuple[LiveStudent, ...]


def no_class_reason(
    settings: AttendanceSettings, day: date, holidays: Collection[date]
) -> NoClassReason | None:
    if day.isoweekday() not in settings.class_days:
        return "not_class_day"
    if day in holidays:
        return "public_holiday"
    if day in settings.closed_days:
        return "closed_day"
    return None


def setup_warnings(
    settings: AttendanceSettings,
    cohort: AttendanceCohort,
    staff: AlertStaff,
    *,
    slack_configured: bool,
) -> tuple[LiveWarning, ...]:
    """저장된 값만으로 본 빠진 연동 설정."""
    out: list[LiveWarning] = []
    if not slack_configured:
        out.append(LiveWarning("slack_not_configured", "Slack 봇 토큰이 설정되지 않았어요."))
    if not settings.zep_log_channel_id:
        out.append(
            LiveWarning("zep_log_channel_missing", "ZEP 로그 Slack 채널이 정해지지 않았어요.")
        )
    if settings.slack_alerts_enabled:
        if not cohort.slack_channel_id:
            out.append(
                LiveWarning("alert_channel_missing", "과정 Slack 알림 채널이 정해지지 않았어요.")
            )
        if not staff.assistants:
            out.append(LiveWarning("assistant_missing", "기수 담당 조교가 지정되지 않았어요."))
        members = {m.employee_id: m for m in (*staff.assistants, *staff.managers)}
        missing = sum(not m.slack_member_id for m in members.values())
        if missing:
            out.append(
                LiveWarning(
                    "staff_slack_missing", f"알림 담당 {missing}명의 Slack 멤버 ID가 없어요."
                )
            )
    if settings.student_dm_enabled and not cohort.discord_guild_id:
        out.append(LiveWarning("discord_guild_missing", "기수 디스코드 서버가 연결되지 않았어요."))
    return tuple(out)


class AttendanceLiveService:
    def __init__(
        self,
        *,
        directory: LiveDirectory,
        settings: LiveSettingsRepository,
        store: LiveStatusStore,
        clock: Clock,
        slack_configured: bool,
    ) -> None:
        self._directory = directory
        self._settings = settings
        self._store = store
        self._clock = clock
        self._slack_configured = slack_configured

    async def live(self, cohort_id: uuid.UUID) -> LiveView:
        cohort = await self._directory.cohort(cohort_id)
        if cohort is None:
            raise NotFoundError("기수를 찾을 수 없습니다.", code="cohort_not_found")
        settings = await self._settings.get_by_cohort(cohort_id) or AttendanceSettings(
            cohort_id=cohort_id
        )
        now = self._clock.now()
        day = business_date(now)
        holidays = await self._directory.public_holidays(day - timedelta(days=31), day)
        reason = no_class_reason(settings, day, holidays)
        previous_day = previous_monitoring_day(settings, day, holidays)
        schedule = DaySchedule.of(settings, day)
        phase = live_phase(schedule, now, monitoring_day=reason is None)
        data = await self._store.day_data(cohort_id, day, previous_day)
        staff = await self._directory.alert_staff(cohort_id)
        entries = [
            e
            for e in build_entries(await self._directory.roster(cohort_id), day)
            if e.student.status == ENROLLED
        ]
        entries.sort(key=lambda e: (e.student.name, str(e.student.student_id)))

        students = tuple(
            replace(
                self._student(
                    e.student,
                    e.duplicate_name,
                    not e.monitored,
                    data,
                    phase,
                    schedule,
                    now,
                    settings,
                ),
                vacation=e.excluded_reason == "vacation",
            )
            for e in entries
        )
        monitored = [s for s in students if not s.paused]
        summary = LiveSummary(
            total=len(students),
            monitored=len(monitored),
            ready=sum(s.ready_at is not None for s in monitored),
            on_break_camera=sum(
                s.zep_status is ZepStatus.ON_BREAK and bool(s.presence and s.presence.online)
                for s in students
            ),
            on_break_zep=sum(
                s.zep_status is ZepStatus.ON_BREAK and not (s.presence and s.presence.online)
                for s in students
            ),
            absent=sum(
                s.zep_status is ZepStatus.NOT_ENTERED and now >= schedule.entry_deadline
                for s in students
            ),
            hrd_entered=sum(s.hrd_entry_minute is not None for s in students),
            hrd_exited=sum(s.hrd_exit_minute is not None for s in students),
            pending_today=sum(s.pending_today for s in students),
            pending_past=sum(s.pending_past for s in students),
            outing_target=sum(s.outing_target for s in students),
            absence_target=sum(s.absence_target for s in students),
            no_checkout=sum(s.no_checkout for s in students),
            needs_check=sum(s.needs_check for s in students),
        )
        return LiveView(
            today=LiveToday(
                day=day,
                now=now,
                monitoring_day=reason is None,
                no_class_reason=reason,
                phase=phase,
                schedule=schedule,
                last_zep_event_at=data.last_zep_event_at,
                hrd_fetched_at=data.hrd_fetched_at,
                previous_day=previous_day,
            ),
            warnings=setup_warnings(
                settings, cohort, staff, slack_configured=self._slack_configured
            ),
            summary=summary,
            students=students,
        )

    @staticmethod
    def _student(
        student: RosterStudent,
        duplicate_name: bool,
        paused: bool,
        data: LiveDayData,
        phase: LivePhase,
        schedule: DaySchedule,
        now: datetime,
        settings: AttendanceSettings,
    ) -> LiveStudent:
        sid = student.student_id
        hrd = data.hrd.get(sid)
        ready_at = data.ready_at.get(sid)
        presence = data.presences.get(sid)
        day = StudentDay(
            presence=presence,
            hrd=hrd,
            hrd_known=bool(student.hrd_trainee_id) and data.hrd_fetched_at is not None,
            first_entry_at=data.first_entry_at.get(sid),
            ready_at=ready_at,
        )
        hrd_now = hrd_status(phase, schedule, now, day, paused=paused)
        zep_now, zep_since = zep_status(phase, schedule, now, day, hrd_now, paused=paused)
        rows = data.breaks.get(sid, [])
        qr_entry = (
            at_minute(schedule.day, hrd.entry_minute)
            if hrd is not None and hrd.entry_minute is not None
            else None
        )
        total = break_minutes(schedule, rows, now)
        limit = daily_break_limit(schedule, qr_entry)
        return LiveStudent(
            student=student,
            duplicate_name=duplicate_name,
            paused=paused,
            hrd_status=hrd_now,
            zep_status=zep_now,
            zep_status_since=zep_since,
            presence=presence,
            hrd_entry_minute=hrd.entry_minute if hrd else None,
            hrd_exit_minute=hrd.exit_minute if hrd else None,
            zep_entered_at=data.first_entry_at.get(sid),
            ready_at=ready_at,
            break_minutes=total,
            break_limit_minutes=limit,
            break_since=ongoing_break_since(rows),
            non_participation_minutes=non_participation_minutes(rows, total, limit),
            month_warnings=month_warning_count(data.month_warning_breaks.get(sid, [])),
            pending_today=data.pending_today.get(sid, 0),
            pending_past=data.pending_past.get(sid, 0),
            outing_target=sid in data.outing_target,
            absence_target=sid in data.absence_target,
            no_checkout=sid in data.no_checkout,
            discord_required=settings.student_dm_enabled,
        )
