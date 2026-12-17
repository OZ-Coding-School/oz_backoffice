"""ZEP 이벤트 수신 서비스 (AT-10·AT-10c, decisions T17·T18·T52·T53·T54)."""

import uuid
from collections.abc import Sequence
from contextlib import AbstractAsyncContextManager, nullcontext
from dataclasses import dataclass, field
from datetime import date, datetime

import pytest
from fakeredis import FakeAsyncRedis

from app.contexts.attendance.application.roster import RosterLink, RosterStudent
from app.contexts.attendance.application.zep_ingest import (
    IngestOutcome,
    ZepIngestService,
)
from app.contexts.attendance.domain.enums import BreakKind, DmKind, HistoryType
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.attendance.domain.state import (
    DayRecord,
    HistoryDraft,
    IntervalRow,
    Presence,
)
from app.contexts.attendance.infrastructure.zep_state import DUE_KEY, RedisZepCoordinator
from app.shared.errors import ServiceUnavailableError
from app.shared.time import KST
from tests.fakes.attendance import RecordingDmQueue

pytestmark = pytest.mark.unit

DAY = date(2026, 12, 10)  # 목요일
CHANNEL = "CZEPLOG"
COHORT = uuid.uuid4()
OTHER = uuid.uuid4()
KIM = uuid.uuid4()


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

    async def list_by_channel(self, channel_id: str) -> list[AttendanceSettings]:
        return [s for s in self.items if s.zep_log_channel_id == channel_id]


@dataclass
class FakeDirectory:
    rosters: dict[uuid.UUID, list[RosterStudent]] = field(
        default_factory=lambda: {COHORT: [student()]}
    )
    holidays: set[date] = field(default_factory=set)
    ongoing: set[uuid.UUID] = field(default_factory=lambda: {COHORT, OTHER})

    async def roster(self, cohort_id: uuid.UUID) -> list[RosterStudent]:
        return self.rosters.get(cohort_id, [])

    async def ongoing_cohort_ids(self) -> list[uuid.UUID]:
        return list(self.ongoing)

    async def public_holidays(self, start: date, end: date) -> set[date]:
        return self.holidays


@dataclass
class Saved:
    cohort_id: uuid.UUID
    student_id: uuid.UUID
    day: date
    presence: Presence | None
    breaks: tuple[IntervalRow, ...]
    histories: tuple[HistoryDraft, ...]


@dataclass
class FakeRecords:
    presences: dict[uuid.UUID, Presence] = field(default_factory=dict)
    asked: list[tuple[datetime | None, datetime | None]] = field(default_factory=list)
    saved: list[Saved] = field(default_factory=list)

    async def presence(self, student_id: uuid.UUID) -> Presence | None:
        return self.presences.get(student_id)

    async def presence_owners(self) -> list[tuple[uuid.UUID, uuid.UUID]]:
        return [(s.cohort_id, s.student_id) for s in self.saved if s.presence is not None]

    async def day_record(
        self,
        student_id: uuid.UUID,
        day: date,
        *,
        break_since: datetime | None,
        exit_since: datetime | None,
    ) -> DayRecord:
        self.asked.append((break_since, exit_since))
        recorded = {h.type for s in self.saved if s.day == day for h in s.histories}
        return DayRecord(recorded=frozenset(recorded))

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
        if presence is None:
            self.presences.pop(student_id, None)
        else:
            self.presences[student_id] = presence
        self.saved.append(
            Saved(cohort_id, student_id, day, presence, tuple(breaks), tuple(histories))
        )
        return {h.id for h in histories}

    def types(self) -> list[HistoryType]:
        return [h.type for s in self.saved for h in s.histories]


@dataclass
class FakeCoordinator:
    dues: dict[tuple[uuid.UUID, uuid.UUID], datetime | None] = field(default_factory=dict)

    async def set_due(
        self, cohort_id: uuid.UUID, student_id: uuid.UUID, due: datetime | None
    ) -> None:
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
    coordinator: FakeCoordinator = field(default_factory=FakeCoordinator)
    dms: RecordingDmQueue = field(default_factory=RecordingDmQueue)

    @property
    def service(self) -> ZepIngestService:
        return ZepIngestService(
            settings=self.settings,
            directory=self.directory,
            records=self.records,
            coordinator=self.coordinator,
            dms=self.dms,
            uow=FakeUow(),  # type: ignore[arg-type]  # 트랜잭션 없는 가짜
        )

    async def send(self, text: str, at: datetime, channel: str = CHANNEL) -> IngestOutcome:
        result = await self.service.receive(channel_id=channel, ts=ts(at), text=text)
        return result.outcome


# ---------------------------------------------------------------- 수신
async def test_applies_event_and_stores_state() -> None:
    env = Env()
    assert await env.send(enter(), kst(9, 50)) is IngestOutcome.APPLIED
    assert await env.send(on("oz_01_김오즈"), kst(10, 20)) is IngestOutcome.APPLIED  # 대소문자 무시
    first, late = env.records.saved
    assert [h.type for h in first.histories] == [HistoryType.FIRST_ENTRY]
    assert [h.type for h in late.histories] == [HistoryType.READY, HistoryType.ZEP_LATE_ENTRY]
    assert (late.cohort_id, late.student_id, late.day) == (COHORT, KIM, DAY)
    presence = env.records.presences[KIM]
    assert presence.online
    assert presence.camera_on
    assert presence.ready_at == kst(10, 20)
    assert presence.last_event_at == kst(10, 20)
    assert env.coordinator.dues[(COHORT, KIM)] == kst(18, 50)


async def test_events_before_watch_start_are_received() -> None:
    env = Env()
    assert await env.send(on(), kst(0, 5)) is IngestOutcome.APPLIED  # 그날 0시부터 (T52 ①)
    assert env.records.types() == [HistoryType.FIRST_ENTRY, HistoryType.READY]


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
        Env(settings=FakeSettings([])),  # 이 채널을 쓰는 기수가 없음
        Env(directory=FakeDirectory(ongoing=set())),  # 진행 중이 아닌 기수 (T53)
        Env(directory=FakeDirectory(holidays={DAY})),
        Env(settings=FakeSettings([settings(closed_days=(DAY,))])),
    ],
    ids=["no-cohort", "not-ongoing", "holiday", "closed-day"],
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
    """수강 상태·일시 제외는 이벤트를 받을 때 확인한다 (T53)."""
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


# ---------------------------------------------------------------- 현재 상태
async def test_presence_carries_between_events() -> None:
    """현재 상태는 DB에 두고 이벤트마다 읽는다 (T53 ⑥)."""
    env = Env()
    await env.send(enter(), kst(9, 50))
    await env.send(on(), kst(9, 55))
    await env.send(":camera: *OZ_01_김오즈* 님의 카메라가 off 되었습니다", kst(10, 30))
    await env.send(on(), kst(10, 40))
    # 카메라를 끄기 전에는 진행 중 구간이 없고, 켤 때는 진행 중 휴식의 시작 시각으로 찾는다
    assert env.records.asked[-2:] == [(None, None), (kst(10, 30), None)]
    (row,) = env.records.saved[-1].breaks
    assert (row.kind, row.started_at, row.ended_at, row.minutes) == (
        BreakKind.CAMERA_OFF,
        kst(10, 30),
        kst(10, 40),
        10,
    )
    assert env.records.types() == [HistoryType.FIRST_ENTRY, HistoryType.READY]


async def test_previous_day_presence_starts_new_day() -> None:
    yesterday = date(2026, 12, 9)
    env = Env()
    env.records.presences[KIM] = Presence(
        online=True,
        online_at=kst(9, day=yesterday),
        camera_on=False,
        camera_at=kst(19, day=yesterday),
        ready_at=kst(9, 5, day=yesterday),
        last_event_at=kst(19, day=yesterday),
    )
    await env.send(on(), kst(10, 20))
    assert env.records.types() == [
        HistoryType.READY,
        HistoryType.ZEP_LATE_ENTRY,
    ]  # 오늘은 아직 준비 전이었음
    assert env.records.presences[KIM].ready_at == kst(10, 20)


# ---------------------------------------------------------------- Redis
async def test_redis_due(fake_redis: FakeAsyncRedis) -> None:
    coordinator = RedisZepCoordinator(fake_redis)
    await coordinator.set_due(COHORT, KIM, kst(11, 20))
    assert await fake_redis.zscore(DUE_KEY, f"{COHORT}:{KIM}") == kst(11, 20).timestamp()
    await coordinator.set_due(COHORT, KIM, None)
    assert await fake_redis.zscore(DUE_KEY, f"{COHORT}:{KIM}") is None


async def test_redis_lock_is_exclusive(
    fake_redis: FakeAsyncRedis, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.contexts.attendance.infrastructure.zep_state.LOCK_WAIT_SECONDS", 0.1)
    coordinator = RedisZepCoordinator(fake_redis)
    async with coordinator.lock(COHORT, KIM):
        with pytest.raises(ServiceUnavailableError):
            async with coordinator.lock(COHORT, KIM):
                pass
    async with coordinator.lock(COHORT, KIM):  # 놓은 뒤에는 다시 잡힌다
        pass


# ---------------------------------------------------------------- 수강생 DM (T62)
async def test_enqueues_student_dm_when_enabled() -> None:
    env = Env()
    env.settings.items = [settings(student_dm_enabled=True)]
    await env.send(enter(), kst(9, 50))
    result = await env.service.receive(channel_id=CHANNEL, ts=ts(kst(10, 20)), text=on())
    assert result.alert  # 발송 작업을 깨운다
    (trigger,) = env.dms.triggers
    late = next(h for h in env.records.saved[-1].histories if h.type is HistoryType.ZEP_LATE_ENTRY)
    assert (trigger.kind, trigger.history_id, trigger.at) == (
        DmKind.LATE_ENTRY,
        late.id,
        kst(10, 20),
    )


async def test_no_student_dm_when_disabled() -> None:
    env = Env()
    await env.send(enter(), kst(9, 50))
    result = await env.service.receive(channel_id=CHANNEL, ts=ts(kst(10, 20)), text=on())
    assert not result.alert
    assert env.dms.triggers == []
