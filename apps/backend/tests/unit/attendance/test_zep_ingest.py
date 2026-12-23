"""ZEP 이벤트 수신 서비스 (AT-10·AT-10c·재설계 R-2, decisions T17·T18·T52·T53·T80·T84)."""

import uuid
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
from app.contexts.attendance.domain.enums import BreakEndReason, BreakKind, HistoryType
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.attendance.domain.state import DayTotals, Presence
from app.contexts.attendance.infrastructure.zep_state import DUE_KEY, RedisZepCoordinator
from app.shared.errors import ServiceUnavailableError
from app.shared.time import KST
from tests.fakes.attendance import ZepStore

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
    hrd: str | None = None,
) -> RosterStudent:
    link = RosterLink(
        zep_nickname=nickname,
        paused_from=DAY if paused else None,
        paused_until=DAY if paused else None,
    )
    return RosterStudent(student_id, "김오즈", status, link, hrd_trainee_id=hrd)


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
    records: ZepStore = field(default_factory=ZepStore)
    coordinator: FakeCoordinator = field(default_factory=FakeCoordinator)

    @property
    def service(self) -> ZepIngestService:
        return ZepIngestService(
            settings=self.settings,
            directory=self.directory,
            records=self.records,
            coordinator=self.coordinator,
            uow=FakeUow(),  # type: ignore[arg-type]  # 트랜잭션 없는 가짜
        )

    async def send(self, text: str, at: datetime, channel: str = CHANNEL) -> IngestOutcome:
        result = await self.service.receive(channel_id=channel, ts=ts(at), text=text)
        return result.outcome


# ---------------------------------------------------------------- 수신
OFF = ":camera: *OZ_01_김오즈* 님의 카메라가 off 되었습니다"
EXIT = ":wave: *OZ_01_김오즈* 님이 교실에서 나갔습니다"
H = HistoryType


async def test_applies_event_and_stores_state() -> None:
    env = Env()
    assert await env.send(enter(), kst(9, 50)) is IngestOutcome.APPLIED
    assert await env.send(on("oz_01_김오즈"), kst(9, 55)) is IngestOutcome.APPLIED  # 대소문자 무시
    assert env.records.types(DAY) == [H.ZEP_ENTERED, H.READY]
    presence = env.records.presences[KIM][1]
    assert presence.online
    assert presence.camera_on
    assert presence.ready_at == kst(9, 55)
    assert presence.last_event_at == kst(9, 55)
    assert env.records.presences[KIM][0] == COHORT
    assert env.records.totals[(KIM, DAY)] == DayTotals(80, 0, 0)
    assert env.coordinator.dues[(COHORT, KIM)] == kst(0, day=date(2026, 12, 11))


async def test_events_any_time_are_recorded() -> None:
    """24시간 받는다 (T80 ⑦): 그날 0시부터·수업 뒤에도. 감시 시작 전 입장은 ZEP 입실 완료가 아니고
    퇴장은 히스토리가 아니다 (T94·T95)."""
    env = Env()
    assert await env.send(on(), kst(0, 5)) is IngestOutcome.APPLIED
    assert await env.send(EXIT, kst(22)) is IngestOutcome.APPLIED
    assert env.records.types(DAY) == [H.READY]
    assert env.records.rows == {}  # 수업 시간 밖이라 휴식이 아니다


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
    assert env.records.histories == []


async def test_bad_ts_is_unparsed() -> None:
    result = await Env().service.receive(channel_id=CHANNEL, ts="abc", text=on())
    assert result.outcome is IngestOutcome.UNPARSED


@pytest.mark.parametrize(
    "env",
    [
        Env(settings=FakeSettings([])),  # 이 채널을 쓰는 기수가 없음
        Env(directory=FakeDirectory(ongoing=set())),  # 진행 중이 아닌 기수 (T53)
    ],
    ids=["no-cohort", "not-ongoing"],
)
async def test_not_watched(env: Env) -> None:
    assert await env.send(on(), kst(10)) is IngestOutcome.NOT_WATCHED


@pytest.mark.parametrize(
    ("env", "day"),
    [
        (Env(directory=FakeDirectory(holidays={DAY})), DAY),
        (Env(settings=FakeSettings([settings(closed_days=(DAY,))])), DAY),
        (Env(), date(2026, 12, 12)),  # 토요일
    ],
    ids=["holiday", "closed-day", "weekend"],
)
async def test_non_monitoring_day_records_without_breaks(env: Env, day: date) -> None:
    """감시일이 아닌 날도 기록은 남기고 휴식은 계산하지 않는다 (T80 ⑦)."""
    assert await env.send(enter(), kst(10, day=day)) is IngestOutcome.APPLIED
    assert await env.send(OFF, kst(10, 5, day=day)) is IngestOutcome.APPLIED
    assert env.records.types(day) == [H.ZEP_ENTERED]
    assert env.records.rows == {}
    assert (KIM, day) not in env.records.totals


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
    assert env.records.types(DAY) == [H.ZEP_ENTERED, H.READY]


# ---------------------------------------------------------------- 현재 상태·휴식
async def test_break_from_camera_off_until_on() -> None:
    """현재 상태는 DB에 두고 이벤트마다 읽는다 (T53 ⑥). 진행 중 휴식은 그날 기록에서 찾는다."""
    env = Env()
    await env.send(enter(), kst(9, 50))
    await env.send(on(), kst(9, 55))
    await env.send(OFF, kst(10, 30))
    await env.send(on(), kst(10, 40))
    (row,) = env.records.intervals()
    assert (row.kind, row.started_at, row.ended_at, row.end_reason, row.minutes) == (
        BreakKind.CAMERA_OFF,
        kst(10, 30),
        kst(10, 40),
        BreakEndReason.RETURNED,
        10,
    )
    assert env.records.types(DAY)[2:] == [H.BREAK_START, H.BREAK_END]
    assert env.records.totals[(KIM, DAY)] == DayTotals(80, 10, 0)


async def test_late_ready_counts_break_from_entry_deadline() -> None:
    """HRD 미연결이면 정상 입실 마감(10:10)부터 켜기 전까지 휴식."""
    env = Env()
    await env.send(enter(), kst(9, 50))
    await env.send(on(), kst(10, 20))
    (row,) = env.records.intervals()
    assert (row.started_at, row.ended_at, row.minutes) == (kst(10, 10), kst(10, 20), 10)


async def test_linked_student_counts_from_qr_entry() -> None:
    """HRD 연결이면 입실 QR을 받은 뒤 QR 입실(정상 입실 마감보다 늦으면)부터 (T84 ②)."""
    env = Env(directory=FakeDirectory(rosters={COHORT: [student(hrd="1")]}))
    await env.send(enter(), kst(9, 50))
    await env.send(on(), kst(10, 20))
    assert env.records.rows == {}  # QR을 아직 받지 않음
    env.records.qr_entry[(KIM, DAY)] = kst(10, 25)
    await env.send(OFF, kst(10, 30))
    await env.send(on(), kst(10, 33))
    (row,) = env.records.intervals()
    assert (row.started_at, row.minutes) == (kst(10, 30), 3)


async def test_previous_day_presence_starts_new_day() -> None:
    yesterday = date(2026, 12, 9)
    env = Env()
    env.records.presences[KIM] = (
        COHORT,
        Presence(
            online=True,
            online_at=kst(9, day=yesterday),
            camera_on=False,
            camera_at=kst(19, day=yesterday),
            ready_at=kst(9, 5, day=yesterday),
            last_event_at=kst(19, day=yesterday),
            away_since=kst(19, day=yesterday),
            away_kind=BreakKind.CAMERA_OFF,
        ),
    )
    await env.send(on(), kst(10, 20))
    assert env.records.types(DAY)[-1] == H.READY  # 오늘은 아직 준비 전이었음
    presence = env.records.presences[KIM][1]
    assert (presence.ready_at, presence.away_since) == (kst(10, 20), None)
    (row,) = env.records.intervals()  # 어제부터 꺼져 있었으므로 오늘 계산 시작부터
    assert (row.kind, row.started_at, row.minutes) == (BreakKind.CAMERA_OFF, kst(10, 10), 10)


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
