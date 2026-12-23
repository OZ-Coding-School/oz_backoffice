"""실시간 현황 구간·현재 상태·휴식 분 (AT-14c, decisions T69)."""

import uuid
from dataclasses import replace
from datetime import date, datetime, timedelta

import pytest

from app.contexts.attendance.application.live_status import no_class_reason, setup_warnings
from app.contexts.attendance.application.settings_service import (
    AlertStaff,
    AlertStaffMember,
    AttendanceCohort,
)
from app.contexts.attendance.domain.enums import BreakKind, WarningDecision
from app.contexts.attendance.domain.live_status import (
    LivePhase,
    LiveStatus,
    StudentDay,
    break_minutes,
    live_phase,
    month_warning_count,
    non_participation_minutes,
    ongoing_break_since,
    student_status,
)
from app.contexts.attendance.domain.schedule import DaySchedule
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.attendance.domain.state import IntervalRow, Presence
from app.shared.time import KST

pytestmark = pytest.mark.unit

DAY = date(2026, 12, 14)  # 월요일, 기본 일정 10:00~18:50 · 점심 11:50~12:50
SETTINGS = AttendanceSettings(cohort_id=uuid.uuid4())
SCHEDULE = DaySchedule.of(SETTINGS, DAY)


def kst(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, 14, hour, minute, tzinfo=KST)


def row(
    kind: BreakKind,
    start: datetime,
    minutes: int,
    *,
    ended: bool = True,
    decision: WarningDecision | None = None,
) -> IntervalRow:
    return IntervalRow(
        id=uuid.uuid4(),
        kind=kind,
        started_at=start,
        start=None,
        ended_at=start + timedelta(minutes=minutes) if ended else None,
        minutes=minutes,
        warning_decision=decision,
    )


@pytest.mark.parametrize(
    ("at", "phase"),
    [
        (kst(0), LivePhase.BEFORE_CLASS),  # 0시부터 수업 전 (T90 ⑦)
        (kst(9, 59), LivePhase.BEFORE_CLASS),
        (kst(10), LivePhase.CLASS),
        (kst(11, 50), LivePhase.LUNCH),
        (kst(12, 50), LivePhase.CLASS),
        (kst(18, 50), LivePhase.AFTER),
        (kst(23, 59), LivePhase.AFTER),
    ],
)
def test_phase_boundaries(at: datetime, phase: LivePhase) -> None:
    assert live_phase(SCHEDULE, at, monitoring_day=True) is phase


def test_no_class_day() -> None:
    assert live_phase(SCHEDULE, kst(11), monitoring_day=False) is LivePhase.NO_CLASS
    status, _ = student_status(
        LivePhase.NO_CLASS, SCHEDULE, kst(11), StudentDay(None, None, None, None), paused=False
    )
    assert status is LiveStatus.NO_CLASS
    assert no_class_reason(SETTINGS, date(2026, 12, 13), set()) == "not_class_day"
    assert no_class_reason(SETTINGS, DAY, {DAY}) == "public_holiday"
    closed = AttendanceSettings(cohort_id=uuid.uuid4(), closed_days=(DAY,))
    assert no_class_reason(closed, DAY, set()) == "closed_day"
    assert no_class_reason(SETTINGS, DAY, set()) is None


def status_at(
    at: datetime,
    presence: Presence | None = None,
    ready_at: datetime | None = None,
    entry: int | None = None,
    exit_: int | None = None,
    paused: bool = False,
    hrd_known: bool = False,
) -> tuple[LiveStatus, datetime | None]:
    phase = live_phase(SCHEDULE, at, monitoring_day=True)
    return student_status(
        phase,
        SCHEDULE,
        at,
        StudentDay(presence, ready_at, entry, exit_, hrd_known=hrd_known),
        paused=paused,
    )


def test_before_class_ready_or_not() -> None:
    on = Presence(online=True, online_at=kst(9, 40), camera_on=True, camera_at=kst(9, 41))
    assert status_at(kst(9, 50), on, ready_at=kst(9, 41)) == (LiveStatus.READY, kst(9, 41))
    off = Presence(online=True, online_at=kst(9, 40))
    assert status_at(kst(9, 50), off) == (LiveStatus.BEFORE_ENTRY, None)
    assert status_at(kst(1), on, ready_at=kst(0, 30)) == (LiveStatus.READY, kst(0, 30))
    assert status_at(kst(9, 50), on, paused=True) == (LiveStatus.PAUSED, None)


def test_in_class_absent_after_zep_deadline() -> None:
    assert status_at(kst(10, 10)) == (LiveStatus.BEFORE_ENTRY, None)
    # ZEP 입실 마감 10:11부터 미입실
    assert status_at(kst(10, 11)) == (LiveStatus.ABSENT, kst(10, 11))
    assert status_at(kst(12)) == (LiveStatus.ABSENT, kst(10, 11))


def test_in_class_states() -> None:
    ready = kst(9, 50)
    on = Presence(online=True, camera_on=True, camera_at=kst(13))
    assert status_at(kst(14), on, ready) == (LiveStatus.ATTENDING, kst(13))
    off = Presence(online=True, camera_on=False, camera_at=kst(13, 30))
    assert status_at(kst(14), off, ready) == (LiveStatus.ON_BREAK, kst(13, 30))
    gone = Presence(online=False, online_at=kst(13, 40), away_since=kst(13, 40))
    assert status_at(kst(14), gone, ready) == (LiveStatus.ZEP_AWAY, kst(13, 40))
    # 재입실했지만 아직 카메라를 켜지 않음: 퇴장부터 이어진 같은 휴식 (T84 ①)
    back = Presence(online=True, online_at=kst(13, 50), away_since=kst(13, 40))
    assert status_at(kst(14), back, ready) == (LiveStatus.ON_BREAK, kst(13, 40))
    assert status_at(kst(14), None, ready) == (LiveStatus.ZEP_AWAY, None)
    assert status_at(kst(12), on, ready) == (LiveStatus.LUNCH, kst(11, 50))


def test_after_class() -> None:
    assert status_at(kst(19), entry=600, exit_=1131) == (LiveStatus.CHECKED_OUT, kst(18, 51))
    assert status_at(kst(19), ready_at=kst(9, 50)) == (LiveStatus.NOT_CHECKED_OUT, None)
    assert status_at(kst(20), entry=600) == (LiveStatus.NOT_CHECKED_OUT, None)
    # 종료 뒤 ZEP·HRD 입실이 모두 없으면 미입실 (T90 ⑦)
    assert status_at(kst(20)) == (LiveStatus.ABSENT, kst(18, 50))
    # 수업 중 HRD 퇴실(조퇴)
    assert status_at(kst(14), ready_at=kst(9, 50), entry=590, exit_=818) == (
        LiveStatus.CHECKED_OUT,
        kst(13, 38),
    )


def test_break_minutes_and_warnings() -> None:
    rows = [
        row(BreakKind.CAMERA_OFF, kst(10, 30), 12, decision=WarningDecision.WARNED),
        row(BreakKind.ZEP_EXIT, kst(11), 5),
        row(BreakKind.ZEP_EXIT, kst(11, 20), 7),
        row(BreakKind.CAMERA_OFF, kst(14), 1, ended=False),
    ]
    # 퇴장·카메라 OFF 구분 없이 모두 휴식 (T80). 진행 중은 지금까지 분(올림): 14:00 ~ 14:04:30 → 5분
    assert break_minutes(SCHEDULE, rows, kst(14, 4) + timedelta(seconds=30)) == 12 + 5 + 7 + 5
    assert ongoing_break_since(rows) == kst(14)

    assert ongoing_break_since(rows[:3]) is None
    month = [
        rows[0],
        row(BreakKind.CAMERA_OFF, kst(15), 11, decision=WarningDecision.NO_SANCTION),
        row(BreakKind.CAMERA_OFF, kst(16), 11, decision=WarningDecision.PENDING),
    ]
    assert month_warning_count(month) == 1


def _cohort(guild: str | None = None, channel: str | None = None) -> AttendanceCohort:
    return AttendanceCohort(
        cohort_id=uuid.uuid4(),
        bootcamp_id=uuid.uuid4(),
        slack_channel_id=channel,
        discord_guild_id=guild,
    )


def _member(slack: str | None) -> AlertStaffMember:
    return AlertStaffMember(employee_id=uuid.uuid4(), name="조교", slack_member_id=slack)


def test_setup_warnings_only_for_used_features() -> None:
    plain = AttendanceSettings(cohort_id=uuid.uuid4(), zep_log_channel_id="C1")
    assert setup_warnings(plain, _cohort(), AlertStaff(), slack_configured=True) == ()
    codes = [
        w.code
        for w in setup_warnings(
            AttendanceSettings(
                cohort_id=uuid.uuid4(), slack_alerts_enabled=True, student_dm_enabled=True
            ),
            _cohort(),
            AlertStaff(managers=(_member(None), _member("U1"))),
            slack_configured=False,
        )
    ]
    assert codes == [
        "slack_not_configured",
        "zep_log_channel_missing",
        "alert_channel_missing",
        "assistant_missing",
        "staff_slack_missing",
        "discord_guild_missing",
    ]
    ok = setup_warnings(
        AttendanceSettings(
            cohort_id=uuid.uuid4(),
            zep_log_channel_id="C1",
            slack_alerts_enabled=True,
            student_dm_enabled=True,
        ),
        _cohort(guild="G1", channel="C2"),
        AlertStaff(assistants=(_member("U2"),)),
        slack_configured=True,
    )
    assert ok == ()


def test_hrd_entry_missing_when_hrd_known() -> None:
    """T72: HRD 값을 아는 수강생은 HRD 입실이 없으면 수업 중 'HRD 미입실', 종료 뒤 '결석'."""
    ready = kst(9, 52)
    on = Presence(online=True, camera_on=True, camera_at=kst(9, 54))
    gone = Presence(online=False, online_at=kst(10, 18), away_since=kst(10, 18))
    # 수업 중: ZEP 입실 완료여도 HRD 입실이 없으면 ZEP 상태보다 먼저
    assert status_at(kst(14), on, ready, hrd_known=True) == (LiveStatus.HRD_NOT_ENTERED, None)
    assert status_at(kst(12), on, ready, hrd_known=True) == (LiveStatus.HRD_NOT_ENTERED, None)
    assert status_at(kst(14), on, ready, entry=601, hrd_known=True) == (
        LiveStatus.ATTENDING,
        kst(9, 54),
    )
    # ZEP 입실 완료 전은 지금처럼
    assert status_at(kst(10, 5), hrd_known=True) == (LiveStatus.BEFORE_ENTRY, None)
    assert status_at(kst(11), hrd_known=True) == (LiveStatus.ABSENT, kst(10, 11))
    # 종료 뒤: ZEP 기록과 상관없이 결석
    assert status_at(kst(18, 55), gone, ready, hrd_known=True) == (
        LiveStatus.HRD_ABSENT,
        kst(18, 50),
    )
    assert status_at(kst(20), hrd_known=True) == (LiveStatus.HRD_ABSENT, kst(18, 50))
    assert status_at(kst(19), ready_at=ready, entry=600, hrd_known=True) == (
        LiveStatus.NOT_CHECKED_OUT,
        None,
    )
    # HRD 값을 모르면 지금처럼 ZEP 기준
    assert status_at(kst(14), on, ready) == (LiveStatus.ATTENDING, kst(9, 54))
    assert status_at(kst(19), gone, ready) == (LiveStatus.NOT_CHECKED_OUT, None)


def test_non_participation_minutes() -> None:
    done = row(BreakKind.CAMERA_OFF, kst(10, 30), 90)
    # 진행 중 휴식까지 센 '휴식 − 제한'
    assert non_participation_minutes([done], 90, 80) == 10
    assert non_participation_minutes([done], 70, 80) == 0
    # 저장된 불참 분이 더 크면 그 값
    assert non_participation_minutes([replace(done, overflow_minutes=15)], 90, 80) == 15
