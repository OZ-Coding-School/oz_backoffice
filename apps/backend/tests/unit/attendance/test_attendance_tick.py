"""출결 1분 작업 (AT-11·재설계 R-2, decisions T53 ⑥·T55·T80·T84).

ZEP 수신 서비스와 1분 작업이 같은 저장소·Redis를 쓰게 두고 FixedClock으로 하루를 흘려 본다.
"""

import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime

import pytest
from fakeredis import FakeAsyncRedis

from app.contexts.attendance.application.attendance_tick import AttendanceTickService, TickResult
from app.contexts.attendance.application.roster import RosterLink, RosterStudent
from app.contexts.attendance.application.zep_ingest import IngestOutcome, ZepIngestService
from app.contexts.attendance.domain.enums import BreakEndReason, BreakKind, HistoryType
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.attendance.domain.state import DayTotals
from app.contexts.attendance.infrastructure.zep_state import RedisZepCoordinator
from app.core.clock import FixedClock
from app.shared.time import KST
from tests.fakes.attendance import ZepStore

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
    hrd_trainee_id: str | None = None
    ongoing: set[uuid.UUID] = field(default_factory=lambda: {COHORT})

    async def roster(self, cohort_id: uuid.UUID) -> list[RosterStudent]:
        link = RosterLink(zep_nickname=NICK, paused_from=self.paused_from)
        return [RosterStudent(KIM, "김오즈", self.status, link, hrd_trainee_id=self.hrd_trainee_id)]

    async def ongoing_cohort_ids(self) -> list[uuid.UUID]:
        return list(self.ongoing)

    async def public_holidays(self, start: date, end: date) -> set[date]:
        return set()


class FakeUow:
    async def __aenter__(self) -> "FakeUow":
        return self

    async def __aexit__(self, *args: object) -> None: ...


class Env:
    def __init__(self, redis: FakeAsyncRedis) -> None:
        self.store = ZepStore()
        self.settings = FakeSettings()
        self.directory = FakeDirectory()
        self.coordinator = RedisZepCoordinator(redis)
        self.clock = FixedClock(kst(THU, 9))

    async def event(self, action: str, at: datetime) -> IngestOutcome:
        service = ZepIngestService(
            settings=self.settings,
            directory=self.directory,
            records=self.store,
            coordinator=self.coordinator,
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
    assert env.store.types(THU) == [H.ZEP_ENTERED, H.READY]
    await env.event("off", kst(THU, 10, 30))
    assert await env.due() == kst(THU, 10, 31)  # 1분을 세면 휴식 행을 만든다

    result = await env.tick(kst(THU, 10, 31))
    assert (result.seeded, result.advanced) == (1, 1)  # 정상 입실 마감 뒤 첫 회차
    (row,) = env.store.intervals()
    assert (row.started_at, row.ended_at, row.minutes) == (kst(THU, 10, 30), None, 1)
    assert await env.due() == kst(THU, 10, 50, 1)  # 1회 제한 20분을 넘는 때

    await env.tick(kst(THU, 10, 51))
    (row,) = env.store.intervals()
    assert (row.minutes, row.over_limit_at) == (21, kst(THU, 10, 50))
    assert env.store.of(THU, H.BREAK_OVER_LIMIT).at == kst(THU, 10, 50)

    await env.event("on", kst(THU, 11, 0))
    (row,) = env.store.intervals()
    assert (row.ended_at, row.end_reason, row.minutes) == (
        kst(THU, 11, 0),
        BreakEndReason.RETURNED,
        30,
    )
    assert env.store.totals[(KIM, THU)] == DayTotals(80, 30, 0)
    assert await env.due() == kst(FRI, 0, 0)  # 켠 채면 다음 날 0시

    await env.tick(kst(FRI, 0, 0, 20))  # 밤을 넘긴 준비
    ready = env.store.of(FRI, H.READY)
    assert (ready.at, ready.message) == (kst(FRI, 0, 0), None)
    assert await env.due() == kst(SAT, 0, 0)


async def test_never_entered_student_breaks_from_entry_deadline(env: Env) -> None:
    """T80 ④: 정상 입실 마감 뒤 첫 회차에 감시 대상 모두를 깨워 휴식을 센다."""
    result = await env.tick(kst(THU, 10, 9))
    assert (result.seeded, result.advanced) == (0, 0)
    result = await env.tick(kst(THU, 10, 10))
    assert (result.seeded, result.advanced) == (1, 1)
    assert await env.due() == kst(THU, 10, 11)
    result = await env.tick(kst(THU, 10, 12))
    assert (result.seeded, result.advanced) == (0, 1)  # 하루 한 번만 깨운다
    (row,) = env.store.intervals()
    assert (row.kind, row.started_at, row.minutes) == (BreakKind.ZEP_EXIT, kst(THU, 10, 10), 2)
    assert env.store.types(THU) == [H.BREAK_START]
    assert env.store.presences == {}  # 들어온 적이 없으면 현재 상태 행을 만들지 않는다


async def test_linked_student_without_qr_is_not_counted(env: Env) -> None:
    env.directory.hrd_trainee_id = "1"
    await env.tick(kst(THU, 10, 10))
    await env.tick(kst(THU, 11))
    assert env.store.rows == {}
    assert await env.due() is None  # HRD 조회가 입실 QR을 받으면 깨운다


async def test_class_end_closes_break(env: Env) -> None:
    await env.event("on", kst(THU, 9, 56))
    await env.tick(kst(THU, 10, 10))
    await env.event("off", kst(THU, 18, 45))
    await env.tick(kst(THU, 18, 50, 10))
    (row,) = env.store.intervals()
    assert (row.ended_at, row.end_reason, row.minutes) == (
        kst(THU, 18, 50),
        BreakEndReason.CLASS_END,
        5,
    )
    assert env.store.of(THU, H.BREAK_END).at == kst(THU, 18, 50)
    assert await env.due() is None


async def test_non_monitoring_day_is_not_counted(env: Env) -> None:
    await env.event("on", kst(SAT, 9, 56))
    await env.event("off", kst(SAT, 10, 30))
    result = await env.tick(kst(SAT, 11))
    assert result.seeded == 0
    assert env.store.rows == {}
    assert env.store.types(SAT) == [H.ZEP_ENTERED, H.READY]
    assert await env.due() is None


async def test_due_moved_by_event_is_skipped(env: Env) -> None:
    await env.event("on", kst(THU, 9, 56))
    await env.tick(kst(THU, 10, 10))
    await env.event("off", kst(THU, 10, 30))
    await env.event("on", kst(THU, 10, 30, 20))  # 1분 작업 전에 돌아옴
    result = await env.tick(kst(THU, 10, 31))
    assert result.advanced == 0
    assert await env.due() == kst(FRI, 0, 0)
    (row,) = env.store.intervals()
    assert row.minutes == 1  # 20초도 1분 (올림)


async def test_due_of_unwatched_student_is_cleared(env: Env) -> None:
    env.directory.status = "DROPPED"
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
    (row,) = env.store.intervals()
    # 계산은 정상 입실 마감(10:10)부터, 발견한 시각에 닫는다
    assert (row.started_at, row.ended_at, row.end_reason, row.minutes) == (
        kst(THU, 10, 10),
        kst(THU, 10, 25),
        BreakEndReason.EXCLUDED,
        15,
    )
    assert env.store.presences == {}
    assert await env.due() is None
    # 감시 대상이 아니므로 이후 ZEP 이벤트는 받지 않는다
    assert await env.event("on", kst(THU, 10, 30)) is IngestOutcome.UNKNOWN_NICKNAME


async def test_paused_student_is_removed(env: Env) -> None:
    await env.event("enter", kst(THU, 9, 55))
    await env.event("exit", kst(THU, 10, 0))
    env.directory.paused_from = THU
    await env.tick(kst(THU, 10, 5))
    assert env.store.presences == {}  # 계산 시작 전이라 휴식은 없다
    assert env.store.rows == {}


async def test_ended_cohort_presence_is_removed(env: Env) -> None:
    await env.event("on", kst(THU, 9, 56))
    env.directory.ongoing = set()
    result = await env.tick(kst(THU, 19, 0))
    assert result.left == 1
    assert env.store.presences == {}


async def test_left_student_with_yesterday_due_finishes_that_day_first(env: Env) -> None:
    await env.event("on", kst(THU, 9, 56))
    await env.event("exit", kst(THU, 18, 40))  # 종료 처리 전에 1분 작업이 멈췄다고 본다
    env.directory.status = "DROPPED"
    await env.tick(kst(FRI, 9, 0))
    (row,) = env.store.intervals()
    assert (row.kind, row.ended_at, row.end_reason, row.minutes) == (
        BreakKind.ZEP_EXIT,
        kst(THU, 18, 50),
        BreakEndReason.CLASS_END,
        10,
    )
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


async def test_start_day_once_per_cohort_and_day(fake_redis: FakeAsyncRedis) -> None:
    coordinator = RedisZepCoordinator(fake_redis)
    assert await coordinator.start_day(COHORT, THU)
    assert not await coordinator.start_day(COHORT, THU)
    assert await coordinator.start_day(COHORT, FRI)
    await coordinator.clear_day(COHORT, THU)
    assert await coordinator.start_day(COHORT, THU)
