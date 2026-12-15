"""ZEP 이벤트 수신 서비스 (AT-10, decisions T17·T18·T52)."""

import uuid
from collections.abc import Sequence
from contextlib import AbstractAsyncContextManager, nullcontext
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

import pytest
from fakeredis import FakeAsyncRedis

from app.contexts.attendance.application.roster import RosterLink, RosterStudent
from app.contexts.attendance.application.zep_ingest import (
    IngestOutcome,
    ZepIngestService,
)
from app.contexts.attendance.domain.enums import AttendanceStatus, BreakKind, IssueType
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.attendance.domain.state import (
    BreakRow,
    DayValues,
    IssueDraft,
    OpenInterval,
    SlackRef,
    StudentDayState,
)
from app.contexts.attendance.domain.zep_ingest import (
    StoredState,
    ZepDaySnapshot,
    initial_state,
    starts_fresh,
)
from app.contexts.attendance.infrastructure.zep_state import (
    DUE_KEY,
    RedisZepStateStore,
    dump_state,
    load_state,
)
from app.shared.errors import ServiceUnavailableError
from app.shared.time import KST

pytestmark = pytest.mark.unit

DAY = date(2026, 12, 10)  # 목요일
CHANNEL = "CZEPLOG"
COHORT = uuid.uuid4()
OTHER = uuid.uuid4()
KIM = uuid.uuid4()
ACTIVATED = datetime(2026, 12, 1, 9, tzinfo=KST)


def kst(hour: int, minute: int = 0, day: date = DAY) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=KST)


def ts(at: datetime) -> str:
    return f"{at.timestamp():.6f}"


def on(nickname: str = "OZ_01_김오즈") -> str:
    return f":camera: *{nickname}* 님의 카메라가 on 되었습니다"


def enter(nickname: str = "OZ_01_김오즈") -> str:
    return f":door: *{nickname}* 님이 교실에 접속했습니다"


def settings(cohort_id: uuid.UUID = COHORT, **values: object) -> AttendanceSettings:
    base: dict[str, object] = {
        "status": AttendanceStatus.RUNNING,
        "monitoring_enabled": True,
        "activated_at": ACTIVATED,
        "zep_log_channel_id": CHANNEL,
    }
    return AttendanceSettings(cohort_id=cohort_id, **(base | values))  # type: ignore[arg-type]  # 테스트용 키워드


def student(
    student_id: uuid.UUID = KIM,
    nickname: str | None = "OZ_01_김오즈",
    *,
    status: str = "ENROLLED",
    paused: bool = False,
) -> RosterStudent:
    link = RosterLink(
        zep_nickname=nickname,
        paused_from=DAY if paused else None,
        paused_until=DAY if paused else None,
    )
    return RosterStudent(student_id, "김오즈", status, link)


@dataclass
class FakeSettings:
    items: list[AttendanceSettings] = field(default_factory=lambda: [settings()])

    async def list_running_by_channel(self, channel_id: str) -> list[AttendanceSettings]:
        return [s for s in self.items if s.zep_log_channel_id == channel_id]


@dataclass
class FakeDirectory:
    rosters: dict[uuid.UUID, list[RosterStudent]] = field(
        default_factory=lambda: {COHORT: [student()]}
    )
    holidays: set[date] = field(default_factory=set)

    async def roster(self, cohort_id: uuid.UUID) -> list[RosterStudent]:
        return self.rosters.get(cohort_id, [])

    async def public_holidays(self, start: date, end: date) -> set[date]:
        return self.holidays


@dataclass
class Saved:
    cohort_id: uuid.UUID
    student_id: uuid.UUID
    day: date
    values: DayValues
    breaks: tuple[BreakRow, ...]
    issues: tuple[IssueDraft, ...]


@dataclass
class FakeRecords:
    snapshot: ZepDaySnapshot = field(default_factory=ZepDaySnapshot)
    after_close: ZepDaySnapshot | None = None
    open_rows: int = 0
    closed: int = 0
    saved: list[Saved] = field(default_factory=list)

    async def zep_snapshot(self, student_id: uuid.UUID, day: date) -> ZepDaySnapshot:
        return self.snapshot

    async def close_open_intervals(self, student_id: uuid.UUID, day: date) -> int:
        self.closed += self.open_rows
        closed, self.open_rows = self.open_rows, 0
        if closed and self.after_close is not None:
            self.snapshot = self.after_close
        return closed

    async def save_zep(
        self,
        cohort_id: uuid.UUID,
        student_id: uuid.UUID,
        day: date,
        *,
        values: DayValues,
        breaks: Sequence[BreakRow],
        issues: Sequence[IssueDraft],
    ) -> None:
        self.saved.append(Saved(cohort_id, student_id, day, values, tuple(breaks), tuple(issues)))


@dataclass
class FakeStates:
    items: dict[tuple[uuid.UUID, uuid.UUID], StoredState] = field(default_factory=dict)
    dues: dict[tuple[uuid.UUID, uuid.UUID], datetime | None] = field(default_factory=dict)

    async def load(self, cohort_id: uuid.UUID, student_id: uuid.UUID) -> StoredState | None:
        return self.items.get((cohort_id, student_id))

    async def store(
        self,
        cohort_id: uuid.UUID,
        student_id: uuid.UUID,
        stored: StoredState,
        due: datetime | None,
    ) -> None:
        self.items[(cohort_id, student_id)] = stored
        self.dues[(cohort_id, student_id)] = due

    def lock(
        self, cohort_id: uuid.UUID, student_id: uuid.UUID
    ) -> AbstractAsyncContextManager[None]:
        return nullcontext()


class FakeUow:
    async def __aenter__(self) -> "FakeUow":
        return self

    async def __aexit__(self, *args: object) -> None: ...


@dataclass
class Env:
    settings: FakeSettings = field(default_factory=FakeSettings)
    directory: FakeDirectory = field(default_factory=FakeDirectory)
    records: FakeRecords = field(default_factory=FakeRecords)
    states: FakeStates = field(default_factory=FakeStates)

    @property
    def service(self) -> ZepIngestService:
        return ZepIngestService(
            settings=self.settings,
            directory=self.directory,
            records=self.records,
            states=self.states,
            uow=FakeUow(),  # type: ignore[arg-type]  # 트랜잭션 없는 가짜
        )

    async def send(self, text: str, at: datetime, channel: str = CHANNEL) -> IngestOutcome:
        result = await self.service.receive(channel_id=channel, ts=ts(at), text=text)
        return result.outcome


# ---------------------------------------------------------------- 상태 시작 규칙
def test_starts_fresh_only_when_activated_before_day_and_no_zep() -> None:
    empty = ZepDaySnapshot()
    assert starts_fresh(kst(23, 59, date(2026, 12, 9)), DAY, empty)
    assert not starts_fresh(kst(0, 0), DAY, empty)  # 그날 0시에 켬
    assert not starts_fresh(None, DAY, empty)
    assert not starts_fresh(ACTIVATED, DAY, ZepDaySnapshot(zep_entered_at=kst(9)))


def test_initial_state_unknown_carries_totals() -> None:
    snapshot = ZepDaySnapshot(
        zep_entered_at=kst(9),
        ready_at=kst(9, 5),
        break_total=timedelta(minutes=30),
        handled_break=timedelta(minutes=10),
        month_over_count=2,
        daily_exceeded=True,
    )
    state = initial_state(DAY, kst(11), snapshot)
    assert not state.known
    assert (state.ready_at, state.break_total, state.handled_break) == (
        kst(9, 5),
        timedelta(minutes=30),
        timedelta(minutes=10),
    )
    assert state.month_over_count == 2
    assert state.daily_exceeded
    fresh = initial_state(DAY, ACTIVATED, ZepDaySnapshot(month_over_count=1))
    assert fresh.known
    assert fresh.month_over_count == 1


# ---------------------------------------------------------------- 수신
async def test_applies_event_and_stores_state() -> None:
    env = Env()
    assert await env.send(enter(), kst(9, 50)) is IngestOutcome.APPLIED
    assert await env.send(on("oz_01_김오즈"), kst(10, 20)) is IngestOutcome.APPLIED  # 대소문자 무시
    late = env.records.saved[-1]
    assert late.issues == (IssueDraft(IssueType.ZEP_LATE_ENTRY),)
    assert late.values.zep_first_entry_at == kst(9, 50)
    assert late.values.zep_camera_on_at == kst(10, 20)
    stored = env.states.items[(COHORT, KIM)]
    assert stored.activated_at == ACTIVATED
    assert stored.state.ready_at == kst(10, 20)
    assert env.states.dues[(COHORT, KIM)] == kst(18, 50)


async def test_events_before_watch_start_are_received() -> None:
    env = Env()
    assert await env.send(on(), kst(0, 5)) is IngestOutcome.APPLIED  # 그날 0시부터 (T52 ①)
    assert env.records.saved[-1].issues == ()


@pytest.mark.parametrize(
    ("text", "channel", "expected"),
    [
        ("안녕하세요", CHANNEL, IngestOutcome.UNPARSED),
        (on(), "COTHER", IngestOutcome.NOT_WATCHED),
        (on("강사_홍길동"), CHANNEL, IngestOutcome.UNKNOWN_NICKNAME),
    ],
)
async def test_ignored_messages(text: str, channel: str, expected: IngestOutcome) -> None:
    env = Env()
    assert await env.send(text, kst(10), channel) is expected
    assert env.records.saved == []


async def test_bad_ts_is_unparsed() -> None:
    result = await Env().service.receive(channel_id=CHANNEL, ts="abc", text=on())
    assert result.outcome is IngestOutcome.UNPARSED


@pytest.mark.parametrize(
    "env",
    [
        Env(settings=FakeSettings([])),  # 감시 중인 기수가 이 채널을 쓰지 않음
        Env(directory=FakeDirectory(holidays={DAY})),
        Env(settings=FakeSettings([settings(closed_days=(DAY,))])),
    ],
    ids=["no-running-cohort", "holiday", "closed-day"],
)
async def test_not_watched_day(env: Env) -> None:
    assert await env.send(on(), kst(10)) is IngestOutcome.NOT_WATCHED


async def test_weekend_is_not_watched() -> None:
    assert await Env().send(on(), kst(10, day=date(2026, 12, 12))) is IngestOutcome.NOT_WATCHED


@pytest.mark.parametrize(
    "roster",
    [
        [student(status="DROPPED")],
        [student(paused=True)],
        [student(nickname=None)],
    ],
    ids=["not-enrolled", "paused", "no-nickname"],
)
async def test_unmonitored_students_are_unknown(roster: list[RosterStudent]) -> None:
    env = Env(directory=FakeDirectory(rosters={COHORT: roster}))
    assert await env.send(on(), kst(10)) is IngestOutcome.UNKNOWN_NICKNAME


async def test_same_nickname_in_two_cohorts_is_ambiguous() -> None:
    env = Env(
        settings=FakeSettings([settings(), settings(OTHER)]),
        directory=FakeDirectory(rosters={COHORT: [student()], OTHER: [student(uuid.uuid4())]}),
    )
    assert await env.send(on(), kst(10)) is IngestOutcome.AMBIGUOUS_NICKNAME


async def test_shared_channel_finds_cohort_by_nickname() -> None:
    other_student = uuid.uuid4()
    env = Env(
        settings=FakeSettings([settings(), settings(OTHER)]),
        directory=FakeDirectory(
            rosters={COHORT: [student()], OTHER: [student(other_student, "OZ_02_이오즈")]}
        ),
    )
    result = await env.service.receive(channel_id=CHANNEL, ts=ts(kst(10)), text=on("OZ_02_이오즈"))
    assert (result.cohort_id, result.student_id) == (OTHER, other_student)


async def test_out_of_order_event_is_not_saved() -> None:
    env = Env()
    await env.send(on(), kst(10))
    assert await env.send(enter(), kst(10)) is IngestOutcome.OUT_OF_ORDER
    assert len(env.records.saved) == 1


# ---------------------------------------------------------------- 상태 다시 만들기
async def test_activated_today_starts_unknown_without_late_issue() -> None:
    env = Env(settings=FakeSettings([settings(activated_at=kst(10, 30))]))
    await env.send(on(), kst(10, 40))
    assert env.records.saved[-1].issues == ()  # 상태를 몰라 첫 이벤트는 판정 안 함
    assert env.states.items[(COHORT, KIM)].state.known


async def test_reactivation_rebuilds_and_closes_open_rows() -> None:
    env = Env()
    stale = StudentDayState(
        day=DAY,
        online=True,
        ready_at=kst(10),
        open_break=OpenInterval(BreakKind.CAMERA_OFF, since=kst(11), start=None),
        last_event_at=kst(11),
    )
    env.states.items[(COHORT, KIM)] = StoredState(stale, ACTIVATED)
    env.settings.items = [settings(activated_at=kst(14))]  # 다시 켬
    env.records.snapshot = ZepDaySnapshot(zep_entered_at=kst(9, 59), ready_at=kst(10))
    env.records.open_rows = 1
    env.records.after_close = ZepDaySnapshot(
        zep_entered_at=kst(9, 59), ready_at=kst(10), break_total=timedelta(minutes=5)
    )
    await env.send(on(), kst(14, 5))
    assert env.records.closed == 1
    state = env.states.items[(COHORT, KIM)].state
    assert state.break_total == timedelta(minutes=5)
    assert state.open_break is None
    assert env.states.items[(COHORT, KIM)].activated_at == kst(14)


async def test_previous_day_state_is_rebuilt() -> None:
    env = Env()
    old = StudentDayState(day=date(2026, 12, 9), ready_at=kst(10, day=date(2026, 12, 9)))
    env.states.items[(COHORT, KIM)] = StoredState(old, ACTIVATED)
    await env.send(on(), kst(10, 20))
    assert env.records.saved[-1].issues == (IssueDraft(IssueType.ZEP_LATE_ENTRY),)  # 처음부터


# ---------------------------------------------------------------- Redis
def stored_example() -> StoredState:
    ref = SlackRef(ts="1.5", text="꺼짐")
    state = StudentDayState(
        day=DAY,
        online=True,
        zep_entered_at=kst(9),
        ready_at=kst(9, 5),
        break_total=timedelta(minutes=12, seconds=30),
        handled_break=timedelta(minutes=10),
        month_over_count=1,
        daily_exceeded=True,
        open_break=OpenInterval(
            BreakKind.CAMERA_OFF,
            since=kst(11),
            start=ref,
            break_id=uuid.uuid4(),
            over_limit_seq=2,
            written_minutes=3,
        ),
        open_exit=OpenInterval(BreakKind.ZEP_EXIT, since=kst(11, 1), start=None),
        last_event_at=kst(11, 1),
    )
    return StoredState(state, ACTIVATED)


def test_state_json_round_trip() -> None:
    stored = stored_example()
    assert load_state(dump_state(stored)) == stored
    assert load_state(dump_state(StoredState(StudentDayState(day=DAY), None))).activated_at is None


async def test_redis_store_and_due(fake_redis: FakeAsyncRedis) -> None:
    store = RedisZepStateStore(fake_redis)
    example = stored_example()
    assert await store.load(COHORT, KIM) is None
    await store.store(COHORT, KIM, example, kst(11, 20))
    assert await store.load(COHORT, KIM) == example
    assert await fake_redis.zscore(DUE_KEY, f"{COHORT}:{KIM}") == kst(11, 20).timestamp()
    assert 0 < await fake_redis.ttl(f"oz:attendance:student:{COHORT}:{KIM}") <= 2 * 86400
    await store.store(COHORT, KIM, example, None)
    assert await fake_redis.zscore(DUE_KEY, f"{COHORT}:{KIM}") is None
    await fake_redis.set(f"oz:attendance:student:{COHORT}:{KIM}", "{}")
    assert await store.load(COHORT, KIM) is None  # 읽을 수 없는 값은 없는 것으로


async def test_redis_lock_is_exclusive(
    fake_redis: FakeAsyncRedis, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.contexts.attendance.infrastructure.zep_state.LOCK_WAIT_SECONDS", 0.1)
    store = RedisZepStateStore(fake_redis)
    async with store.lock(COHORT, KIM):
        with pytest.raises(ServiceUnavailableError):
            async with store.lock(COHORT, KIM):
                pass
    async with store.lock(COHORT, KIM):  # 놓은 뒤에는 다시 잡힌다
        pass
