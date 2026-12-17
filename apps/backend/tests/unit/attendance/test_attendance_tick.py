"""출결 1분 작업 (AT-11, decisions T51·T53 ⑥·T55).

ZEP 수신 서비스와 1분 작업이 같은 저장소·Redis를 쓰게 두고 FixedClock으로 하루를 흘려 본다.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta

import pytest
from fakeredis import FakeAsyncRedis

from app.contexts.attendance.application.attendance_tick import AttendanceTickService, TickResult
from app.contexts.attendance.application.roster import RosterLink, RosterStudent
from app.contexts.attendance.application.zep_ingest import IngestOutcome, ZepIngestService
from app.contexts.attendance.domain.enums import ONCE_PER_DAY, BreakKind, DmKind, HistoryType
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.attendance.domain.state import DayRecord, HistoryDraft, IntervalRow, Presence
from app.contexts.attendance.infrastructure.zep_state import RedisZepCoordinator
from app.core.clock import FixedClock
from app.shared.time import KST
from tests.fakes.attendance import RecordingDmQueue

pytestmark = pytest.mark.unit

THU, FRI, SAT, MON = date(2026, 12, 10), date(2026, 12, 11), date(2026, 12, 12), date(2026, 12, 14)
CHANNEL = "CZEPLOG"
COHORT = uuid.uuid4()
KIM = uuid.uuid4()
NICK = "OZ_01_김오즈"
H = HistoryType


def kst(day: date, hour: int, minute: int = 0, second: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute, second, tzinfo=KST)


def text(action: str) -> str:
    return {
        "enter": f":door: *{NICK}* 님이 교실에 접속했습니다",
        "exit": f":wave: *{NICK}* 님이 교실에서 나갔습니다",
        "on": f":camera: *{NICK}* 님의 카메라가 on 되었습니다",
        "off": f":camera: *{NICK}* 님의 카메라가 off 되었습니다",
    }[action]


@dataclass
class FakeSettings:
    items: dict[uuid.UUID, AttendanceSettings] = field(
        default_factory=lambda: {
            COHORT: AttendanceSettings(cohort_id=COHORT, zep_log_channel_id=CHANNEL)
        }
    )

    async def list_by_channel(self, channel_id: str) -> list[AttendanceSettings]:
        return [s for s in self.items.values() if s.zep_log_channel_id == channel_id]

    async def get_by_cohort(self, cohort_id: uuid.UUID) -> AttendanceSettings | None:
        return self.items.get(cohort_id)


@dataclass
class FakeDirectory:
    status: str = "ENROLLED"
    paused_from: date | None = None
    ongoing: set[uuid.UUID] = field(default_factory=lambda: {COHORT})

    async def roster(self, cohort_id: uuid.UUID) -> list[RosterStudent]:
        link = RosterLink(zep_nickname=NICK, paused_from=self.paused_from)
        return [RosterStudent(KIM, "김오즈", self.status, link)]

    async def ongoing_cohort_ids(self) -> list[uuid.UUID]:
        return list(self.ongoing)

    async def public_holidays(self, start: date, end: date) -> set[date]:
        return set()


@dataclass
class Store:
    """DB처럼 현재 상태·구간·히스토리를 둔다 (히스토리는 유일 제약처럼 거름)."""

    presences: dict[uuid.UUID, tuple[uuid.UUID, Presence]] = field(default_factory=dict)
    rows: dict[uuid.UUID, tuple[date, IntervalRow]] = field(default_factory=dict)
    histories: list[tuple[date, HistoryDraft]] = field(default_factory=list)
    followed: list[tuple[uuid.UUID, datetime]] = field(default_factory=list)

    async def presence(self, student_id: uuid.UUID) -> Presence | None:
        found = self.presences.get(student_id)
        return found[1] if found else None

    async def presence_owners(self) -> list[tuple[uuid.UUID, uuid.UUID]]:
        return [(cohort, student) for student, (cohort, _) in self.presences.items()]

    async def day_record(
        self,
        student_id: uuid.UUID,
        day: date,
        *,
        break_since: datetime | None,
        exit_since: datetime | None,
    ) -> DayRecord:
        rows = [r for d, r in self.rows.values() if d == day]

        def current(kind: BreakKind, since: datetime | None) -> IntervalRow | None:
            return next((r for r in rows if r.kind is kind and r.started_at == since), None)

        return DayRecord(
            break_row=current(BreakKind.CAMERA_OFF, break_since),
            exit_row=current(BreakKind.ZEP_EXIT, exit_since),
            closed_break_minutes=sum(
                r.minutes
                for r in rows
                if r.ended_at and (r.kind is BreakKind.CAMERA_OFF or r.counted_as_break)
            ),
            closed_absent_minutes=sum(r.minutes for r in rows if r.ended_at),
            month_over_count=sum(r.over_limit_seq is not None for _, r in self.rows.values()),
            recorded=frozenset(h.type for d, h in self.histories if d == day) & ONCE_PER_DAY,
        )

    async def save_zep(
        self,
        cohort_id: uuid.UUID,
        student_id: uuid.UUID,
        day: date,
        *,
        presence: Presence | None,
        breaks: Sequence[IntervalRow],
        histories: Sequence[HistoryDraft],
        followed_exit: tuple[uuid.UUID, datetime] | None = None,
    ) -> set[uuid.UUID]:
        if followed_exit is not None:
            self.followed.append(followed_exit)
        if presence is None:
            self.presences.pop(student_id, None)
        else:
            self.presences[student_id] = (cohort_id, presence)
        for b in breaks:
            self.rows[b.id] = (day, b)
        inserted: set[uuid.UUID] = set()
        for h in histories:
            if h.type in ONCE_PER_DAY and h.type in self.types(day):
                continue
            self.histories.append((day, h))
            inserted.add(h.id)
        return inserted

    def types(self, day: date) -> list[HistoryType]:
        return [h.type for d, h in self.histories if d == day]

    def of(self, day: date, t: HistoryType) -> HistoryDraft:
        (found,) = [h for d, h in self.histories if d == day and h.type is t]
        return found

    def intervals(self, kind: BreakKind) -> list[IntervalRow]:
        return sorted(
            (r for _, r in self.rows.values() if r.kind is kind), key=lambda r: r.started_at
        )


class FakeUow:
    async def __aenter__(self) -> "FakeUow":
        return self

    async def __aexit__(self, *args: object) -> None: ...


class Env:
    def __init__(self, redis: FakeAsyncRedis) -> None:
        self.store = Store()
        self.settings = FakeSettings()
        self.directory = FakeDirectory()
        self.coordinator = RedisZepCoordinator(redis)
        self.dms = RecordingDmQueue()
        self.clock = FixedClock(kst(THU, 9))

    async def event(self, action: str, at: datetime) -> IngestOutcome:
        service = ZepIngestService(
            settings=self.settings,
            directory=self.directory,
            records=self.store,
            coordinator=self.coordinator,
            dms=self.dms,
            uow=FakeUow(),  # type: ignore[arg-type]  # 트랜잭션 없는 가짜
        )
        result = await service.receive(
            channel_id=CHANNEL, ts=f"{at.timestamp():.6f}", text=text(action)
        )
        return result.outcome

    async def tick(self, at: datetime) -> TickResult:
        self.clock.set(at.astimezone(UTC))
        service = AttendanceTickService(
            settings=self.settings,
            directory=self.directory,
            records=self.store,
            coordinator=self.coordinator,
            dms=self.dms,
            clock=self.clock,
            uow=FakeUow(),  # type: ignore[arg-type]
        )
        return await service.run()

    async def due(self) -> datetime | None:
        return await self.coordinator.due_of(COHORT, KIM)


@pytest.fixture
def env(fake_redis: FakeAsyncRedis) -> Env:
    return Env(fake_redis)


async def test_full_day_with_ticks(env: Env) -> None:
    assert await env.event("enter", kst(THU, 9, 55)) is IngestOutcome.APPLIED
    await env.event("on", kst(THU, 9, 56))
    assert env.store.types(THU) == [H.FIRST_ENTRY, H.READY]
    await env.event("off", kst(THU, 10, 30))
    assert await env.due() == kst(THU, 10, 50)  # 1회 제한 20분

    result = await env.tick(kst(THU, 10, 49))  # 아직이면 아무것도 하지 않음
    assert (result.advanced, env.store.rows) == (0, {})
    result = await env.tick(kst(THU, 10, 51))
    assert result.advanced == 1
    (row,) = env.store.intervals(BreakKind.CAMERA_OFF)
    assert (row.ended_at, row.minutes, row.over_limit_seq) == (None, 21, 1)
    over = env.store.of(THU, H.BREAK_OVER_LIMIT)
    assert (over.at, over.needs_check) == (kst(THU, 10, 50), True)  # 그달 첫 번째도 (T61 ①)

    await env.event("on", kst(THU, 11, 0))
    (row,) = env.store.intervals(BreakKind.CAMERA_OFF)
    assert (row.ended_at, row.minutes) == (kst(THU, 11, 0), 30)
    assert await env.due() == kst(THU, 18, 50)

    await env.tick(kst(THU, 18, 51))  # 카메라를 켠 채 종료: 정상
    assert H.EARLY_EXIT not in env.store.types(THU)
    assert await env.due() == kst(FRI, 0, 0)

    await env.tick(kst(FRI, 0, 0, 20))  # 밤을 넘긴 준비
    ready = env.store.of(FRI, H.READY)
    assert (ready.at, ready.message) == (kst(FRI, 0, 0), None)
    assert await env.due() == kst(FRI, 18, 50)


async def test_end_of_class_after_zep_exit_is_early_exit(env: Env) -> None:
    await env.event("on", kst(THU, 9, 56))
    await env.event("exit", kst(THU, 18, 45))
    await env.tick(kst(THU, 18, 46))
    await env.tick(kst(THU, 18, 50, 10))
    early = env.store.of(THU, H.EARLY_EXIT)
    assert (early.at, early.needs_check) == (kst(THU, 18, 50), True)
    (row,) = env.store.intervals(BreakKind.ZEP_EXIT)
    assert env.store.followed == [(row.id, kst(THU, 18, 50))]
    assert await env.due() is None


async def test_end_of_class_with_camera_off_is_only_break(env: Env) -> None:
    await env.event("on", kst(THU, 9, 56))
    await env.event("off", kst(THU, 18, 45))
    await env.tick(kst(THU, 18, 50, 10))
    assert H.EARLY_EXIT not in env.store.types(THU)
    assert env.store.followed == []


async def test_non_monitoring_day_is_deferred_to_next_midnight(env: Env) -> None:
    await env.event("on", kst(FRI, 9, 56))
    await env.tick(kst(FRI, 18, 51))
    assert await env.due() == kst(SAT, 0, 0)
    result = await env.tick(kst(SAT, 0, 1))
    assert (result.advanced, result.deferred) == (0, 1)
    assert env.store.types(SAT) == []  # 감시일이 아닌 날은 기록하지 않음
    assert await env.due() == kst(SAT + timedelta(days=1), 0, 0)
    await env.tick(kst(SAT + timedelta(days=1), 0, 1))
    await env.tick(kst(MON, 0, 1))
    assert env.store.types(MON) == [H.READY]


async def test_due_moved_by_event_is_skipped(env: Env) -> None:
    await env.event("on", kst(THU, 9, 56))
    await env.event("off", kst(THU, 10, 30))
    await env.event("on", kst(THU, 10, 30, 20))  # 1분 작업 전에 돌아옴
    result = await env.tick(kst(THU, 10, 31))
    assert result.advanced == 0
    assert await env.due() == kst(THU, 18, 50)


async def test_due_without_presence_is_cleared(env: Env) -> None:
    await env.coordinator.set_due(COHORT, KIM, kst(THU, 10))
    result = await env.tick(kst(THU, 10, 1))
    assert result.advanced == 0
    assert await env.due() is None


async def test_dropped_student_is_closed_and_removed(env: Env) -> None:
    await env.event("on", kst(THU, 9, 56))
    await env.event("off", kst(THU, 10, 0))
    env.directory.status = "DROPPED"  # 명단 동기화로 하차
    result = await env.tick(kst(THU, 10, 25))
    assert result.left == 1
    (row,) = env.store.intervals(BreakKind.CAMERA_OFF)
    assert (row.ended_at, row.end, row.minutes) == (kst(THU, 10, 25), None, 25)
    assert H.BREAK_OVER_LIMIT in env.store.types(THU)  # 닫기 전까지는 처리한다
    assert env.store.presences == {}
    assert await env.due() is None
    # 감시 대상이 아니므로 이후 ZEP 이벤트는 받지 않는다
    assert await env.event("on", kst(THU, 10, 30)) is IngestOutcome.UNKNOWN_NICKNAME


async def test_paused_student_is_removed(env: Env) -> None:
    await env.event("enter", kst(THU, 9, 55))
    await env.event("exit", kst(THU, 10, 0))
    env.directory.paused_from = THU
    await env.tick(kst(THU, 10, 5))
    assert env.store.presences == {}  # 준비 전이라 구간은 없다
    assert env.store.rows == {}


async def test_ended_cohort_presence_is_removed(env: Env) -> None:
    await env.event("on", kst(THU, 9, 56))
    env.directory.ongoing = set()
    result = await env.tick(kst(THU, 19, 0))
    assert result.left == 1
    assert env.store.presences == {}
    assert H.EARLY_EXIT not in env.store.types(THU)


async def test_left_student_with_yesterday_due_finishes_that_day_first(env: Env) -> None:
    await env.event("on", kst(THU, 9, 56))
    await env.event("exit", kst(THU, 18, 40))  # 종료 처리 전에 1분 작업이 멈췄다고 본다
    env.directory.status = "DROPPED"
    await env.tick(kst(FRI, 9, 0))
    (row,) = env.store.intervals(BreakKind.ZEP_EXIT)
    assert (row.ended_at, row.minutes) == (kst(THU, 18, 50), 10)
    assert H.EARLY_EXIT in env.store.types(THU)
    assert env.store.presences == {}


async def test_tick_runs_once_at_a_time(env: Env) -> None:
    async with env.coordinator.tick() as first:
        assert first
        result = await env.tick(kst(THU, 10))
        assert result.skipped
    assert not (await env.tick(kst(THU, 10))).skipped  # 끝나면 다시 잡힌다


async def test_due_until_lists_only_passed(fake_redis: FakeAsyncRedis) -> None:
    coordinator = RedisZepCoordinator(fake_redis)
    other = uuid.uuid4()
    await coordinator.set_due(COHORT, KIM, kst(THU, 10))
    await coordinator.set_due(COHORT, other, kst(THU, 11))
    await fake_redis.zadd("oz:attendance:due", {"broken": 0})
    assert await coordinator.due_until(kst(THU, 10, 30)) == [(COHORT, KIM, kst(THU, 10))]


async def test_tick_enqueues_student_dm_when_enabled(env: Env) -> None:
    env.settings.items[COHORT] = AttendanceSettings(
        cohort_id=COHORT, zep_log_channel_id=CHANNEL, student_dm_enabled=True
    )
    await env.event("on", kst(THU, 9, 56))
    await env.event("exit", kst(THU, 18, 45))
    assert [t.kind for t in env.dms.triggers] == [DmKind.MID_EXIT]  # 수신에서
    await env.tick(kst(THU, 18, 50, 10))
    early = env.store.of(THU, H.EARLY_EXIT)
    assert [(t.kind, t.history_id) for t in env.dms.triggers[1:]] == [(DmKind.EARLY_EXIT, early.id)]


async def test_tick_without_student_dm_enqueues_nothing(env: Env) -> None:
    await env.event("on", kst(THU, 9, 56))
    await env.event("exit", kst(THU, 18, 45))
    await env.tick(kst(THU, 18, 50, 10))
    assert env.dms.triggers == []
