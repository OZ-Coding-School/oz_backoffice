"""수강생 하루 ZEP 상태와 전이 (AT-9, decisions T35·T39·T40·T51)."""

import uuid
from datetime import date, datetime, timedelta

import pytest

from app.contexts.attendance.domain.enums import BreakKind, IssueType
from app.contexts.attendance.domain.schedule import DaySchedule
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.attendance.domain.state import (
    BreakRow,
    IssueDraft,
    Outcome,
    SlackRef,
    StudentDayState,
    ZepEvent,
    advance,
    apply_event,
    day_values,
    minutes,
    next_due,
    with_handled_break,
)
from app.contexts.attendance.domain.zep_log import ZepAction
from app.shared.time import KST

pytestmark = pytest.mark.unit

DAY = date(2026, 12, 10)  # 목요일, 기본 일정 10:00~18:50 · 점심 11:50~12:50
SCHEDULE = DaySchedule.of(AttendanceSettings(cohort_id=uuid.uuid4()), DAY)

ENTER, EXIT = ZepAction.ENTER, ZepAction.EXIT
ON, OFF = ZepAction.CAMERA_ON, ZepAction.CAMERA_OFF


def kst(hour: int, minute: int = 0, second: int = 0) -> datetime:
    return datetime(2026, 12, 10, hour, minute, second, tzinfo=KST)


def m(value: float) -> timedelta:
    return timedelta(minutes=value)


READY = datetime(2026, 12, 10, 9, 55, tzinfo=KST)


class Day:
    """이벤트·시간을 차례로 반영하며 결과를 모은다."""

    def __init__(self, state: StudentDayState | None = None) -> None:
        self.state = state or StudentDayState.fresh(DAY)
        self.rows: dict[uuid.UUID, BreakRow] = {}
        self.issues: list[IssueDraft] = []
        self.last: Outcome | None = None

    def _take(self, out: Outcome) -> Outcome:
        self.state = out.state
        self.rows.update({row.id: row for row in out.breaks})
        self.issues.extend(out.issues)
        self.last = out
        return out

    def ev(self, action: ZepAction, at: datetime) -> Outcome:
        message = SlackRef(ts=str(at.timestamp()), text=action.value)
        return self._take(apply_event(self.state, ZepEvent(action, at, message), SCHEDULE))

    def to(self, now: datetime) -> Outcome:
        return self._take(advance(self.state, now, SCHEDULE))

    def ready(self, at: datetime = READY) -> "Day":
        self.ev(ENTER, at - m(1))
        self.ev(ON, at)
        return self

    def types(self) -> list[IssueType]:
        return [i.type for i in self.issues]

    def rows_of(self, kind: BreakKind) -> list[BreakRow]:
        return sorted((r for r in self.rows.values() if r.kind is kind), key=lambda r: r.started_at)


def test_minutes_round_up() -> None:
    assert minutes(timedelta()) == 0
    assert minutes(timedelta(seconds=1)) == 1
    assert minutes(m(1)) == 1
    assert minutes(timedelta(seconds=61)) == 2


# ---------------------------------------------------------------- 입실
def test_ready_on_time_has_no_issue() -> None:
    d = Day().ready(kst(10, 10))  # 시작 + 유예 10분까지는 정상
    assert d.issues == []
    assert d.state.ready_at == kst(10, 10)
    assert d.state.zep_entered_at == kst(10, 9)
    assert d.last is not None
    assert d.last.due == SCHEDULE.end


def test_ready_after_grace_is_zep_late_entry() -> None:
    d = Day().ready(kst(10, 10, 1))
    assert d.types() == [IssueType.ZEP_LATE_ENTRY]


def test_ready_only_once_and_entry_without_camera_is_not_ready() -> None:
    d = Day()
    d.ev(ENTER, kst(9, 50))
    assert d.state.ready_at is None
    d.ev(OFF, kst(10, 30))  # 준비 전 카메라 OFF는 휴식이 아님
    assert d.state.open_break is None
    d.ev(ON, kst(10, 40))
    d.ev(OFF, kst(10, 45))
    d.ev(ON, kst(10, 50))
    assert d.state.ready_at == kst(10, 40)
    assert d.types() == [IssueType.ZEP_LATE_ENTRY]


def test_camera_on_without_enter_counts_as_entry() -> None:
    d = Day()
    d.ev(ON, kst(9, 59))
    assert d.state.zep_entered_at == kst(9, 59)
    assert d.state.online
    assert d.state.camera_on


def test_ready_after_end_is_not_late() -> None:
    d = Day().ready(kst(19, 0))
    assert d.issues == []


# ---------------------------------------------------------------- 휴식
def test_break_row_created_when_counted_time_appears() -> None:
    d = Day().ready()
    out = d.ev(OFF, kst(10, 30))
    assert out.breaks == ()
    assert out.due == kst(10, 30)  # 첫 구간 시각에 행을 만든다
    out = d.to(kst(10, 30, 30))
    (row,) = out.breaks
    assert row.kind is BreakKind.CAMERA_OFF
    assert row.started_at == kst(10, 30)
    assert row.ended_at is None
    assert row.minutes == 1
    assert out.due == kst(10, 50)  # 1회 제한 20분에 닿는 시각
    (row,) = d.to(kst(10, 40)).breaks  # 진행 중에는 분이 바뀔 때마다 다시 쓴다 (T52 ③)
    assert row.minutes == 10
    assert d.to(kst(10, 40)).breaks == ()  # 분이 그대로면 쓰지 않는다


def test_break_over_limit_only_when_longer_than_limit() -> None:
    d = Day().ready()
    d.ev(OFF, kst(10, 30))
    d.to(kst(10, 50))
    assert d.issues == []  # 딱 20분은 초과가 아님
    out = d.to(kst(10, 50, 1))
    (row,) = out.breaks
    assert row.over_limit_seq == 1
    assert d.issues == [IssueDraft(IssueType.BREAK_WARNING, row.id)]
    assert d.state.month_over_count == 1
    d.ev(ON, kst(11, 0))
    closed = d.rows[row.id]
    assert closed.ended_at == kst(11, 0)
    assert closed.minutes == 30
    assert closed.over_limit_seq == 1
    assert d.state.break_total == m(30)
    assert d.types() == [IssueType.BREAK_WARNING]  # 한 휴식에 한 번


def test_second_over_limit_in_month_requires_outing() -> None:
    d = Day(StudentDayState.fresh(DAY, month_over_count=1)).ready()
    d.ev(OFF, kst(14, 0))
    d.ev(ON, kst(14, 25))  # 이벤트 전에 시간 처리를 먼저 한다
    (row,) = d.rows.values()
    assert row.over_limit_seq == 2
    assert d.issues == [IssueDraft(IssueType.BREAK_OUTING_REQUIRED, row.id)]


def test_break_counts_only_class_time_without_lunch() -> None:
    d = Day().ready()
    d.ev(OFF, kst(11, 40))
    d.ev(ON, kst(13, 0))  # 11:40~11:50 + 12:50~13:00
    (row,) = d.rows.values()
    assert row.minutes == 20
    assert row.over_limit_seq is None
    assert d.issues == []


def test_break_outside_class_time_has_no_row() -> None:
    d = Day().ready(kst(9, 20))
    d.ev(OFF, kst(9, 30))
    d.ev(ON, kst(9, 59))
    d.ev(OFF, kst(12, 0))
    d.ev(ON, kst(12, 40))
    assert d.rows == {}
    assert d.issues == []
    assert d.state.break_total == timedelta()


def test_daily_break_exceeded_once() -> None:
    d = Day().ready()  # 하루 총량 80분 (7시간 50분 → 8시간)
    d.state = with_handled_break(d.state, m(70))
    d.ev(OFF, kst(14, 0))
    d.to(kst(14, 10))
    assert d.issues == []  # 딱 80분은 초과가 아님
    d.ev(ON, kst(14, 11))
    (row,) = d.rows.values()
    assert row.over_daily
    assert d.issues == [IssueDraft(IssueType.DAILY_BREAK_EXCEEDED, row.id)]
    d.ev(OFF, kst(15, 0))
    d.ev(ON, kst(15, 5))
    assert d.types() == [IssueType.DAILY_BREAK_EXCEEDED]


def test_daily_due_uses_closed_breaks_and_handled_time() -> None:
    d = Day().ready()
    d.ev(OFF, kst(10, 30))
    d.ev(ON, kst(10, 45))  # 닫힌 휴식 15분
    d.state = with_handled_break(d.state, m(60))
    out = d.ev(OFF, kst(14, 0))
    assert out.due == kst(14, 0)  # 첫 구간 시각(행 만들기)이 가장 이르다
    out = d.to(kst(14, 0, 1))
    assert out.due == kst(14, 5)  # 80 − 15 − 60 = 5분 뒤 하루 총량에 닿음


def test_late_ready_allowance_counts_from_ready() -> None:
    d = Day().ready(kst(10, 30))  # 10:30부터 남은 7시간 20분 → 7시간
    values = day_values(d.state, SCHEDULE, kst(10, 30))
    assert values.daily_break_allowance_minutes == 70
    assert values.zep_camera_on_at == kst(10, 30)
    assert values.zep_first_entry_at == kst(10, 29)


def test_day_values_include_open_break() -> None:
    d = Day().ready()
    assert (
        day_values(StudentDayState.fresh(DAY), SCHEDULE, kst(9)).daily_break_allowance_minutes
        is None
    )
    d.ev(OFF, kst(10, 0))
    d.ev(ON, kst(10, 5))
    d.ev(OFF, kst(11, 0))
    values = day_values(d.state, SCHEDULE, kst(11, 2, 30))
    assert values.break_minutes == 8  # 5분 + 2분 30초 올림
    assert values.daily_break_allowance_minutes == 80


# ---------------------------------------------------------------- ZEP 퇴실
def test_exit_splits_break_and_reentry_starts_new_break() -> None:
    d = Day().ready()
    d.ev(OFF, kst(14, 0))
    d.ev(EXIT, kst(14, 10))
    d.ev(ENTER, kst(14, 30))  # 다시 들어왔을 때 카메라는 꺼져 있음
    d.ev(ON, kst(14, 40))
    first, second = d.rows_of(BreakKind.CAMERA_OFF)
    (gap,) = d.rows_of(BreakKind.ZEP_EXIT)
    assert (first.started_at, first.ended_at, first.minutes) == (kst(14, 0), kst(14, 10), 10)
    assert (gap.started_at, gap.ended_at, gap.minutes) == (kst(14, 10), kst(14, 30), 20)
    assert (second.started_at, second.ended_at, second.minutes) == (kst(14, 30), kst(14, 40), 10)
    assert d.issues == [IssueDraft(IssueType.ZEP_REENTRY, gap.id)]
    assert d.state.break_total == m(20)  # 퇴실 구간은 휴식에 넣지 않음


def test_limit_applies_per_break_after_split() -> None:
    d = Day().ready()
    d.ev(OFF, kst(14, 0))
    d.ev(EXIT, kst(14, 15))
    d.ev(ENTER, kst(14, 20))
    d.ev(ON, kst(14, 35))  # 15분 + 15분: 각각 20분 이하
    assert IssueType.BREAK_WARNING not in d.types()


def test_exit_during_lunch_has_no_row_or_issue() -> None:
    d = Day().ready()
    d.ev(EXIT, kst(12, 0))
    d.ev(ENTER, kst(12, 40))
    d.ev(ON, kst(12, 41))
    assert d.rows == {}
    assert d.issues == []


def test_exit_before_ready_is_not_tracked() -> None:
    d = Day()
    d.ev(ENTER, kst(9, 0))
    d.ev(EXIT, kst(10, 20))
    assert d.state.open_exit is None
    d.ev(ENTER, kst(10, 30))
    assert d.issues == []


def test_exit_row_appears_when_class_time_starts() -> None:
    d = Day().ready(kst(9, 30))
    out = d.ev(EXIT, kst(9, 40))
    assert out.due == kst(10, 0)
    (row,) = d.to(kst(10, 1)).breaks
    assert row.kind is BreakKind.ZEP_EXIT
    assert row.ended_at is None
    assert row.minutes == 1


# ---------------------------------------------------------------- 수업 종료
def test_end_of_class_online_with_camera_is_fine() -> None:
    d = Day().ready()
    out = d.to(kst(18, 51))
    assert d.issues == []
    assert d.state.ended
    assert out.due is None


def test_end_with_camera_off_is_early_exit_from_that_break() -> None:
    d = Day().ready()
    d.ev(OFF, kst(18, 40))
    d.to(kst(19, 0))
    (row,) = d.rows.values()
    assert row.ended_at == SCHEDULE.end
    assert row.minutes == 10
    assert d.issues == [IssueDraft(IssueType.EARLY_EXIT, row.id)]
    assert d.state.open_break is None
    assert d.state.ended


def test_end_after_exit_is_early_exit_from_exit_interval() -> None:
    d = Day().ready()
    d.ev(EXIT, kst(18, 0))
    d.ev(ENTER, kst(19, 0))  # 종료 뒤 재입장은 재입실이 아님
    (gap,) = d.rows.values()
    assert gap.kind is BreakKind.ZEP_EXIT
    assert gap.ended_at == SCHEDULE.end
    assert gap.minutes == 50
    assert d.issues == [IssueDraft(IssueType.EARLY_EXIT, gap.id)]


def test_end_without_ready_has_no_issue() -> None:
    d = Day()
    d.ev(ENTER, kst(10, 0))
    assert d.last is not None
    assert d.last.due is None
    d.to(kst(19, 0))
    assert d.issues == []


def test_events_after_end_do_not_open_intervals() -> None:
    d = Day().ready()
    d.ev(OFF, kst(19, 0))
    d.ev(EXIT, kst(19, 5))
    assert d.state.open_break is None
    assert d.state.open_exit is None
    assert d.issues == []
    assert d.rows == {}


# ---------------------------------------------------------------- 상태를 모를 때·순서
def unknown(**values: object) -> StudentDayState:
    base: dict[str, object] = {
        "zep_entered_at": None,
        "ready_at": None,
        "break_total": timedelta(),
        "handled_break": timedelta(),
        "month_over_count": 0,
        "daily_exceeded": False,
    }
    return StudentDayState.unknown(DAY, **{**base, **values})  # type: ignore[arg-type]  # 테스트용 키워드


def test_unknown_state_does_not_judge_late_entry() -> None:
    d = Day(unknown())
    assert advance(d.state, kst(15), SCHEDULE).breaks == ()
    assert next_due(d.state, SCHEDULE) is None
    d.ev(ON, kst(11, 0))
    assert d.issues == []
    assert d.state.known
    assert d.state.ready_at == kst(11, 0)


def test_unknown_state_keeps_totals() -> None:
    d = Day(unknown(ready_at=kst(10), break_total=m(30), month_over_count=1))
    d.ev(OFF, kst(14, 0))
    d.to(kst(14, 21))
    assert d.types() == [IssueType.BREAK_OUTING_REQUIRED]


def test_unknown_state_first_event_after_end_is_ended() -> None:
    d = Day(unknown(ready_at=kst(10)))
    d.ev(EXIT, kst(19, 0))
    assert d.state.ended
    assert d.issues == []


def test_out_of_order_event_is_ignored() -> None:
    d = Day().ready()
    before = d.state
    out = d.ev(OFF, kst(9, 55))  # 마지막 이벤트와 같은 시각
    assert out.ignored
    assert out.state == before
    assert d.ev(OFF, kst(9, 50)).ignored
