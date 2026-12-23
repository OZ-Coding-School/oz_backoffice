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
from app.contexts.attendance.domain.hrd_sync import HrdDayValues
from app.contexts.attendance.domain.live_status import (
    HrdStatus,
    LivePhase,
    StudentDay,
    ZepStatus,
    break_minutes,
    hrd_status,
    live_phase,
    month_warning_count,
    non_participation_minutes,
    ongoing_break_since,
    zep_status,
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
    day = StudentDay(None, hrd_known=True)
    assert hrd_status(LivePhase.NO_CLASS, SCHEDULE, kst(11), day, paused=True) is (
        HrdStatus.NO_CLASS
    )
    assert zep_status(
        LivePhase.NO_CLASS, SCHEDULE, kst(11), day, HrdStatus.NO_CLASS, paused=True
    ) == (ZepStatus.NO_CLASS, None)
    assert no_class_reason(SETTINGS, date(2026, 12, 13), set()) == "not_class_day"
    assert no_class_reason(SETTINGS, DAY, {DAY}) == "public_holiday"
    closed = AttendanceSettings(cohort_id=uuid.uuid4(), closed_days=(DAY,))
    assert no_class_reason(closed, DAY, set()) == "closed_day"
    assert no_class_reason(SETTINGS, DAY, set()) is None


def hrd_at(
    at: datetime,
    entry: int | None = None,
    exit_: int | None = None,
    *,
    code: str | None = "02",
    name: str | None = "입실",
    known: bool = True,
    fetched: bool = True,
    paused: bool = False,
) -> HrdStatus:
    phase = live_phase(SCHEDULE, at, monitoring_day=True)
    values = HrdDayValues(entry, exit_, code, name) if fetched else None
    return hrd_status(phase, SCHEDULE, at, StudentDay(None, values, known), paused=paused)


def zep_at(
    at: datetime,
    presence: Presence | None = None,
    *,
    first_entry: datetime | None = None,
    ready_at: datetime | None = None,
    hrd: HrdStatus = HrdStatus.ENTERED,
    paused: bool = False,
) -> tuple[ZepStatus, datetime | None]:
    phase = live_phase(SCHEDULE, at, monitoring_day=True)
    day = StudentDay(presence, first_entry_at=first_entry, ready_at=ready_at)
    return zep_status(phase, SCHEDULE, at, day, hrd, paused=paused)


def test_hrd_entry_states() -> None:
    """T92: 정상 입실 10:10까지(10분 59초), 그 뒤 지각, 지각 처리 마감 14:55부터 결석."""
    assert hrd_at(kst(9, 50)) is HrdStatus.NOT_ENTERED
    assert hrd_at(kst(14)) is HrdStatus.NOT_ENTERED
    assert hrd_at(kst(11), 610) is HrdStatus.ENTERED
    assert hrd_at(kst(11), 611) is HrdStatus.LATE
    assert hrd_at(kst(15), 894) is HrdStatus.LATE
    assert hrd_at(kst(15), 895) is HrdStatus.ABSENT
    # HRD 값을 받지 못했거나 미연결
    assert hrd_at(kst(11), known=False) is HrdStatus.UNKNOWN
    assert hrd_at(kst(11), fetched=False) is HrdStatus.NOT_ENTERED
    assert hrd_at(kst(11), paused=True) is HrdStatus.PAUSED


def test_hrd_checkout_states() -> None:
    """정상 퇴실 시작 18:40 전 퇴실은 조퇴, 18:40부터 퇴실이 없으면 미퇴실."""
    assert hrd_at(kst(14), 600, 818) is HrdStatus.EARLY_LEAVE
    assert hrd_at(kst(14), 620, 818) is HrdStatus.EARLY_LEAVE  # 지각보다 조퇴
    assert hrd_at(kst(18, 39), 600) is HrdStatus.ENTERED
    assert hrd_at(kst(18, 40), 600) is HrdStatus.NOT_CHECKED_OUT
    assert hrd_at(kst(18, 40), 620) is HrdStatus.NOT_CHECKED_OUT
    assert hrd_at(kst(18, 45), 600, 1120) is HrdStatus.ATTENDED
    assert hrd_at(kst(19), 620, 1131) is HrdStatus.LATE  # 지각은 정상 퇴실해도 지각
    # 정상 퇴실 시작까지 입실이 없으면 결석
    assert hrd_at(kst(18, 39)) is HrdStatus.NOT_ENTERED
    assert hrd_at(kst(18, 40)) is HrdStatus.ABSENT
    assert hrd_at(kst(18, 40), fetched=False) is HrdStatus.ABSENT


def test_hrd_vacation_and_outing_first() -> None:
    assert hrd_at(kst(11), code=None, name="휴가") is HrdStatus.VACATION
    assert hrd_at(kst(19), code=None, name="공가") is HrdStatus.VACATION
    assert hrd_at(kst(14), 600, code="05", name="외출") is HrdStatus.OUTING


def test_zep_before_entry_deadline() -> None:
    """감시 시작 09:00 ~ 정상 입실 마감 10:10: 접속만 입실 완료, 카메라까지 수강 준비 완료."""
    on = Presence(online=True, online_at=kst(9, 40), camera_on=True, camera_at=kst(9, 41))
    off = Presence(online=True, online_at=kst(9, 40))
    gone = Presence(online=False, online_at=kst(9, 45))
    assert zep_at(kst(9, 50), on) == (ZepStatus.READY, kst(9, 41))
    assert zep_at(kst(10, 9), off) == (ZepStatus.ENTERED, kst(9, 40))
    # 다시 나가면 들어올 때까지 미입실
    assert zep_at(kst(9, 50), gone, first_entry=kst(9, 40)) == (ZepStatus.NOT_ENTERED, None)
    assert zep_at(kst(9, 50)) == (ZepStatus.NOT_ENTERED, None)
    # 감시 시작 전 기록은 무시
    early = Presence(online=True, online_at=kst(7), camera_on=True, camera_at=kst(7))
    assert zep_at(kst(8), early) == (ZepStatus.NOT_ENTERED, None)
    assert zep_at(kst(9, 50), on, paused=True) == (ZepStatus.PAUSED, None)


def test_zep_in_class() -> None:
    on = Presence(online=True, online_at=kst(9, 50), camera_on=True, camera_at=kst(13))
    assert zep_at(kst(14), on) == (ZepStatus.ATTENDING, kst(13))
    off = Presence(online=True, online_at=kst(9, 50), camera_at=kst(13, 30))
    assert zep_at(kst(14), off) == (ZepStatus.ON_BREAK, kst(13, 30))
    gone = Presence(online=False, online_at=kst(13, 40), away_since=kst(13, 40))
    assert zep_at(kst(14), gone) == (ZepStatus.ON_BREAK, kst(13, 40))
    # 재입실했지만 아직 카메라를 켜지 않음: 퇴장부터 이어진 같은 휴식 (T84 ①)
    back = Presence(online=True, online_at=kst(13, 50), away_since=kst(13, 40))
    assert zep_at(kst(14), back) == (ZepStatus.ON_BREAK, kst(13, 40))
    # 오늘 들어온 적이 없음 (감시 시작 전 기록만)
    assert zep_at(kst(10, 10)) == (ZepStatus.NOT_ENTERED, None)
    stale = Presence(online=False, online_at=kst(7, 30))
    assert zep_at(kst(14), stale, first_entry=kst(7)) == (ZepStatus.NOT_ENTERED, None)
    # 정상 입실 마감 뒤 늦게 들어와도 수강중
    late = Presence(online=True, online_at=kst(10, 30), camera_on=True, camera_at=kst(10, 31))
    assert zep_at(kst(11), late) == (ZepStatus.ATTENDING, kst(10, 31))


def test_zep_lunch_and_exceptions() -> None:
    on = Presence(online=True, online_at=kst(9, 50), camera_on=True, camera_at=kst(9, 51))
    gone = Presence(online=False, online_at=kst(11, 55))
    assert zep_at(kst(12), on) == (ZepStatus.LUNCH, kst(11, 50))
    assert zep_at(kst(12), gone, first_entry=kst(9, 50)) == (ZepStatus.LUNCH, kst(11, 50))
    # 점심에 HRD 미입실은 점심이 아니라 접속 여부로
    assert zep_at(kst(12), on, hrd=HrdStatus.NOT_ENTERED) == (ZepStatus.ONLINE, kst(9, 50))
    assert zep_at(kst(12), gone, first_entry=kst(9, 50), hrd=HrdStatus.NOT_ENTERED) == (
        ZepStatus.LEFT,
        kst(11, 55),
    )
    assert zep_at(kst(12), hrd=HrdStatus.NOT_ENTERED) == (ZepStatus.NOT_ENTERED, None)
    # 조퇴는 수업 중에도 접속 여부로 (휴식이 아님)
    left = Presence(online=False, online_at=kst(13, 40))
    assert zep_at(kst(14), left, first_entry=kst(9, 50), hrd=HrdStatus.EARLY_LEAVE) == (
        ZepStatus.LEFT,
        kst(13, 40),
    )


def test_zep_after_class() -> None:
    on = Presence(online=True, online_at=kst(9, 50), camera_on=True, camera_at=kst(9, 51))
    gone = Presence(online=False, online_at=kst(18, 52))
    assert zep_at(kst(19), on) == (ZepStatus.ONLINE, kst(9, 50))
    assert zep_at(kst(19), gone, first_entry=kst(9, 50)) == (ZepStatus.LEFT, kst(18, 52))
    assert zep_at(kst(19), None, ready_at=kst(9, 52)) == (ZepStatus.LEFT, None)
    assert zep_at(kst(19)) == (ZepStatus.NOT_ENTERED, None)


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


def test_non_participation_minutes() -> None:
    done = row(BreakKind.CAMERA_OFF, kst(10, 30), 90)
    # 진행 중 휴식까지 센 '휴식 − 제한'
    assert non_participation_minutes([done], 90, 80) == 10
    assert non_participation_minutes([done], 70, 80) == 0
    # 저장된 불참 분이 더 크면 그 값
    assert non_participation_minutes([replace(done, overflow_minutes=15)], 90, 80) == 15
