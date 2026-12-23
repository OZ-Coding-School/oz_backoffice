"""수강생 ZEP 현재 상태와 그날 휴식·히스토리 (decisions T80·T84, 재설계 R-2).

휴식은 접속 + 카메라 ON이 아닌 동안 하나(퇴장·카메라 OFF 구분 없음), 계산은 정상 입실 마감 또는
HRD 입실 QR부터 정규 일정 종료까지(점심 제외), 1일 제한을 넘은 분은 훈련 불참이다.
"""

import uuid
from datetime import date, datetime, timedelta

import pytest

from app.contexts.attendance.domain.enums import (
    ONCE_PER_DAY,
    BreakEndReason,
    BreakKind,
    BreakReturn,
    HistoryType,
    WarningDecision,
)
from app.contexts.attendance.domain.schedule import DaySchedule
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.attendance.domain.state import (
    DayRecord,
    DayTotals,
    HistoryDraft,
    IntervalRow,
    Outcome,
    Presence,
    SlackRef,
    ZepEvent,
    advance,
    apply_event,
    break_calc,
    close_now,
    minutes,
)
from app.contexts.attendance.domain.zep_log import ZepAction
from app.shared.time import KST

pytestmark = pytest.mark.unit

DAY = date(2026, 12, 10)  # 목요일, 기본 일정 10:00~18:50 · 점심 11:50~12:50
SCHEDULE = DaySchedule.of(AttendanceSettings(cohort_id=uuid.uuid4()), DAY)

ENTER, EXIT = ZepAction.ENTER, ZepAction.EXIT
ON, OFF = ZepAction.CAMERA_ON, ZepAction.CAMERA_OFF
H = HistoryType


def kst(hour: int, minute: int = 0, second: int = 0, day: int = 10) -> datetime:
    return datetime(2026, 12, day, hour, minute, second, tzinfo=KST)


class Day:
    """저장소처럼 현재 상태·휴식·히스토리를 들고, 이벤트·시간을 차례로 반영한다.

    히스토리는 DB 유일 제약처럼 거른다(하루 한 번 유형).
    """

    def __init__(
        self,
        presence: Presence | None = None,
        *,
        linked: bool = False,
        qr_entry: datetime | None = None,
        monitoring: bool = True,
    ) -> None:
        self.presence = presence
        self.calc = break_calc(SCHEDULE, monitoring=monitoring, linked=linked, qr_entry=qr_entry)
        self.rows: dict[uuid.UUID, IntervalRow] = {}
        self.histories: list[HistoryDraft] = []
        self.last: Outcome | None = None

    def record(self) -> DayRecord:
        rows = self.rows.values()
        return DayRecord(
            calc=self.calc,
            open_row=next((r for r in rows if r.ended_at is None), None),
            closed_minutes=sum(r.minutes for r in rows if r.ended_at is not None),
            recorded=frozenset(h.type for h in self.histories if h.type in ONCE_PER_DAY),
        )

    def _keep(self, outcome: Outcome) -> Outcome:
        self.presence = outcome.presence
        for row in outcome.breaks:
            self.rows[row.id] = row
        self.histories.extend(outcome.histories)
        self.last = outcome
        return outcome

    def event(self, action: ZepAction, at: datetime) -> Outcome:
        event = ZepEvent(action, at, SlackRef(str(at.timestamp()), action.value))
        return self._keep(apply_event(self.presence, self.record(), event, SCHEDULE))

    def tick(self, now: datetime) -> Outcome:
        return self._keep(advance(self.presence or Presence(), self.record(), now, SCHEDULE))

    def close(self, now: datetime) -> Outcome:
        return self._keep(close_now(self.presence or Presence(), self.record(), now, SCHEDULE))

    def types(self) -> list[HistoryType]:
        return [h.type for h in self.histories]

    def one(self) -> IntervalRow:
        (row,) = self.rows.values()
        return row

    def at(self, t: HistoryType) -> datetime:
        (h,) = [h for h in self.histories if h.type is t]
        return h.at


READY_AT = kst(9, 55)


def ready_day(at: datetime = READY_AT) -> Day:
    day = Day()
    day.event(ENTER, at - timedelta(minutes=1))
    day.event(ON, at)
    return day


def test_minutes_rounds_up() -> None:
    assert minutes(timedelta()) == 0
    assert minutes(timedelta(seconds=1)) == 1
    assert minutes(timedelta(minutes=2)) == 2


def test_ready_and_no_break() -> None:
    day = ready_day()
    assert day.types() == [H.ZEP_ENTERED, H.READY]
    assert day.presence is not None
    assert day.presence.ready_at == kst(9, 55)
    out = day.tick(kst(18, 50))
    assert day.rows == {}
    assert out.totals == DayTotals(80, 0, 0)  # 7시간 50분 → 8시간 → 80분
    assert out.due == kst(0, day=11)  # 켠 채면 다음 날 0시


def test_never_entered_breaks_from_entry_deadline() -> None:
    """한 번도 켜지 않은 수강생은 정상 입실 마감(10:10)부터 휴식."""
    day = Day()
    assert day.tick(kst(10, 10)).due == kst(10, 11)  # 1분을 센 때 행을 만든다
    assert day.rows == {}
    day.tick(kst(10, 15))
    row = day.one()
    assert (row.kind, row.started_at, row.minutes, row.ended_at) == (
        BreakKind.ZEP_EXIT,
        kst(10, 10),
        5,
        None,
    )
    assert day.types() == [H.BREAK_START]


def test_camera_off_then_on_is_one_break_over_limit() -> None:
    day = ready_day()
    day.event(OFF, kst(10, 30))
    out = day.event(ON, kst(10, 55))
    row = day.one()
    assert (row.kind, row.started_at, row.ended_at, row.end_reason, row.minutes) == (
        BreakKind.CAMERA_OFF,
        kst(10, 30),
        kst(10, 55),
        BreakEndReason.RETURNED,
        25,
    )
    # 1회 제한 20분(기본)을 넘은 순간
    assert (row.over_limit_at, row.warning_decision) == (kst(10, 50), WarningDecision.PENDING)
    assert day.types()[2:] == [H.BREAK_START, H.BREAK_OVER_LIMIT, H.BREAK_END]
    assert row.returned_by is BreakReturn.CAMERA_ON
    assert day.at(H.BREAK_OVER_LIMIT) == kst(10, 50)
    assert out.returned == (row.id,)
    assert row.start is not None  # 근거 메시지
    assert row.end is not None


def test_exit_and_reenter_keeps_same_break_until_camera_on() -> None:
    """T84 ①: 재입장만으로는 끝나지 않고 카메라를 켜야 끝난다."""
    day = ready_day()
    day.event(EXIT, kst(10, 30))
    day.event(ENTER, kst(10, 35))
    day.event(ON, kst(10, 38))
    row = day.one()
    assert (row.kind, row.started_at, row.ended_at, row.minutes) == (
        BreakKind.ZEP_EXIT,
        kst(10, 30),
        kst(10, 38),
        8,
    )
    assert row.over_limit_at is None
    # 입장·퇴장은 히스토리가 아니다 (T94 ②), 재입실은 복귀 근거로 남긴다 (T95 ④)
    assert day.types()[2:] == [H.BREAK_START, H.BREAK_END]
    assert row.returned_by is BreakReturn.ZEP_REENTRY


def test_camera_off_break_ended_after_reentry_is_reentry() -> None:
    day = ready_day()
    day.event(OFF, kst(10, 30))
    day.event(EXIT, kst(10, 32))
    day.event(ENTER, kst(10, 35))
    day.event(ON, kst(10, 36))
    row = day.one()
    assert (row.kind, row.returned_by) == (BreakKind.CAMERA_OFF, BreakReturn.ZEP_REENTRY)


def test_zep_entered_once_after_watch_start() -> None:
    """T95 ②: 감시 시작(정규 시작 1시간 전) 전 입장은 ZEP 입실 완료가 아니다."""
    day = Day()
    day.event(ENTER, kst(8, 50))
    day.event(EXIT, kst(8, 55))
    assert day.types() == []
    day.event(ENTER, kst(9, 0))
    day.event(EXIT, kst(9, 10))
    day.event(ENTER, kst(9, 20))
    assert day.types() == [H.ZEP_ENTERED]
    assert day.at(H.ZEP_ENTERED) == kst(9, 0)


def test_reenter_without_camera_does_not_end_break() -> None:
    day = ready_day()
    day.event(EXIT, kst(10, 30))
    day.event(ENTER, kst(10, 35))
    day.tick(kst(10, 50))
    assert day.one().over_limit_at is None  # 딱 20분은 넘은 것이 아니다
    day.tick(kst(10, 55))
    row = day.one()
    assert (row.ended_at, row.minutes, row.over_limit_at) == (None, 25, kst(10, 50))


def test_lunch_is_not_counted() -> None:
    day = ready_day()
    day.event(OFF, kst(11, 45))
    day.event(ON, kst(12, 55))
    row = day.one()
    assert row.minutes == 10
    assert row.over_limit_at is None


def test_class_end_closes_open_break() -> None:
    day = ready_day()
    day.event(OFF, kst(18, 30))
    out = day.tick(kst(19))
    row = day.one()
    assert (row.ended_at, row.end_reason, row.minutes) == (
        kst(18, 50),
        BreakEndReason.CLASS_END,
        20,
    )
    assert day.at(H.BREAK_END) == kst(18, 50)
    assert out.returned == ()
    assert out.due is None  # 카메라가 꺼져 있으면 다음 날 0시도 없음


def test_daily_limit_overflow_is_non_participation() -> None:
    day = ready_day()
    day.event(OFF, kst(13))
    out = day.tick(kst(14, 30))
    row = day.one()
    assert (row.minutes, row.overflow_minutes) == (90, 10)
    assert day.at(H.BREAK_OVER_LIMIT) == kst(13, 20)
    assert day.at(H.DAILY_BREAK_OVER) == kst(14, 20)
    assert out.totals == DayTotals(80, 90, 10)


def test_overflow_counts_only_new_minutes_after_earlier_breaks() -> None:
    day = ready_day()
    day.event(OFF, kst(13))
    day.event(ON, kst(14, 15))  # 75분
    day.event(OFF, kst(15))
    out = day.event(ON, kst(15, 12))  # 12분 → 합 87분, 이번 휴식에서 7분이 불참
    first, second = sorted(day.rows.values(), key=lambda r: r.started_at)
    assert (first.overflow_minutes, second.overflow_minutes) == (0, 7)
    assert day.at(H.DAILY_BREAK_OVER) == kst(15, 5)
    assert out.totals == DayTotals(80, 87, 7)


def test_absence_target_when_non_participation_reaches_half() -> None:
    """불참(1일 제한을 넘은 휴식)이 소정훈련시간 절반 이상: 80 + 235 = 315분."""
    day = Day()
    day.tick(kst(17))
    assert day.at(H.DAILY_BREAK_OVER) == kst(11, 30)  # 10:10부터 80분
    # 10:10~11:50 100분 + 12:50부터 215분 → 16:25
    assert day.at(H.ABSENCE_TARGET) == kst(16, 25)
    day.tick(kst(18))
    assert day.types().count(H.ABSENCE_TARGET) == 1  # 하루 한 번


def test_linked_student_waits_for_qr_entry() -> None:
    """T84 ②: HRD 연결이면 입실 QR을 받기 전에는 계산하지 않는다."""
    day = Day(linked=True)
    out = day.tick(kst(11))
    assert (day.rows, out.totals, out.due) == ({}, None, None)


def test_late_qr_entry_starts_break_and_limit() -> None:
    """지각 입실 QR 10:30부터 계산, 1일 제한은 남은 훈련시간 기준(버림)."""
    day = Day(linked=True, qr_entry=kst(10, 30))
    out = day.tick(kst(10, 40))
    row = day.one()
    assert (row.started_at, row.minutes) == (kst(10, 30), 10)
    # 남은 훈련시간 80 + 360 = 440분 → 7시간 → 70분
    assert out.totals == DayTotals(70, 10, 0)


def test_not_monitoring_day_only_records() -> None:
    day = Day(monitoring=False)
    day.event(ENTER, kst(10))
    day.event(ON, kst(10, 5))
    out = day.event(OFF, kst(10, 30))
    assert day.rows == {}
    assert out.totals is None
    assert day.types() == [H.ZEP_ENTERED, H.READY]


def test_earlier_or_same_event_is_ignored() -> None:
    day = ready_day()
    out = day.event(OFF, kst(9, 55))
    assert out.ignored
    assert day.presence is not None
    assert day.presence.camera_on


def test_due_points_to_next_threshold() -> None:
    day = ready_day()
    assert day.event(OFF, kst(10, 30)).due == kst(10, 31)
    # 1회 제한 20분을 넘는 때 (닿은 시각 바로 뒤)
    assert day.tick(kst(10, 31)).due == kst(10, 50, 1)
    assert day.types()[2:] == [H.BREAK_START]
    day.tick(kst(10, 51))
    assert day.at(H.BREAK_OVER_LIMIT) == kst(10, 50)
    assert day.last is not None
    assert day.last.due == kst(11, 50, 1)  # 하루 80분을 넘는 때


def test_overnight_active_is_ready_at_midnight() -> None:
    presence = Presence(
        online=True,
        online_at=kst(20, day=9),
        camera_on=True,
        camera_at=kst(20, day=9),
        ready_at=kst(9, day=9),
        last_event_at=kst(20, day=9),
    )
    day = Day(presence)
    day.tick(kst(0))
    assert day.types() == [H.READY]
    assert day.at(H.READY) == kst(0)


def test_close_now_ends_break_as_excluded() -> None:
    day = ready_day()
    day.event(OFF, kst(10, 30))
    out = day.close(kst(10, 45))
    row = day.one()
    assert (row.ended_at, row.end_reason, row.minutes) == (
        kst(10, 45),
        BreakEndReason.EXCLUDED,
        15,
    )
    assert row.returned_by is None
    assert out.due is None
    assert H.BREAK_END not in day.types()  # 감시 제외로 닫으면 종료는 남기지 않는다 (T94 ⑤)
