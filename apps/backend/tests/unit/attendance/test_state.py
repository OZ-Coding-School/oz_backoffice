"""수강생 ZEP 현재 상태와 그날 히스토리·구간 (AT-10c·AT-11, decisions T35·T39·T51·T53·T54·T55)."""

import dataclasses
import uuid
from datetime import date, datetime, timedelta

import pytest

from app.contexts.attendance.domain.enums import ONCE_PER_DAY, BreakKind, HistoryType
from app.contexts.attendance.domain.schedule import DaySchedule
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.attendance.domain.state import (
    DayRecord,
    HistoryDraft,
    IntervalRow,
    Outcome,
    Presence,
    SlackRef,
    ZepEvent,
    advance,
    apply_event,
    close_now,
    minutes,
    open_since,
)
from app.contexts.attendance.domain.zep_log import ZepAction
from app.shared.time import KST

pytestmark = pytest.mark.unit

DAY = date(2026, 12, 10)  # 목요일, 기본 일정 10:00~18:50 · 점심 11:50~12:50, 하루 휴식 80분
SCHEDULE = DaySchedule.of(AttendanceSettings(cohort_id=uuid.uuid4()), DAY)

ENTER, EXIT = ZepAction.ENTER, ZepAction.EXIT
ON, OFF = ZepAction.CAMERA_ON, ZepAction.CAMERA_OFF
H = HistoryType


def kst(hour: int, minute: int = 0, second: int = 0, day: int = 10) -> datetime:
    return datetime(2026, 12, day, hour, minute, second, tzinfo=KST)


def m(value: float) -> timedelta:
    return timedelta(minutes=value)


READY = kst(9, 55)


class Day:
    """저장소처럼 현재 상태·구간·히스토리를 들고, 이벤트·시간을 차례로 반영한다.

    히스토리는 DB 유일 제약처럼 거른다(하루 한 번 유형·구간마다 1회 초과·메시지마다 퇴실/재입실).
    """

    def __init__(self, presence: Presence | None = None, *, month_over_before: int = 0) -> None:
        self.presence = presence
        self.rows: dict[uuid.UUID, IntervalRow] = {}
        self.histories: list[HistoryDraft] = []
        self.month_over_before = month_over_before
        self.last: Outcome | None = None

    def record(self) -> DayRecord:
        p = self.presence or Presence()

        def current(kind: BreakKind) -> IntervalRow | None:
            since = open_since(p, kind, SCHEDULE)
            rows = self.rows.values()
            return next((r for r in rows if r.kind is kind and r.started_at == since), None)

        closed = sum(
            r.minutes
            for r in self.rows.values()
            if r.ended_at is not None and (r.kind is BreakKind.CAMERA_OFF or r.counted_as_break)
        )
        over = sum(r.over_limit_seq is not None for r in self.rows.values())
        return DayRecord(
            break_row=current(BreakKind.CAMERA_OFF),
            exit_row=current(BreakKind.ZEP_EXIT),
            closed_break_minutes=closed,
            month_over_count=self.month_over_before + over,
            recorded=frozenset(h.type for h in self.histories if h.type in ONCE_PER_DAY),
        )

    def _keep(self, h: HistoryDraft) -> bool:
        for old in self.histories:
            if old.type is not h.type:
                continue
            if h.type in ONCE_PER_DAY:
                return False
            if h.type is H.BREAK_OVER_LIMIT and old.break_id == h.break_id:
                return False
            if h.type in (H.EXIT, H.REENTRY) and old.message == h.message:
                return False
        return True

    def _take(self, out: Outcome) -> Outcome:
        self.last = out
        if out.ignored:
            return out
        self.presence = out.presence
        self.rows.update({r.id: r for r in out.breaks})
        self.histories += [h for h in out.histories if self._keep(h)]
        return out

    def ev(self, action: ZepAction, at: datetime) -> Outcome:
        message = SlackRef(ts=str(at.timestamp()), text=action.value)
        event = ZepEvent(action, at, message)
        return self._take(apply_event(self.presence, self.record(), event, SCHEDULE))

    def to(self, now: datetime) -> Outcome:
        return self._take(advance(self.presence or Presence(), self.record(), now, SCHEDULE))

    def ready(self, at: datetime = READY) -> "Day":
        self.ev(ENTER, at - m(1))
        self.ev(ON, at)
        return self

    @property
    def p(self) -> Presence:
        assert self.presence is not None
        return self.presence

    def types(self) -> list[HistoryType]:
        return [h.type for h in self.histories]

    def of(self, t: HistoryType) -> HistoryDraft:
        (found,) = [h for h in self.histories if h.type is t]
        return found

    def rows_of(self, kind: BreakKind) -> list[IntervalRow]:
        rows = (r for r in self.rows.values() if r.kind is kind)
        return sorted(rows, key=lambda r: r.started_at)


def test_minutes_round_up() -> None:
    assert minutes(timedelta()) == 0
    assert minutes(timedelta(seconds=1)) == 1
    assert minutes(m(1)) == 1
    assert minutes(timedelta(seconds=61)) == 2


# ---------------------------------------------------------------- 입실
def test_ready_on_time_records_first_entry_and_ready() -> None:
    d = Day().ready(kst(10, 10))  # 시작 + 유예 10분까지는 정상
    assert d.types() == [H.FIRST_ENTRY, H.READY]
    first = d.of(H.FIRST_ENTRY)
    assert (first.at, first.needs_check) == (kst(10, 9), False)
    assert first.message is not None
    ready = d.of(H.READY)  # 수강 준비 완료: 입실 + 카메라 ON (T55)
    assert (ready.at, ready.needs_check) == (kst(10, 10), False)
    assert ready.message is not None
    assert ready.message.text == ON.value
    assert d.p.online
    assert d.p.camera_on
    assert d.p.ready_at == kst(10, 10)
    assert d.last is not None
    assert d.last.due == SCHEDULE.end


def test_ready_after_grace_is_zep_late_entry() -> None:
    d = Day().ready(kst(10, 10, 1))
    late = d.of(H.ZEP_LATE_ENTRY)
    assert (late.at, late.needs_check) == (kst(10, 10, 1), True)


def test_ready_at_or_after_end_is_not_late_entry() -> None:
    d = Day().ready(kst(18, 50))
    assert d.types() == [H.FIRST_ENTRY, H.READY]


def test_entry_without_camera_is_not_ready() -> None:
    d = Day()
    d.ev(ENTER, kst(9, 50))
    assert d.p.ready_at is None
    d.ev(OFF, kst(10, 30))  # 준비 전 카메라 OFF는 휴식이 아님
    d.to(kst(10, 40))
    assert d.rows == {}
    d.ev(ON, kst(10, 40, 30))
    d.ev(OFF, kst(10, 45, 30))
    d.ev(ON, kst(10, 50))
    assert d.p.ready_at == kst(10, 40, 30)  # 준비 시각은 처음 한 번
    assert d.types() == [H.FIRST_ENTRY, H.READY, H.ZEP_LATE_ENTRY]
    assert d.of(H.READY).at == kst(10, 40, 30)


def test_camera_event_without_enter_counts_as_entry() -> None:
    d = Day()
    d.ev(ON, kst(9, 59))
    assert d.types() == [H.FIRST_ENTRY, H.READY]
    assert d.of(H.FIRST_ENTRY).at == kst(9, 59)
    assert d.p.online
    assert d.p.camera_on
    assert d.p.ready_at == kst(9, 59)


def test_first_entry_is_recorded_even_before_watch_start() -> None:
    d = Day()
    d.ev(ENTER, kst(8, 0))
    d.ev(EXIT, kst(8, 30))  # 감시 시작(09:00) 전 퇴장·입장은 히스토리 없음
    d.ev(ENTER, kst(8, 40))
    assert d.types() == [H.FIRST_ENTRY]


# ---------------------------------------------------------------- 휴식
def test_short_break_makes_closed_row_without_history() -> None:
    d = Day().ready()
    d.ev(OFF, kst(10, 30))
    d.ev(ON, kst(10, 40))
    (row,) = d.rows_of(BreakKind.CAMERA_OFF)
    assert (row.started_at, row.ended_at, row.minutes) == (kst(10, 30), kst(10, 40), 10)
    assert row.start is not None
    assert row.end is not None
    assert row.over_limit_seq is None
    assert d.types() == [H.FIRST_ENTRY, H.READY]


def test_break_row_is_created_only_when_class_time_passes() -> None:
    d = Day().ready()
    d.ev(OFF, kst(9, 57))
    assert d.rows == {}  # 수업 전 시간만
    d.to(kst(10, 0, 30))
    (row,) = d.rows_of(BreakKind.CAMERA_OFF)
    assert (row.started_at, row.minutes, row.ended_at) == (kst(9, 57), 1, None)


def test_break_over_limit_first_in_month_is_reference() -> None:
    d = Day().ready()
    d.ev(OFF, kst(10, 30))
    d.to(kst(10, 50))
    assert H.BREAK_OVER_LIMIT not in d.types()  # 제한과 같으면 아직 초과가 아님
    d.to(kst(10, 51))
    over = d.of(H.BREAK_OVER_LIMIT)
    (row,) = d.rows_of(BreakKind.CAMERA_OFF)
    assert (over.at, over.needs_check, over.break_id) == (kst(10, 50), False, row.id)
    assert row.over_limit_seq == 1
    d.to(kst(11, 0))
    assert d.types().count(H.BREAK_OVER_LIMIT) == 1


def test_break_over_limit_from_second_in_month_needs_check() -> None:
    d = Day(month_over_before=1).ready()
    d.ev(OFF, kst(10, 30))
    d.ev(ON, kst(10, 55))
    assert d.of(H.BREAK_OVER_LIMIT).needs_check
    (row,) = d.rows_of(BreakKind.CAMERA_OFF)
    assert (row.over_limit_seq, row.minutes) == (2, 25)


def test_break_over_lunch_counts_only_class_time() -> None:
    d = Day().ready()
    d.ev(OFF, kst(11, 40))
    d.ev(ON, kst(13, 0))
    (row,) = d.rows_of(BreakKind.CAMERA_OFF)
    assert row.minutes == 20  # 11:40~11:50 + 12:50~13:00
    assert H.BREAK_OVER_LIMIT not in d.types()


def test_daily_break_exceeded_once() -> None:
    d = Day().ready()
    for start in (10, 11, 13, 14):  # 15분씩 네 번 = 60분
        d.ev(OFF, kst(start, 0))
        d.ev(ON, kst(start, 15))
    d.ev(OFF, kst(15, 0))
    d.to(kst(15, 20))
    assert H.DAILY_BREAK_EXCEEDED not in d.types()  # 60 + 20 = 80 (같으면 아님)
    d.to(kst(15, 21))
    daily = d.of(H.DAILY_BREAK_EXCEEDED)
    current = d.rows_of(BreakKind.CAMERA_OFF)[-1]
    assert (daily.at, daily.needs_check, daily.break_id) == (kst(15, 20), True, current.id)
    d.ev(ON, kst(15, 25))
    d.ev(OFF, kst(16, 0))
    d.ev(ON, kst(16, 5))
    assert d.types().count(H.DAILY_BREAK_EXCEEDED) == 1


def test_daily_break_counts_reentry_treated_as_break() -> None:
    d = Day().ready()
    d.ev(EXIT, kst(10, 0))
    d.ev(ENTER, kst(11, 0))
    d.ev(ON, kst(11, 0, 1))
    (exit_row,) = d.rows_of(BreakKind.ZEP_EXIT)
    d.rows[exit_row.id] = dataclasses.replace(exit_row, counted_as_break=True)  # AT-12 확인 결과
    d.ev(OFF, kst(14, 0))
    d.to(kst(14, 21))  # 60 + 21 > 80
    assert H.DAILY_BREAK_EXCEEDED in d.types()


def test_due_is_next_limit() -> None:
    d = Day().ready()
    out = d.ev(OFF, kst(10, 30))
    assert out.due == kst(10, 50)  # 1회 제한에 닿는 시각
    out = d.to(kst(10, 51))
    assert out.due == kst(11, 50)  # 하루 총량(80분)에 닿는 시각 (점심 전)


# ---------------------------------------------------------------- 퇴장·재입실
def test_exit_and_reentry_during_class() -> None:
    d = Day().ready()
    d.ev(EXIT, kst(14, 0))
    d.ev(ENTER, kst(14, 30))
    (row,) = d.rows_of(BreakKind.ZEP_EXIT)
    assert (row.started_at, row.ended_at, row.minutes) == (kst(14, 0), kst(14, 30), 30)
    exit_, back = d.of(H.EXIT), d.of(H.REENTRY)
    assert (exit_.at, exit_.needs_check) == (kst(14, 0), False)
    assert (back.at, back.needs_check, back.break_id) == (kst(14, 30), True, row.id)
    assert d.p.online
    assert not d.p.camera_on
    assert d.p.ready_at == READY  # 다시 준비하지 않아도 그날 준비 시각은 그대로


def test_reentry_without_class_time_is_reference() -> None:
    d = Day().ready()
    d.ev(EXIT, kst(9, 57))
    d.ev(ENTER, kst(9, 59))
    assert d.rows_of(BreakKind.ZEP_EXIT) == []
    back = d.of(H.REENTRY)
    assert (back.needs_check, back.break_id) == (False, None)


def test_exit_closes_running_break() -> None:
    d = Day().ready()
    d.ev(OFF, kst(10, 30))
    d.ev(EXIT, kst(10, 40))
    (row,) = d.rows_of(BreakKind.CAMERA_OFF)
    assert (row.ended_at, row.minutes) == (kst(10, 40), 10)
    assert row.end is not None
    assert row.end.text == EXIT.value
    assert not d.p.online
    assert not d.p.camera_on


def test_exit_while_offline_keeps_first_exit_time() -> None:
    d = Day().ready()
    d.ev(EXIT, kst(14, 0))
    d.ev(EXIT, kst(14, 10))
    assert d.p.online_at == kst(14, 0)
    d.ev(ENTER, kst(14, 20))
    (row,) = d.rows_of(BreakKind.ZEP_EXIT)
    assert row.started_at == kst(14, 0)
    assert d.types().count(H.EXIT) == 2


def test_exit_after_checkout_deadline_has_no_history() -> None:
    d = Day().ready()
    d.ev(EXIT, kst(19, 51))
    assert H.EXIT not in d.types()


# ---------------------------------------------------------------- 수업 종료
def test_end_of_class_with_camera_on_is_normal() -> None:
    d = Day().ready()
    out = d.to(kst(18, 51))
    assert d.types() == [H.FIRST_ENTRY, H.READY]
    assert out.due == kst(0, 0, day=11)  # 카메라를 켠 채면 다음 날 0시에 준비를 본다


def test_end_of_class_offline_has_no_next_due() -> None:
    d = Day().ready()
    d.ev(EXIT, kst(18, 55))
    assert d.last is not None
    assert d.last.due is None


def test_due_before_end_is_end_even_with_camera_on() -> None:
    d = Day().ready()
    assert d.last is not None
    assert d.last.due == SCHEDULE.end


def test_end_of_class_with_camera_off_is_early_exit() -> None:
    d = Day().ready()
    d.ev(OFF, kst(18, 45))
    d.to(kst(19, 0))
    (row,) = d.rows_of(BreakKind.CAMERA_OFF)
    assert (row.ended_at, row.minutes) == (SCHEDULE.end, 5)
    early = d.of(H.EARLY_EXIT)
    assert (early.at, early.needs_check, early.break_id) == (SCHEDULE.end, True, row.id)


def test_end_of_class_offline_is_early_exit_with_exit_interval() -> None:
    d = Day().ready()
    d.ev(EXIT, kst(18, 0))
    d.ev(ENTER, kst(19, 0))  # 종료 뒤 이벤트가 먼저 종료 처리를 한다
    (row,) = d.rows_of(BreakKind.ZEP_EXIT)
    assert (row.ended_at, row.minutes) == (SCHEDULE.end, 50)
    assert d.of(H.EARLY_EXIT).break_id == row.id
    assert d.of(H.REENTRY).needs_check is False  # 구간은 종료 때 이미 닫혔다


def test_end_of_class_is_skipped_without_ready() -> None:
    d = Day()
    d.ev(ENTER, kst(10, 0))
    d.to(kst(19, 0))
    assert d.types() == [H.FIRST_ENTRY]


# ---------------------------------------------------------------- 순서·날짜
def test_event_not_after_last_is_ignored() -> None:
    d = Day().ready()
    out = d.ev(OFF, READY)
    assert out.ignored
    assert out.due is None
    assert d.p.camera_on


def test_camera_on_overnight_makes_midnight_ready() -> None:
    yesterday = kst(18, 0, day=9)
    presence = Presence(
        online=True, online_at=yesterday, camera_on=True, camera_at=yesterday, ready_at=yesterday
    )
    d = Day(presence)
    d.ev(OFF, kst(10, 30))
    assert d.p.ready_at == kst(0, 0)
    assert d.types() == [H.READY]  # 최초 입실은 그날 입장이 있어야
    ready = d.of(H.READY)
    assert (ready.at, ready.message) == (kst(0, 0), None)
    d.to(kst(10, 51))
    assert d.of(H.BREAK_OVER_LIMIT).at == kst(10, 50)


def test_midnight_tick_records_overnight_ready() -> None:
    yesterday = kst(18, 0, day=9)
    presence = Presence(
        online=True, online_at=yesterday, camera_on=True, camera_at=yesterday, ready_at=yesterday
    )
    d = Day(presence)
    out = d.to(kst(0, 0, 30))
    assert d.types() == [H.READY]
    assert d.p.ready_at == kst(0, 0)
    assert out.due == SCHEDULE.end
    d.to(kst(0, 1, 30))  # 한 번만
    assert d.types() == [H.READY]


def test_yesterday_ready_is_not_today() -> None:
    yesterday = kst(9, 55, day=9)
    presence = Presence(
        online=True,
        online_at=yesterday,
        camera_on=False,
        camera_at=kst(20, 0, day=9),
        ready_at=yesterday,
    )
    d = Day(presence)
    d.to(kst(10, 30))
    assert d.rows == {}  # 오늘 준비되지 않았으니 휴식이 아님
    d.ev(ON, kst(10, 40))
    assert d.p.ready_at == kst(10, 40)
    assert H.ZEP_LATE_ENTRY in d.types()


# ---------------------------------------------------------------- 감시 제외
def test_close_now_closes_running_break_at_now() -> None:
    d = Day().ready()
    d.ev(OFF, kst(10, 0))
    out = d._take(close_now(d.p, d.record(), kst(10, 25), SCHEDULE))
    (row,) = d.rows_of(BreakKind.CAMERA_OFF)
    assert (row.ended_at, row.end, row.minutes) == (kst(10, 25), None, 25)
    assert d.of(H.BREAK_OVER_LIMIT).at == kst(10, 20)  # 닫기 전까지의 시간 처리는 한다
    assert out.due is None


def test_close_now_closes_exit_interval() -> None:
    d = Day().ready()
    d.ev(EXIT, kst(10, 0))
    out = d._take(close_now(d.p, d.record(), kst(10, 5), SCHEDULE))
    (row,) = d.rows_of(BreakKind.ZEP_EXIT)
    assert (row.ended_at, row.minutes) == (kst(10, 5), 5)
    assert out.due is None


def test_close_now_after_end_only_runs_end_of_class() -> None:
    d = Day().ready()
    d.ev(OFF, kst(18, 45))
    out = d._take(close_now(d.p, d.record(), kst(19, 30), SCHEDULE))
    (row,) = d.rows_of(BreakKind.CAMERA_OFF)
    assert row.ended_at == SCHEDULE.end
    assert H.EARLY_EXIT in d.types()
    assert out.due is None


def test_close_now_without_open_interval_changes_nothing() -> None:
    d = Day().ready()
    out = close_now(d.p, d.record(), kst(11, 0), SCHEDULE)
    assert (out.breaks, out.histories, out.due) == ((), (), None)


def test_open_since() -> None:
    camera_off = Presence(
        online=True, online_at=READY, camera_on=False, camera_at=kst(10, 0), ready_at=READY
    )
    assert open_since(camera_off, BreakKind.CAMERA_OFF, SCHEDULE) == kst(10, 0)
    assert open_since(camera_off, BreakKind.ZEP_EXIT, SCHEDULE) is None
    gone = Presence(online=False, online_at=kst(11, 0), camera_at=kst(11, 0), ready_at=READY)
    assert open_since(gone, BreakKind.ZEP_EXIT, SCHEDULE) == kst(11, 0)
    assert open_since(gone, BreakKind.CAMERA_OFF, SCHEDULE) is None
    after_end = Presence(online=False, online_at=kst(19, 0), ready_at=READY)
    assert open_since(after_end, BreakKind.ZEP_EXIT, SCHEDULE) is None
    assert open_since(Presence(), BreakKind.CAMERA_OFF, SCHEDULE) is None
