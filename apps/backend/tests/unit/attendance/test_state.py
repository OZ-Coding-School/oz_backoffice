"""수강생 하루 상태와 전이 (AT-5b, decisions T20·T28·T34, 계획 §4.1·§4.2).

기본 설정: 입실 10:10 + 유예 10분(감시 구간 10:20~18:40), 점심 11:50~12:50, 회당 20분,
하루 60분, 행정 처리 기준 총량, 재입실 대기 10분.
"""

import dataclasses
import uuid
from datetime import date, datetime, timedelta
from typing import Any

import pytest

from app.contexts.attendance.domain.enums import (
    AdminBasis,
    LogCategory,
    LogStatus,
    ZepEventType,
)
from app.contexts.attendance.domain.schedule import DaySchedule
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.attendance.domain.state import (
    Alert,
    Outcome,
    SlackRef,
    StudentDayState,
    ZepEvent,
    advance,
    apply_event,
)
from app.contexts.attendance.domain.zep_log import ZepAction
from app.shared.time import KST

pytestmark = pytest.mark.unit

DAY = date(2026, 12, 10)
ENTER, EXIT, ON, OFF = ZepAction.ENTER, ZepAction.EXIT, ZepAction.CAMERA_ON, ZepAction.CAMERA_OFF
C = LogCategory


def kst(hour: int, minute: int = 0, second: int = 0) -> datetime:
    return datetime(2026, 12, 10, hour, minute, second, tzinfo=KST)


def m(minutes: float) -> timedelta:
    return timedelta(minutes=minutes)


def _fields(obj: Any) -> dict[str, Any]:
    return {f.name: getattr(obj, f.name) for f in dataclasses.fields(obj)}


class Sim:
    """상태를 이어 가며 행을 메모리에 적용한다 (AT-6이 저장할 모양)."""

    def __init__(
        self,
        state: StudentDayState | None = None,
        **settings: Any,
    ) -> None:
        self.state = state or StudentDayState.fresh(DAY)
        attendance = AttendanceSettings(cohort_id=uuid.uuid4(), **settings)
        self.schedule = DaySchedule.of(attendance, DAY)
        self.basis = attendance.admin_basis
        self.rows: dict[uuid.UUID, dict[str, Any]] = {}
        self.alerts: list[Alert] = []

    def ev(self, action: ZepAction, at: datetime) -> Outcome:
        ref = SlackRef(ts=str(at.timestamp()), text=f"{action} {at:%H:%M:%S}")
        return self._take(
            apply_event(self.state, ZepEvent(action, at, ref), self.schedule, self.basis)
        )

    def tick(self, at: datetime) -> Outcome:
        return self._take(advance(self.state, at, self.schedule, self.basis))

    def _take(self, out: Outcome) -> Outcome:
        self.state = out.state
        for draft in out.created:
            assert draft.id not in self.rows
            self.rows[draft.id] = _fields(draft)
        for patch in out.patches:
            row = self.rows[patch.id]
            for key, value in _fields(patch).items():
                if key != "id" and value is not None:
                    row[key] = value
        self.alerts.extend(out.alerts)
        return out

    def cats(self) -> list[LogCategory]:
        return [r["category"] for r in self.rows.values()]

    def one(self, category: LogCategory) -> dict[str, Any]:
        rows = [r for r in self.rows.values() if r["category"] is category]
        assert len(rows) == 1, self.cats()
        return rows[0]

    def alerted(self) -> list[LogCategory]:
        return [a.category for a in self.alerts]


# ── 입실 ───────────────────────────────────────────────


def test_normal_day_has_no_alerts() -> None:
    sim = Sim()
    assert sim.tick(kst(9)).due == kst(10, 20)  # 미입실 판정 시각
    sim.ev(ENTER, kst(10))
    out = sim.ev(ON, kst(10, 5))  # 감시 구간 전에 켰으므로 휴식 아님
    assert out.due is None
    sim.ev(EXIT, kst(18, 45))
    assert sim.cats() == [C.NORMAL_ENTRY, C.NORMAL_EXIT]
    assert sim.alerts == []
    entry = sim.one(C.NORMAL_ENTRY)
    assert entry["event_type"] is ZepEventType.ATTENDANCE
    assert entry["started_at"] == kst(10)
    assert entry["start"].text.startswith("ENTER")
    assert entry["ended_at"] is None


@pytest.mark.parametrize(
    ("at", "category"),
    [(kst(10, 20), C.NORMAL_ENTRY), (kst(10, 20, 1), C.LATE_ENTRY)],
)
def test_entry_grace_boundary(at: datetime, category: LogCategory) -> None:
    sim = Sim()
    sim.ev(ENTER, at)
    assert C.NO_ENTRY not in sim.cats()
    assert sim.one(category)["started_at"] == at
    assert sim.alerted() == ([] if category is C.NORMAL_ENTRY else [C.LATE_ENTRY])


def test_camera_on_counts_as_entry_only_after_entry_time() -> None:
    sim = Sim()
    sim.ev(ON, kst(10, 9))  # 입실 시간(10:10) 전 카메라 ON은 입실이 아님
    assert sim.rows == {}
    sim.ev(OFF, kst(10, 9, 30))
    sim.ev(ON, kst(10, 12))
    assert sim.one(C.NORMAL_ENTRY)["started_at"] == kst(10, 12)
    assert sim.cats() == [C.NORMAL_ENTRY]  # 들어온 뒤 바로 켰으니 휴식 없음


def test_no_entry_then_late_entry() -> None:
    sim = Sim()
    assert sim.tick(kst(10, 20)).created == ()  # 유예 끝과 같은 시각은 아직
    out = sim.tick(kst(10, 21))
    assert [d.category for d in out.created] == [C.NO_ENTRY]
    assert out.due is None
    no_entry = sim.one(C.NO_ENTRY)
    assert (no_entry["started_at"], no_entry["start"], no_entry["status"]) == (
        kst(10, 20),
        None,
        LogStatus.CHECK_REQUIRED,
    )
    assert sim.tick(kst(10, 30)).created == ()  # 한 번만
    sim.ev(ENTER, kst(10, 40))
    assert no_entry["ended_at"] == kst(10, 40)
    assert no_entry["end"].text.startswith("ENTER")
    assert sim.one(C.LATE_ENTRY)["started_at"] == kst(10, 40)
    assert sim.alerted() == [C.NO_ENTRY, C.LATE_ENTRY]


def test_entry_before_no_entry_tick_records_late_entry_only() -> None:
    sim = Sim()
    sim.ev(ENTER, kst(10, 40))  # 미입실 1분 작업보다 입실이 먼저 옴
    assert sim.cats() == [C.LATE_ENTRY, C.NORMAL_BREAK]
    assert sim.alerted() == [C.LATE_ENTRY]


def test_signals_before_entry_do_nothing() -> None:
    sim = Sim()
    sim.ev(OFF, kst(10, 30))
    sim.ev(EXIT, kst(10, 31))
    assert sim.cats() == [C.NO_ENTRY]  # 미입실만 (휴식·퇴실 없음)
    assert sim.state.open_break is None
    assert sim.state.pending_exit is None


# ── 휴식 ───────────────────────────────────────────────


def entered(**settings: Any) -> Sim:
    sim = Sim(**settings)
    sim.ev(ENTER, kst(10))
    sim.ev(ON, kst(10, 1))
    return sim


def test_break_within_limit() -> None:
    sim = entered()
    out = sim.ev(OFF, kst(11))
    assert out.due == kst(11, 20)  # 회당 20분에 닿는 시각
    row = sim.one(C.NORMAL_BREAK)
    assert (row["event_type"], row["ongoing"], row["break_minutes"]) == (
        ZepEventType.CAMERA,
        True,
        0,
    )
    assert row["start"].text.startswith("CAMERA_OFF")
    sim.tick(kst(11, 10))
    assert row["break_minutes"] == 10  # 진행 중이면 그때까지
    out = sim.ev(ON, kst(11, 15))
    assert out.due is None
    assert (row["ended_at"], row["ongoing"], row["break_minutes"], row["daily_break_minutes"]) == (
        kst(11, 15),
        False,
        15,
        15,
    )
    assert row["end"].text.startswith("CAMERA_ON")
    assert sim.state.daily_break == m(15)
    assert sim.alerts == []


@pytest.mark.parametrize(
    ("basis", "status"),
    [
        (AdminBasis.DAILY_TOTAL, LogStatus.CHECK_REQUIRED),
        (AdminBasis.PER_BREAK, LogStatus.ACTION_REQUIRED),
    ],
)
def test_break_over_limit_by_tick(basis: AdminBasis, status: LogStatus) -> None:
    sim = entered(admin_basis=basis)
    sim.ev(OFF, kst(11))
    sim.tick(kst(11, 20))  # 제한과 같으면 아직 정상
    row = sim.one(C.NORMAL_BREAK)
    assert sim.alerts == []
    out = sim.tick(kst(11, 21))
    assert (row["category"], row["status"], row["break_minutes"]) == (
        C.BREAK_OVER_LIMIT,
        status,
        21,
    )
    assert out.alerts == (Alert(row["id"], C.BREAK_OVER_LIMIT, status),)
    assert out.due == kst(13)  # 다음은 하루 총량(60분, 점심 제외)에 닿는 시각
    assert sim.tick(kst(11, 22)).alerts == ()  # 구분마다 한 번
    sim.ev(ON, kst(11, 30))
    assert (row["category"], row["break_minutes"], row["ongoing"]) == (
        C.BREAK_OVER_LIMIT,
        30,
        False,
    )
    assert sim.alerted() == [C.BREAK_OVER_LIMIT]


def test_break_over_found_at_camera_on_without_tick() -> None:
    sim = entered()
    sim.ev(OFF, kst(11))
    out = sim.ev(ON, kst(11, 20, 1))
    row = sim.one(C.BREAK_OVER_LIMIT)
    assert (row["break_minutes"], row["ended_at"]) == (21, kst(11, 20, 1))
    assert [a.category for a in out.alerts] == [C.BREAK_OVER_LIMIT]


def test_daily_total_then_per_break_alerts_once_each() -> None:
    sim = entered()
    sim.ev(OFF, kst(10, 30))
    sim.ev(ON, kst(10, 45))  # 15분
    sim.ev(OFF, kst(11))
    sim.ev(ON, kst(11, 15))  # 15분 (누계 30)
    sim.ev(OFF, kst(13))
    sim.ev(ON, kst(13, 15))  # 15분 (누계 45)
    sim.ev(OFF, kst(14))
    out = sim.tick(kst(14, 16))  # 누계 61분 > 60
    rows = [r for r in sim.rows.values() if r["started_at"] == kst(14)]
    row = rows[0]
    assert (row["category"], row["status"], row["daily_break_minutes"]) == (
        C.DAILY_BREAK_OVER_LIMIT,
        LogStatus.ACTION_REQUIRED,
        61,
    )
    assert [a.category for a in out.alerts] == [C.DAILY_BREAK_OVER_LIMIT]
    out = sim.tick(kst(14, 21))  # 회당 20분도 넘음: 구분은 그대로, 회당 초과도 한 번 알림
    assert row["category"] is C.DAILY_BREAK_OVER_LIMIT
    assert [a.category for a in out.alerts] == [C.BREAK_OVER_LIMIT]
    assert sim.alerted() == [C.DAILY_BREAK_OVER_LIMIT, C.BREAK_OVER_LIMIT]


def test_both_limits_at_once_alert_with_heavier_category() -> None:
    sim = entered(break_limit_minutes=20, daily_break_limit_minutes=20)
    sim.ev(OFF, kst(11))
    out = sim.tick(kst(11, 21))
    assert [(a.category, a.status) for a in out.alerts] == [
        (C.DAILY_BREAK_OVER_LIMIT, LogStatus.ACTION_REQUIRED)
    ]


def test_break_after_daily_total_exceeded_starts_over() -> None:
    sim = Sim(StudentDayState.unknown(DAY, m(61)))
    sim.ev(ON, kst(10, 30))  # 첫 이벤트는 상태만
    out = sim.ev(OFF, kst(11))
    assert [d.category for d in out.created] == [C.DAILY_BREAK_OVER_LIMIT]
    assert [a.category for a in out.alerts] == [C.DAILY_BREAK_OVER_LIMIT]


def test_daily_limit_exactly_reached_is_not_over() -> None:
    sim = Sim(StudentDayState.unknown(DAY, m(50)))
    sim.ev(ON, kst(10, 30))
    sim.ev(OFF, kst(11))
    assert sim.ev(ON, kst(11, 10)).alerts == ()
    assert sim.one(C.NORMAL_BREAK)["daily_break_minutes"] == 60


def test_break_pauses_over_lunch() -> None:
    sim = entered()
    sim.ev(OFF, kst(11, 40))
    out = sim.tick(kst(12, 30))
    row = sim.one(C.NORMAL_BREAK)
    assert row["break_minutes"] == 10
    assert out.due == kst(13)  # 점심 뒤 10분 더 쌓이면 20분
    sim.ev(ON, kst(13))
    assert (row["break_minutes"], row["category"]) == (20, C.NORMAL_BREAK)


def test_off_only_during_lunch_is_not_a_break() -> None:
    sim = entered()
    out = sim.ev(OFF, kst(12))
    assert out.due == kst(12, 50)  # 구간에 다시 들어오는 시각
    assert out.created == ()
    sim.ev(ON, kst(12, 40))
    assert sim.cats() == [C.NORMAL_ENTRY]
    assert sim.state.daily_break == timedelta()


def test_camera_off_from_entry_counts_from_window_start() -> None:
    sim = Sim()
    out = sim.ev(ENTER, kst(10))  # 들어와서 아직 켜지 않음
    assert out.due == kst(10, 20)
    sim.tick(kst(10, 20))
    row = sim.one(C.NORMAL_BREAK)
    assert (row["started_at"], row["break_minutes"]) == (kst(10), 0)
    assert row["start"].text.startswith("ENTER")
    sim.ev(ON, kst(10, 30))
    assert row["break_minutes"] == 10


def test_turned_on_before_window_is_not_a_break() -> None:
    sim = Sim()
    sim.ev(ENTER, kst(10))
    sim.ev(ON, kst(10, 15))
    assert sim.cats() == [C.NORMAL_ENTRY]


def test_break_closes_at_exit_time() -> None:
    sim = entered()
    sim.ev(OFF, kst(18, 30))
    out = sim.tick(kst(18, 40))
    row = sim.one(C.NORMAL_BREAK)
    assert (row["ended_at"], row["ongoing"], row["break_minutes"], row["end"]) == (
        kst(18, 40),
        False,
        10,
        None,
    )
    assert out.due is None
    sim.ev(ON, kst(18, 50))
    assert row["ended_at"] == kst(18, 40)


def test_camera_on_after_exit_time_closes_at_exit_time() -> None:
    sim = entered()
    sim.ev(OFF, kst(18, 30))
    sim.ev(ON, kst(18, 50))  # 1분 작업보다 먼저 와도 같다
    row = sim.one(C.NORMAL_BREAK)
    assert (row["ended_at"], row["break_minutes"], row["end"]) == (kst(18, 40), 10, None)


def test_off_after_exit_time_is_not_a_break() -> None:
    sim = entered()
    out = sim.ev(OFF, kst(18, 50))
    assert out.due is None
    assert sim.cats() == [C.NORMAL_ENTRY]


# ── 퇴실 ───────────────────────────────────────────────


@pytest.mark.parametrize("at", [kst(18, 40), kst(19)])
def test_normal_exit_once_a_day(at: datetime) -> None:
    sim = entered()
    sim.ev(EXIT, at)
    sim.ev(ENTER, at + m(5))
    sim.ev(EXIT, at + m(10))
    assert sim.one(C.NORMAL_EXIT)["started_at"] == at
    assert sim.one(C.NORMAL_EXIT)["start"].text.startswith("EXIT")


def test_early_exit_back_within_wait_is_not_recorded() -> None:
    sim = entered()
    out = sim.ev(EXIT, kst(14))
    assert out.due == kst(14, 10)
    sim.ev(ENTER, kst(14, 10))  # 대기 끝과 같은 시각은 돌아온 것
    sim.ev(ON, kst(14, 12))
    assert C.EARLY_EXIT not in sim.cats()
    assert sim.one(C.NORMAL_BREAK)["break_minutes"] == 12  # 나가 있던 시간도 휴식


def test_early_exit_confirmed_by_tick_then_back() -> None:
    sim = entered()
    sim.ev(EXIT, kst(14))
    assert sim.tick(kst(14, 10)).created == ()
    out = sim.tick(kst(14, 11))
    assert [d.category for d in out.created] == [C.EARLY_EXIT]
    row = sim.one(C.EARLY_EXIT)
    assert (row["started_at"], row["ongoing"], row["status"]) == (
        kst(14),
        True,
        LogStatus.CHECK_REQUIRED,
    )
    assert row["start"].text.startswith("EXIT")
    sim.ev(ENTER, kst(14, 30))
    assert (row["ended_at"], row["ongoing"]) == (kst(14, 30), False)
    assert row["end"].text.startswith("ENTER")
    assert C.EARLY_EXIT in sim.alerted()


def test_early_exit_found_by_late_event() -> None:
    sim = entered()
    sim.ev(EXIT, kst(14))
    sim.ev(ENTER, kst(14, 30))
    row = sim.one(C.EARLY_EXIT)
    assert (row["ended_at"], row["ongoing"]) == (kst(14, 30), False)


def test_camera_on_also_ends_early_exit() -> None:
    sim = entered()
    sim.ev(EXIT, kst(14))
    sim.tick(kst(14, 11))
    sim.ev(ON, kst(14, 20))
    assert sim.one(C.EARLY_EXIT)["ended_at"] == kst(14, 20)


def test_leaving_for_lunch_is_not_early_exit() -> None:
    sim = entered()
    out = sim.ev(EXIT, kst(11, 45))
    assert out.due == kst(12, 55)  # 재입실 대기 끝 (회당 20분은 13:05)
    assert sim.state.pending_exit is not None
    assert sim.state.pending_exit.deadline == kst(12, 55)
    sim.tick(kst(12, 30))
    sim.ev(ENTER, kst(12, 54))
    assert C.EARLY_EXIT not in sim.cats()


def test_exit_just_before_exit_time_is_early_exit() -> None:
    sim = entered()
    sim.ev(EXIT, kst(18, 39))
    out = sim.tick(kst(18, 49))
    assert out.created == ()
    assert out.due == kst(18, 49)
    sim.tick(kst(18, 50))
    assert sim.one(C.EARLY_EXIT)["started_at"] == kst(18, 39)


# ── 순서·상태를 모를 때 ─────────────────────────────────


def test_old_or_same_time_event_is_ignored() -> None:
    sim = entered()
    before = sim.state
    out = sim.ev(OFF, kst(10, 1))  # 마지막 이벤트(ON 10:01)와 같은 시각
    assert out.ignored
    assert out.state is before
    assert sim.ev(EXIT, kst(9)).ignored


def test_unknown_state_waits_for_first_event() -> None:
    sim = Sim(StudentDayState.unknown(DAY, m(10)))
    assert sim.tick(kst(10, 30)).created == ()  # 미입실 판정 없음
    assert sim.tick(kst(10, 30)).due is None
    out = sim.ev(OFF, kst(11))  # 첫 이벤트는 상태만 (휴식 시작도 판정하지 않음)
    assert (out.created, out.due, out.state.known) == ((), None, True)
    sim.ev(ON, kst(11, 30))
    assert sim.rows == {}
    sim.ev(OFF, kst(13))
    sim.ev(ON, kst(13, 10))
    row = sim.one(C.NORMAL_BREAK)
    assert row["daily_break_minutes"] == 20  # 다시 읽은 누계 10분 + 10분
    sim.ev(ENTER, kst(13, 20))
    assert C.LATE_ENTRY not in sim.cats()  # 입실 판정도 하지 않음


def test_fresh_state_due_is_no_entry_time() -> None:
    sim = Sim()
    assert sim.tick(kst(8)).due == kst(10, 20)
