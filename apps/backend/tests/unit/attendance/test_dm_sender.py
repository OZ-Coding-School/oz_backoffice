"""수강생 Discord DM 발송 서비스 (재설계 R-3a, decisions T58·T86·T87)."""

import uuid
from dataclasses import dataclass, field, replace
from datetime import date, datetime

import pytest

from app.contexts.attendance.application.dm_sender import CONSOLE_MESSAGE_ID, StudentDmSender
from app.contexts.attendance.application.roster import RosterLink, RosterStudent
from app.contexts.attendance.domain.delivery import DmJob, SendOutcome
from app.contexts.attendance.domain.enums import (
    BreakKind,
    DeliveryStatus,
    DmKind,
    HistoryType,
    WarningDecision,
)
from app.contexts.attendance.domain.history_record import HistoryRecord
from app.contexts.attendance.domain.messaging import MessagingError
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.attendance.domain.state import IntervalRow
from app.core.clock import FixedClock
from app.shared.time import KST
from tests.fakes.attendance import FakeDeliveries, FakeVacationDays

pytestmark = pytest.mark.unit

COHORT = uuid.uuid4()
STUDENT = uuid.uuid4()
DAY = date(2026, 12, 22)
NOW = datetime(2026, 12, 22, 10, 5, tzinfo=KST)


@dataclass
class FakeHistories:
    rows: dict[uuid.UUID, HistoryRecord] = field(default_factory=dict)

    async def get_history(
        self, cohort_id: uuid.UUID, history_id: uuid.UUID, *, lock: bool = False
    ) -> HistoryRecord | None:
        return self.rows.get(history_id)

    async def day_intervals(self, student_id: uuid.UUID, day: date) -> list[IntervalRow]:
        return []

    async def daily_break_limit(self, student_id: uuid.UUID, day: date) -> int | None:
        return None

    async def warning_count(self, student_id: uuid.UUID, start: date, end: date) -> int:
        return 0


@dataclass
class FakeSettings:
    value: AttendanceSettings | None = None

    async def get_by_cohort(self, cohort_id: uuid.UUID) -> AttendanceSettings | None:
        return self.value


@dataclass
class FakeDirectory:
    discord_id: str | None = "D-1"

    async def roster(self, cohort_id: uuid.UUID) -> list[RosterStudent]:
        link = RosterLink(discord_user_id=self.discord_id)
        return [RosterStudent(STUDENT, "홍길동", "ENROLLED", link)]


@dataclass
class FakeDiscord:
    fail: list[str] = field(default_factory=list)
    sent: list[tuple[str, str]] = field(default_factory=list)

    async def send_direct_message(self, user_id: str, content: str) -> None:
        if self.fail:
            raise MessagingError(self.fail.pop(0))
        self.sent.append((user_id, content))


@dataclass
class World:
    deliveries: FakeDeliveries = field(default_factory=FakeDeliveries)
    histories: FakeHistories = field(default_factory=FakeHistories)
    settings: FakeSettings = field(
        default_factory=lambda: FakeSettings(
            AttendanceSettings(cohort_id=COHORT, student_dm_enabled=True)
        )
    )
    directory: FakeDirectory = field(default_factory=FakeDirectory)
    discord: FakeDiscord | None = field(default_factory=FakeDiscord)
    clock: FixedClock = field(default_factory=lambda: FixedClock(NOW))
    vacations: FakeVacationDays = field(default_factory=FakeVacationDays)

    def sender(self) -> StudentDmSender:
        return StudentDmSender(
            deliveries=self.deliveries,
            histories=self.histories,  # type: ignore[arg-type]  # 쓰는 메서드만 구현
            settings=self.settings,  # type: ignore[arg-type]  # 쓰는 메서드만 구현
            directory=self.directory,
            discord=self.discord,  # type: ignore[arg-type]  # 쓰는 메서드만 구현
            clock=self.clock,
            vacations=self.vacations,
        )

    def queue(self, kind: DmKind = DmKind.QR_MISSING, attempts: int = 1) -> DmJob:
        """히스토리 없는 입실 점검 DM (T94 ③)."""
        job = DmJob(
            f"dm-entry-{len(self.deliveries.dms)}",
            COHORT,
            STUDENT,
            None,
            attempts,
            NOW,
            notice=kind.value,
            day=DAY,
            at=NOW,
        )
        self.deliveries.dms.append(job)
        return job

    def queue_history(self, type_: HistoryType, attempts: int = 1) -> DmJob:
        record = HistoryRecord(
            id=uuid.uuid4(),
            cohort_id=COHORT,
            student_id=STUDENT,
            attend_date=DAY,
            type=type_,
            occurred_at=NOW,
        )
        self.histories.rows[record.id] = record
        job = DmJob(f"dm-{record.id}", COHORT, STUDENT, record.id, attempts, NOW)
        self.deliveries.dms.append(job)
        return job


async def test_sends_fixed_text_and_records_it() -> None:
    world = World()
    job = world.queue()
    summary = await world.sender().run()
    assert world.deliveries.dms_enqueued_for == [DAY]
    assert summary.results == {"SENT": 1}
    ((user_id, content),) = world.discord.sent if world.discord else []
    assert user_id == "D-1"
    assert content.startswith("## [오즈코딩스쿨 2026.12.22(화) 출결 안내]\n\n홍길동 님, 곧 금일")
    assert world.deliveries.dm_contents == [(job.id, content)]
    assert world.deliveries.finished == [(job.id, SendOutcome(DeliveryStatus.SENT), None, None)]


async def test_console_records_without_sending() -> None:
    world = World(discord=None)
    job = world.queue()
    await world.sender().run()
    assert world.deliveries.finished == [
        (job.id, SendOutcome(DeliveryStatus.SENT), None, CONSOLE_MESSAGE_ID)
    ]
    assert len(world.deliveries.dm_contents) == 1


@pytest.mark.parametrize(
    ("setup", "expected"),
    [
        ("off", SendOutcome(DeliveryStatus.CANCELLED, "dm_off")),
        ("kind_off", SendOutcome(DeliveryStatus.CANCELLED, "dm_off")),
        ("no_settings", SendOutcome(DeliveryStatus.CANCELLED, "dm_off")),
        ("next_day", SendOutcome(DeliveryStatus.CANCELLED, "day_passed")),
        ("deleted", SendOutcome(DeliveryStatus.CANCELLED, "history_missing")),
        ("not_dm", SendOutcome(DeliveryStatus.CANCELLED, "not_dm")),
        ("no_discord", SendOutcome(DeliveryStatus.FAILED, "no_discord_id")),
    ],
)
async def test_not_sent(setup: str, expected: SendOutcome) -> None:
    world = World()
    if setup == "not_dm":
        world.queue_history(HistoryType.ZEP_ENTERED)
    elif setup == "deleted":
        world.queue_history(HistoryType.DAILY_BREAK_OVER)
    else:
        world.queue()
    if setup == "off":
        world.settings.value = AttendanceSettings(cohort_id=COHORT)
    elif setup == "kind_off":
        world.settings.value = AttendanceSettings(
            cohort_id=COHORT, student_dm_enabled=True, dm_kinds_off=(DmKind.QR_MISSING,)
        )
    elif setup == "no_settings":
        world.settings.value = None
    elif setup == "next_day":
        world.clock.set(datetime(2026, 12, 23, 0, 0, tzinfo=KST))
    elif setup == "deleted":
        world.histories.rows.clear()
    elif setup == "no_discord":
        world.directory.discord_id = None
    await world.sender().run()
    assert world.discord is not None
    assert world.discord.sent == []
    assert [f[1] for f in world.deliveries.finished] == [expected]


async def test_failures_use_same_rules_as_slack() -> None:
    world = World()
    assert world.discord is not None
    world.discord.fail = ["dm_blocked", "http_502"]
    world.queue()
    world.queue()
    await world.sender().run()
    assert [f[1] for f in world.deliveries.finished] == [
        SendOutcome(DeliveryStatus.FAILED, "dm_blocked"),
        SendOutcome(DeliveryStatus.FAILED, "http_502"),
    ]
    assert world.deliveries.dm_contents == []


def over_limit_break(decision: WarningDecision) -> IntervalRow:
    return IntervalRow(
        id=uuid.uuid4(),
        kind=BreakKind.CAMERA_OFF,
        started_at=datetime(2026, 12, 22, 14, tzinfo=KST),
        start=None,
        ended_at=datetime(2026, 12, 22, 14, 30, tzinfo=KST),
        minutes=30,
        over_limit_at=datetime(2026, 12, 22, 14, 15, tzinfo=KST),
        warning_decision=decision,
    )


def queue_notice(
    world: World, type_: HistoryType, notice: str | None, interval: IntervalRow
) -> DmJob:
    record = HistoryRecord(
        id=uuid.uuid4(),
        cohort_id=COHORT,
        student_id=STUDENT,
        attend_date=DAY,
        type=type_,
        occurred_at=NOW,
        interval=interval,
    )
    world.histories.rows[record.id] = record
    job = DmJob(f"dm-{record.id}", COHORT, STUDENT, record.id, 1, NOW, notice)
    world.deliveries.dms.append(job)
    return job


async def test_warning_confirmed_is_second_notice_of_over_limit() -> None:
    world = World()
    queue_notice(
        world,
        HistoryType.BREAK_OVER_LIMIT,
        DmKind.WARNING_CONFIRMED.value,
        over_limit_break(WarningDecision.WARNED),
    )
    assert (await world.sender().run()).results == {"SENT": 1}
    ((_, content),) = world.discord.sent if world.discord else []
    assert "출결 경고 부여 확정 안내" in content


@pytest.mark.parametrize("decision", [WarningDecision.PENDING, WarningDecision.NO_SANCTION])
async def test_warning_confirmed_needs_warned_break(decision: WarningDecision) -> None:
    world = World()
    job = queue_notice(
        world,
        HistoryType.BREAK_OVER_LIMIT,
        DmKind.WARNING_CONFIRMED.value,
        over_limit_break(decision),
    )
    await world.sender().run()
    assert world.deliveries.finished == [
        (job.id, SendOutcome(DeliveryStatus.CANCELLED, "not_dm"), None, None)
    ]


async def test_warning_dms_follow_their_switches() -> None:
    world = World()
    world.settings.value = AttendanceSettings(
        cohort_id=COHORT,
        student_dm_enabled=True,
        dm_kinds_off=(DmKind.WARNING_CONFIRMED, DmKind.OUTING_TARGET),
    )
    warned = over_limit_break(WarningDecision.WARNED)
    first = queue_notice(
        world, HistoryType.BREAK_OVER_LIMIT, DmKind.WARNING_CONFIRMED.value, warned
    )
    second = queue_notice(world, HistoryType.BREAK_OVER_LIMIT, DmKind.OUTING_TARGET.value, warned)
    await world.sender().run()
    cancelled = SendOutcome(DeliveryStatus.CANCELLED, "dm_off")
    assert world.deliveries.finished == [
        (first.id, cancelled, None, None),
        (second.id, cancelled, None, None),
    ]


async def test_outing_target_dm() -> None:
    world = World()
    queue_notice(
        world,
        HistoryType.BREAK_OVER_LIMIT,
        DmKind.OUTING_TARGET.value,
        over_limit_break(WarningDecision.WARNED),
    )
    await world.sender().run()
    ((_, content),) = world.discord.sent if world.discord else []
    assert "출결 정정 처리 예정 안내" in content


async def test_outing_target_dm_needs_warned_break() -> None:
    """외출 처리 예정은 1회 초과 히스토리에 붙고 그 휴식이 경고 처리일 때만 (T94 ④)."""
    world = World()
    job = queue_notice(
        world,
        HistoryType.BREAK_OVER_LIMIT,
        DmKind.OUTING_TARGET.value,
        over_limit_break(WarningDecision.NO_SANCTION),
    )
    await world.sender().run()
    assert world.deliveries.finished == [
        (job.id, SendOutcome(DeliveryStatus.CANCELLED, "not_dm"), None, None)
    ]


@pytest.mark.parametrize("notice", [DmKind.OUTING_TARGET.value, None])
async def test_history_less_dm_only_for_entry_checks(notice: str | None) -> None:
    """히스토리 없는 DM은 입실 점검 종류만 보낸다 (예전 외출 처리 대상 행 등은 취소)."""
    world = World()
    job = DmJob("dm-x", COHORT, STUDENT, None, 1, NOW, notice=notice, day=DAY, at=NOW)
    world.deliveries.dms.append(job)
    await world.sender().run()
    assert world.deliveries.finished == [
        (job.id, SendOutcome(DeliveryStatus.CANCELLED, "not_dm"), None, None)
    ]


# ---------------------------------------------------------------- 미퇴실 자동 결석 DM (R-4, T89)


def queue_no_checkout(
    world: World, *, until: datetime | None, type_: HistoryType = HistoryType.NO_CHECKOUT
) -> DmJob:
    """어제 미퇴실 히스토리를 오늘 09:00에 보내는 DM."""
    record = HistoryRecord(
        id=uuid.uuid4(),
        cohort_id=COHORT,
        student_id=STUDENT,
        attend_date=date(2026, 12, 21),
        type=type_,
        occurred_at=datetime(2026, 12, 21, 23, 59, tzinfo=KST),
    )
    world.histories.rows[record.id] = record
    job = DmJob(
        f"dm-{record.id}",
        COHORT,
        STUDENT,
        record.id,
        1,
        NOW,
        notice=DmKind.NO_CHECKOUT,
        until=until,
    )
    world.deliveries.dms.append(job)
    return job


async def test_no_checkout_dm_sends_previous_day_within_window() -> None:
    world = World(clock=FixedClock(datetime(2026, 12, 22, 9, 10, tzinfo=KST)))
    job = queue_no_checkout(world, until=datetime(2026, 12, 22, 9, 30, tzinfo=KST))
    await world.sender().run()
    ((_, content),) = world.discord.sent if world.discord else []
    assert "홍길동 님, 2026.12.21(월)에 HRD-Net 앱에서 퇴실 QR 스캔을 하지않아" in content
    assert world.deliveries.finished == [(job.id, SendOutcome(DeliveryStatus.SENT), None, None)]


@pytest.mark.parametrize(
    ("until", "type_", "dm_off", "reason"),
    [
        (datetime(2026, 12, 22, 9, 30, tzinfo=KST), HistoryType.NO_CHECKOUT, False, "too_late"),
        (None, HistoryType.NO_CHECKOUT, False, "too_late"),
        (datetime(2026, 12, 22, 11, tzinfo=KST), HistoryType.READY, False, "not_dm"),
        (datetime(2026, 12, 22, 11, tzinfo=KST), HistoryType.NO_CHECKOUT, True, "dm_off"),
    ],
)
async def test_no_checkout_dm_cancelled(
    until: datetime | None, type_: HistoryType, dm_off: bool, reason: str
) -> None:
    world = World(clock=FixedClock(datetime(2026, 12, 22, 9, 31, tzinfo=KST)))
    if dm_off:
        world.settings.value = AttendanceSettings(
            cohort_id=COHORT, student_dm_enabled=True, dm_kinds_off=(DmKind.NO_CHECKOUT,)
        )
    job = queue_no_checkout(world, until=until, type_=type_)
    await world.sender().run()
    assert world.deliveries.finished == [
        (job.id, SendOutcome(DeliveryStatus.CANCELLED, reason), None, None)
    ]


async def test_manual_resend_is_sent_after_the_day() -> None:
    """운영진 [다시 보내기]한 DM은 날이 지나도 보낸다 (T97 ④)."""
    world = World()
    job = world.queue()
    world.deliveries.dms[0] = replace(job, manual=True)
    world.clock.set(datetime(2026, 12, 23, 9, 0, tzinfo=KST))
    assert (await world.sender().run()).results == {"SENT": 1}


@pytest.mark.parametrize("history", [False, True])
async def test_dm_on_approved_vacation_day_is_cancelled(history: bool) -> None:
    """입실 점검 DM과 히스토리 DM 모두 승인된 휴가 날이면 보내지 않는다 (VA-3c-1, V17)."""
    world = World()
    if history:
        world.queue_history(HistoryType.DAILY_BREAK_OVER)
    else:
        world.queue()
    world.vacations.days.add((STUDENT, DAY))
    await world.sender().run()
    assert world.discord is not None
    assert world.discord.sent == []
    assert [f[1] for f in world.deliveries.finished] == [
        SendOutcome(DeliveryStatus.CANCELLED, "vacation_day")
    ]
