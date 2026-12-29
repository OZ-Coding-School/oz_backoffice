"""출결 Slack 알림 발송 서비스 (AT-13a·재설계 R-3a, decisions T21·T58·T86·T87)."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from typing import Any

import pytest

from app.contexts.attendance.application.alert_sender import AlertSender
from app.contexts.attendance.application.roster import RosterLink, RosterStudent
from app.contexts.attendance.application.settings_service import (
    AlertStaff,
    AlertStaffMember,
    AttendanceCohort,
)
from app.contexts.attendance.domain.alerts import DONE_COLOR, PENDING_COLOR
from app.contexts.attendance.domain.delivery import (
    MAX_SEND_ATTEMPTS,
    RETRY_AFTER,
    AlertJob,
    SendOutcome,
    SummaryJob,
    UpdateJob,
)
from app.contexts.attendance.domain.enums import (
    BreakKind,
    DeliveryStatus,
    HistoryType,
    SlackAlertKind,
    WarningDecision,
)
from app.contexts.attendance.domain.history_record import HistoryRecord
from app.contexts.attendance.domain.messaging import MessagingError, PostedMessage
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.attendance.domain.state import IntervalRow
from app.contexts.attendance.domain.summaries import EndSummaryData, OutingRow
from app.core.clock import FixedClock
from app.shared.time import KST
from tests.fakes.attendance import FakeDeliveries, FakeVacationDays

pytestmark = pytest.mark.unit

COHORT = uuid.uuid4()
STUDENT = uuid.uuid4()
DAY = date(2026, 12, 10)
NOW = datetime(2026, 12, 10, 14, 0, tzinfo=KST)


@dataclass
class FakeHistories:
    rows: dict[uuid.UUID, HistoryRecord] = field(default_factory=dict)
    limit: int | None = 70
    warnings: int = 2
    asked: list[tuple[date, date]] = field(default_factory=list)

    async def get_history(
        self, cohort_id: uuid.UUID, history_id: uuid.UUID, *, lock: bool = False
    ) -> HistoryRecord | None:
        return self.rows.get(history_id)

    async def day_intervals(self, student_id: uuid.UUID, day: date) -> list[IntervalRow]:
        return [r.interval for r in self.rows.values() if r.interval is not None]

    async def daily_break_limit(self, student_id: uuid.UUID, day: date) -> int | None:
        return self.limit

    async def warning_count(self, student_id: uuid.UUID, start: date, end: date) -> int:
        self.asked.append((start, end))
        return self.warnings


@dataclass
class FakeSettings:
    value: AttendanceSettings | None = None

    async def get_by_cohort(self, cohort_id: uuid.UUID) -> AttendanceSettings | None:
        return self.value


DECIDER = uuid.uuid4()


@dataclass
class FakeDirectory:
    channel: str | None = "C-ALERT"

    async def cohort(self, cohort_id: uuid.UUID) -> AttendanceCohort | None:
        return AttendanceCohort(
            cohort_id=cohort_id,
            bootcamp_id=uuid.uuid4(),
            slack_channel_id=self.channel,
            bootcamp_code="AIG",
            cohort_number=7,
            bootcamp_name="AI 개발",
        )

    async def alert_staff(self, cohort_id: uuid.UUID) -> AlertStaff:
        return AlertStaff(
            assistants=(
                AlertStaffMember(employee_id=uuid.uuid4(), name="조교", slack_member_id="U1"),
                AlertStaffMember(employee_id=uuid.uuid4(), name="새 조교", slack_member_id=None),
            ),
            managers=(
                AlertStaffMember(employee_id=uuid.uuid4(), name="매니저", slack_member_id="U9"),
            ),
        )

    async def roster(self, cohort_id: uuid.UUID) -> list[RosterStudent]:
        return [RosterStudent(STUDENT, "홍길동", "IN_PROGRESS", RosterLink())]

    async def staff_member(self, user_id: uuid.UUID) -> AlertStaffMember | None:
        if user_id == DECIDER:
            return AlertStaffMember(employee_id=uuid.uuid4(), name="김조교", slack_member_id="U7")
        return None


@dataclass
class FakePoster:
    fail: list[str] = field(default_factory=list)
    posts: list[tuple[str, str, list[dict[str, Any]]]] = field(default_factory=list)
    edits: list[tuple[str, str, list[dict[str, Any]]]] = field(default_factory=list)
    colors: list[str | None] = field(default_factory=list)

    async def post(
        self, channel_id: str, text: str, blocks: list[dict[str, Any]], color: str | None = None
    ) -> PostedMessage:
        if self.fail:
            raise MessagingError(self.fail.pop(0))
        self.posts.append((channel_id, text, blocks))
        self.colors.append(color)
        return PostedMessage(channel_id=channel_id, ts="1765.1")

    async def update(
        self,
        channel_id: str,
        ts: str,
        text: str,
        blocks: list[dict[str, Any]],
        color: str | None = None,
    ) -> None:
        if self.fail:
            raise MessagingError(self.fail.pop(0))
        self.edits.append((channel_id, ts, blocks))
        self.colors.append(color)


def history(**values: Any) -> HistoryRecord:
    base: dict[str, Any] = {
        "id": uuid.uuid4(),
        "cohort_id": COHORT,
        "student_id": STUDENT,
        "attend_date": DAY,
        "type": HistoryType.DAILY_BREAK_OVER,
        "occurred_at": NOW - timedelta(hours=3),
    }
    return HistoryRecord(**(base | values))


@dataclass
class World:
    deliveries: FakeDeliveries = field(default_factory=FakeDeliveries)
    histories: FakeHistories = field(default_factory=FakeHistories)
    settings: FakeSettings = field(
        default_factory=lambda: FakeSettings(
            AttendanceSettings(cohort_id=COHORT, slack_alerts_enabled=True)
        )
    )
    directory: FakeDirectory = field(default_factory=FakeDirectory)
    poster: FakePoster = field(default_factory=FakePoster)
    clock: FixedClock = field(default_factory=lambda: FixedClock(NOW))
    vacations: FakeVacationDays = field(default_factory=FakeVacationDays)

    def sender(self) -> AlertSender:
        return AlertSender(
            deliveries=self.deliveries,
            histories=self.histories,  # type: ignore[arg-type]  # 쓰는 메서드만 구현
            settings=self.settings,  # type: ignore[arg-type]  # 쓰는 메서드만 구현
            directory=self.directory,
            poster=self.poster,
            clock=self.clock,
            frontend_base_url="https://bo.example/",
            vacations=self.vacations,
        )

    def queue(self, record: HistoryRecord, attempts: int = 1) -> AlertJob:
        self.histories.rows[record.id] = record
        job = AlertJob(
            id=f"d-{record.id}",
            cohort_id=COHORT,
            history_id=record.id,
            attempts=attempts,
            claimed_at=NOW,
        )
        self.deliveries.alerts.append(job)
        return job


async def test_sends_to_bootcamp_channel_with_assistant_tags_and_link() -> None:
    world = World()
    record = history()
    job = world.queue(record)
    summary = await world.sender().run()

    assert world.deliveries.enqueued_for == [DAY]
    assert summary.results == {"SENT": 1}
    ((channel, text, blocks),) = world.poster.posts
    assert channel == "C-ALERT"
    assert text == "1일 휴식 제한 초과 알림 | AI 개발 7기 홍길동"
    head, target, total = blocks[0]["text"]["text"].split("\n")
    assert head == "⚠️ *1일 휴식 제한 초과 알림*  <@U1>"  # 휴식 알림은 조교만 (T86 ②)
    assert target == "• 대상: AI 개발 7기 홍길동"
    assert total == "• 금일 휴식 시간 누계: 0분 (일일 휴식 제한 기준 - 70분)"  # 일자 행 제한
    assert world.poster.colors == [PENDING_COLOR]
    assert blocks[1]["elements"][-1]["url"] == (
        f"https://bo.example/admin/attendance/students/{record.student_id}"
        f"?cohort={COHORT}&date={record.attend_date.isoformat()}&history={record.id}"
    )
    assert world.deliveries.finished == [
        (job.id, SendOutcome(DeliveryStatus.SENT), "C-ALERT", "1765.1")
    ]
    assert world.histories.asked == []  # 경고 수는 1회 초과 알림만 센다
    # 보낸 메시지와 태그 이름을 발송 행에 그대로 남긴다 (T96)
    ((stored_id, stored),) = world.deliveries.slack_contents
    assert stored_id == job.id
    assert (stored.text, stored.blocks, stored.color) == (text, blocks, PENDING_COLOR)
    assert stored.mention_names == {"U1": "조교", "U9": "매니저"}


async def test_absence_target_tags_managers_too() -> None:
    world = World()
    world.queue(history(type=HistoryType.ABSENCE_TARGET))
    await world.sender().run()
    ((_, _, blocks),) = world.poster.posts
    assert blocks[0]["text"]["text"].split("\n")[0] == (
        "⚠️ *훈련 불참 누적으로 인한 결석 처리 대상자 알림*  <@U1> <@U9>"
    )


async def test_over_limit_counts_month_warnings() -> None:
    world = World()
    interval = IntervalRow(
        id=uuid.uuid4(),
        kind=BreakKind.CAMERA_OFF,
        started_at=NOW - timedelta(minutes=20),
        start=None,
    )
    world.queue(history(type=HistoryType.BREAK_OVER_LIMIT, interval=interval, occurred_at=NOW))
    await world.sender().run()
    ((_, _, blocks),) = world.poster.posts
    assert blocks[0]["text"]["text"].split("\n")[2:] == [
        "• 휴식 시작: 13:40",
        "• 경과 시간: 20분 (휴식 제한 기준 - 20분)",
        "• 12월 누적 경고 횟수: 2회",
    ]
    assert world.histories.asked == [(date(2026, 12, 1), date(2026, 12, 31))]


async def test_no_day_row_uses_on_time_daily_limit() -> None:
    world = World()
    world.histories.limit = None
    world.queue(history())
    await world.sender().run()
    ((_, _, blocks),) = world.poster.posts
    assert "(일일 휴식 제한 기준 - 80분)" in blocks[0]["text"]["text"]


@pytest.mark.parametrize(
    ("setup", "expected"),
    [
        ("off", SendOutcome(DeliveryStatus.CANCELLED, "alerts_off")),
        ("kind_off", SendOutcome(DeliveryStatus.CANCELLED, "alerts_off")),
        ("not_alert", SendOutcome(DeliveryStatus.CANCELLED, "not_alert")),
        ("no_settings", SendOutcome(DeliveryStatus.CANCELLED, "alerts_off")),
        ("next_day", SendOutcome(DeliveryStatus.CANCELLED, "day_passed")),
        ("no_channel", SendOutcome(DeliveryStatus.FAILED, "no_channel")),
        ("deleted", SendOutcome(DeliveryStatus.CANCELLED, "history_missing")),
    ],
)
async def test_not_sent(setup: str, expected: SendOutcome) -> None:
    world = World()
    world.queue(history())
    if setup == "off":
        world.settings.value = AttendanceSettings(cohort_id=COHORT)
    elif setup == "kind_off":
        world.settings.value = AttendanceSettings(
            cohort_id=COHORT,
            slack_alerts_enabled=True,
            slack_alert_kinds_off=(SlackAlertKind.DAILY_BREAK_OVER,),
        )
    elif setup == "not_alert":
        world.histories.rows.clear()
        world.queue(history(type=HistoryType.ZEP_ENTERED))
        world.deliveries.alerts.pop(0)
    elif setup == "no_settings":
        world.settings.value = None
    elif setup == "next_day":
        world.clock.set(datetime(2026, 12, 11, 0, 0, tzinfo=KST))
    elif setup == "no_channel":
        world.directory.channel = None
    else:
        world.histories.rows.clear()
    await world.sender().run()
    assert world.poster.posts == []
    assert [f[1] for f in world.deliveries.finished] == [expected]


async def test_late_on_same_day_is_still_sent() -> None:
    world = World()
    world.queue(history())
    world.clock.set(datetime(2026, 12, 10, 23, 59, tzinfo=KST))
    assert (await world.sender().run()).results == {"SENT": 1}


async def test_failures_are_classified() -> None:
    world = World()
    world.poster.fail = ["ratelimited", "network_error", "not_in_channel", "ratelimited"]
    world.queue(history())
    world.queue(history())
    world.queue(history())
    world.queue(history(), attempts=MAX_SEND_ATTEMPTS)
    summary = await world.sender().run()
    assert [f[1] for f in world.deliveries.finished] == [
        SendOutcome(DeliveryStatus.PENDING, "ratelimited", NOW + RETRY_AFTER),
        SendOutcome(DeliveryStatus.FAILED, "network_error"),
        SendOutcome(DeliveryStatus.FAILED, "not_in_channel"),
        SendOutcome(DeliveryStatus.FAILED, "ratelimited"),
    ]
    assert summary.results == {"PENDING": 1, "FAILED": 3}
    assert len(world.deliveries.slack_contents) == 4  # 보내려던 메시지도 남긴다


async def test_updates_redraw_current_state() -> None:
    world = World()
    record = history()
    world.histories.rows[record.id] = record
    job = UpdateJob(
        id="d1",
        cohort_id=COHORT,
        history_id=record.id,
        channel_id="C-ALERT",
        ts="1765.1",
        attempts=1,
        claimed_until=NOW,
    )
    world.deliveries.updates.append(job)
    summary = await world.sender().run()
    assert summary.updated == 1
    ((channel, ts, blocks),) = world.poster.edits
    assert (channel, ts) == ("C-ALERT", "1765.1")
    assert blocks[0]["text"]["text"].startswith("⚠️ *1일 휴식 제한 초과 알림*")
    assert world.poster.colors == [PENDING_COLOR]
    assert world.deliveries.update_results == [("d1", None, None)]
    ((_, stored),) = world.deliveries.slack_contents
    assert stored.blocks == blocks


async def test_update_failure_retries_then_gives_up() -> None:
    world = World()
    record = history()
    world.histories.rows[record.id] = record
    for attempts in (1, 5):
        world.deliveries.updates.append(
            UpdateJob("d1", COHORT, record.id, "C-ALERT", "1765.1", attempts, NOW)
        )
    world.poster.fail = ["message_not_found", "message_not_found"]
    summary = await world.sender().run()
    assert summary.update_failed == 2
    assert world.deliveries.update_results == [
        ("d1", "message_not_found", NOW + RETRY_AFTER),
        ("d1", "message_not_found", None),
    ]
    assert world.deliveries.slack_contents == []  # 못 고쳤으면 예전 메시지를 둔다


async def test_decided_over_limit_is_drawn_done_with_decider() -> None:
    """경고 결정 뒤 고치기: ✅·초록, 처리 줄에 처리자 Slack 태그 (T88 ④)."""
    world = World()
    interval = IntervalRow(
        id=uuid.uuid4(),
        kind=BreakKind.CAMERA_OFF,
        started_at=NOW - timedelta(minutes=20),
        start=None,
        over_limit_at=NOW,
        warning_decision=WarningDecision.WARNED,
        warning_reason="자동",
        decided_by_id=DECIDER,
        decided_at=NOW,
    )
    record = history(type=HistoryType.BREAK_OVER_LIMIT, interval=interval, occurred_at=NOW)
    world.histories.rows[record.id] = record
    world.deliveries.updates.append(
        UpdateJob(
            id="d1",
            cohort_id=COHORT,
            history_id=record.id,
            channel_id="C-ALERT",
            ts="1765.1",
            attempts=1,
            claimed_until=NOW,
        )
    )
    await world.sender().run()
    ((_, _, blocks),) = world.poster.edits
    lines = blocks[0]["text"]["text"].split("\n")
    assert lines[0].startswith("✅ *1회 휴식 제한 초과 알림*")
    assert lines[-2:] == ["• 처리: 경고 처리", "• 처리일시: 12.10 14:00 (<@U7>)"]
    assert world.poster.colors == [DONE_COLOR]
    ((_, stored),) = world.deliveries.slack_contents
    assert stored.mention_names["U7"] == "김조교"  # 처리자 태그 이름도


# ---------------------------------------------------------------- 기수 × 날짜 요약 (R-4, T89)


@dataclass
class FakeSummaryQueue:
    jobs: list[SummaryJob] = field(default_factory=list)

    async def enqueue_end_summary(
        self, cohort_id: uuid.UUID, day: date, *, due_at: datetime, until: datetime, now: datetime
    ) -> bool:
        return False

    async def enqueue_no_checkout(
        self, cohort_id: uuid.UUID, day: date, *, due_at: datetime, until: datetime, now: datetime
    ) -> int:
        return 0

    async def claim_summary(self, now: datetime) -> SummaryJob | None:
        return self.jobs.pop(0) if self.jobs else None


@dataclass
class FakeSummaryStore:
    data: EndSummaryData = field(default_factory=EndSummaryData)
    students: list[uuid.UUID] = field(default_factory=list)

    async def end_summary(self, cohort_id: uuid.UUID, day: date) -> EndSummaryData:
        return self.data

    async def history_students(
        self, cohort_id: uuid.UUID, history_ids: Sequence[uuid.UUID]
    ) -> list[uuid.UUID]:
        return self.students


def summary_job(
    kind: SlackAlertKind, *, until: datetime = NOW + timedelta(minutes=30)
) -> SummaryJob:
    return SummaryJob(
        id=f"s-{kind}",
        cohort_id=COHORT,
        notice=kind.value,
        day=DAY,
        until=until,
        history_ids=(uuid.uuid4(),),
        attempts=1,
        claimed_at=NOW,
    )


def summary_sender(world: World, queue: FakeSummaryQueue, store: FakeSummaryStore) -> AlertSender:
    return AlertSender(
        deliveries=world.deliveries,
        histories=world.histories,  # type: ignore[arg-type]  # 쓰는 메서드만 구현
        settings=world.settings,  # type: ignore[arg-type]  # 쓰는 메서드만 구현
        directory=world.directory,
        poster=world.poster,
        clock=world.clock,
        frontend_base_url="https://bo.example/",
        summary_queue=queue,
        summary_store=store,
        vacations=world.vacations,
    )


async def test_end_summary_tags_assistants_and_managers() -> None:
    world = World()
    store = FakeSummaryStore(
        EndSummaryData(
            outing=(OutingRow(student_id=STUDENT, over_limit_count=1, monthly_warnings=2),)
        )
    )
    queue = FakeSummaryQueue([summary_job(SlackAlertKind.END_SUMMARY)])
    summary = await summary_sender(world, queue, store).run()
    assert summary.results == {"SENT": 1}
    ((channel, _, blocks),) = world.poster.posts
    lines = blocks[0]["text"]["text"].split("\n")
    assert channel == "C-ALERT"
    assert lines[0] == "📋 *AI 개발 7기 2026.12.10(목) 출결 특이사항 정리*  <@U1> <@U9>"
    assert lines[2] == (
        f"  • <https://bo.example/admin/attendance/students/{STUDENT}"
        f"?cohort={COHORT}&date=2026-12-10|홍길동>"
    )
    assert world.poster.colors == [PENDING_COLOR]
    assert world.deliveries.finished == [
        ("s-END_SUMMARY", SendOutcome(DeliveryStatus.SENT), "C-ALERT", "1765.1")
    ]


async def test_empty_end_summary_is_still_sent() -> None:
    world = World()
    queue = FakeSummaryQueue([summary_job(SlackAlertKind.END_SUMMARY)])
    await summary_sender(world, queue, FakeSummaryStore()).run()
    ((_, _, blocks),) = world.poster.posts
    assert blocks[0]["text"]["text"].endswith("\n• 특이사항 없음")
    assert world.poster.colors == [DONE_COLOR]


async def test_no_checkout_share_uses_duplicate_name_suffix() -> None:
    world = World()
    other = uuid.uuid4()
    world.directory = DuplicateDirectory(other=other)
    queue = FakeSummaryQueue([summary_job(SlackAlertKind.NO_CHECKOUT_SHARE)])
    await summary_sender(world, queue, FakeSummaryStore(students=[other, STUDENT])).run()
    ((_, _, blocks),) = world.poster.posts
    lines = blocks[0]["text"]["text"].split("\n")
    assert lines[0] == "📋 *AI 개발 7기 2026.12.10(목) 미퇴실자 공유*  <@U1> <@U9>"
    assert [line.rsplit("|", 1)[1] for line in lines[1:]] == ["홍길동A>", "홍길동B>"]


@dataclass
class DuplicateDirectory(FakeDirectory):
    other: uuid.UUID = field(default_factory=uuid.uuid4)

    async def roster(self, cohort_id: uuid.UUID) -> list[RosterStudent]:
        return [
            RosterStudent(
                STUDENT, "홍길동", "IN_PROGRESS", RosterLink(zep_nickname="AIG_07_홍길동A")
            ),
            RosterStudent(
                self.other, "홍길동", "IN_PROGRESS", RosterLink(zep_nickname="AIG_07_홍길동B")
            ),
        ]


@pytest.mark.parametrize(
    ("setup", "expected"),
    [
        ("alerts_off", SendOutcome(DeliveryStatus.CANCELLED, "alerts_off")),
        ("kind_off", SendOutcome(DeliveryStatus.CANCELLED, "alerts_off")),
        ("too_late", SendOutcome(DeliveryStatus.CANCELLED, "too_late")),
        ("no_channel", SendOutcome(DeliveryStatus.FAILED, "no_channel")),
        ("no_targets", SendOutcome(DeliveryStatus.CANCELLED, "no_targets")),
        ("not_summary", SendOutcome(DeliveryStatus.CANCELLED, "not_alert")),
    ],
)
async def test_summary_not_sent(setup: str, expected: SendOutcome) -> None:
    world = World()
    kind = SlackAlertKind.NO_CHECKOUT_SHARE
    until = NOW + timedelta(minutes=30)
    store = FakeSummaryStore(students=[STUDENT])
    match setup:
        case "alerts_off":
            world.settings.value = AttendanceSettings(cohort_id=COHORT)
        case "kind_off":
            world.settings.value = AttendanceSettings(
                cohort_id=COHORT, slack_alerts_enabled=True, slack_alert_kinds_off=(kind,)
            )
        case "too_late":
            until = NOW - timedelta(seconds=1)
        case "no_channel":
            world.directory.channel = None
        case "no_targets":
            store.students = []
        case "not_summary":
            kind = SlackAlertKind.BREAK_OVER_LIMIT
    job = summary_job(kind, until=until)
    await summary_sender(world, FakeSummaryQueue([job]), store).run()
    assert world.poster.posts == []
    assert world.deliveries.finished == [(job.id, expected, None, None)]


async def test_manual_resend_is_sent_after_the_day() -> None:
    """운영진 [다시 보내기]한 건은 날이 지나도 보낸다 (T97 ④)."""
    world = World()
    job = world.queue(history())
    world.deliveries.alerts[0] = replace(job, manual=True)
    world.clock.set(datetime(2026, 12, 11, 9, 0, tzinfo=KST))
    assert (await world.sender().run()).results == {"SENT": 1}


async def test_manual_summary_resend_is_sent_after_until() -> None:
    world = World()
    job = replace(
        summary_job(SlackAlertKind.NO_CHECKOUT_SHARE, until=NOW - timedelta(hours=1)), manual=True
    )
    await summary_sender(world, FakeSummaryQueue([job]), FakeSummaryStore(students=[STUDENT])).run()
    assert len(world.poster.posts) == 1


async def test_summary_records_students() -> None:
    """요약에 든 수강생을 발송 행에 남긴다 (발송 이력의 해당 인원, T97)."""
    world = World()
    job = summary_job(SlackAlertKind.NO_CHECKOUT_SHARE)
    await summary_sender(world, FakeSummaryQueue([job]), FakeSummaryStore(students=[STUDENT])).run()
    assert world.deliveries.student_ids == {job.id: [STUDENT]}


# ---------------------------------------------------------------- 승인된 휴가 날 (VA-3c-1, V17)


async def test_alert_on_approved_vacation_day_is_cancelled() -> None:
    world = World()
    job = world.queue(history())
    world.vacations.days.add((STUDENT, DAY))
    await world.sender().run()
    assert world.poster.posts == []
    assert world.deliveries.finished == [
        (job.id, SendOutcome(DeliveryStatus.CANCELLED, "vacation_day"), None, None)
    ]
    assert world.vacations.asked == [DAY]


async def test_alert_on_other_day_vacation_is_sent() -> None:
    world = World()
    world.queue(history())
    world.vacations.days.add((STUDENT, DAY + timedelta(days=1)))
    assert (await world.sender().run()).results == {"SENT": 1}


async def test_end_summary_leaves_out_vacation_students() -> None:
    world = World()
    other = uuid.uuid4()
    store = FakeSummaryStore(
        EndSummaryData(
            outing=(
                OutingRow(student_id=STUDENT, over_limit_count=1, monthly_warnings=2),
                OutingRow(student_id=other, over_limit_count=1, monthly_warnings=2),
            )
        )
    )
    world.vacations.days.add((other, DAY))
    job = summary_job(SlackAlertKind.END_SUMMARY)
    await summary_sender(world, FakeSummaryQueue([job]), store).run()
    ((_, _, blocks),) = world.poster.posts
    assert str(other) not in blocks[0]["text"]["text"]
    assert world.deliveries.student_ids == {job.id: [STUDENT]}


async def test_end_summary_with_only_vacation_students_has_nothing_special() -> None:
    world = World()
    store = FakeSummaryStore(
        EndSummaryData(
            outing=(OutingRow(student_id=STUDENT, over_limit_count=1, monthly_warnings=2),)
        )
    )
    world.vacations.days.add((STUDENT, DAY))
    queue = FakeSummaryQueue([summary_job(SlackAlertKind.END_SUMMARY)])
    await summary_sender(world, queue, store).run()
    ((_, _, blocks),) = world.poster.posts
    assert blocks[0]["text"]["text"].endswith("\n• 특이사항 없음")


async def test_no_checkout_share_leaves_out_vacation_students() -> None:
    world = World()
    other = uuid.uuid4()
    world.vacations.days.add((other, DAY))
    job = summary_job(SlackAlertKind.NO_CHECKOUT_SHARE)
    await summary_sender(
        world, FakeSummaryQueue([job]), FakeSummaryStore(students=[STUDENT, other])
    ).run()
    assert world.deliveries.student_ids == {job.id: [STUDENT]}


async def test_no_checkout_share_of_only_vacation_students_is_cancelled() -> None:
    world = World()
    world.vacations.days.add((STUDENT, DAY))
    job = summary_job(SlackAlertKind.NO_CHECKOUT_SHARE)
    await summary_sender(world, FakeSummaryQueue([job]), FakeSummaryStore(students=[STUDENT])).run()
    assert world.poster.posts == []
    assert world.deliveries.finished == [
        (job.id, SendOutcome(DeliveryStatus.CANCELLED, "no_targets"), None, None)
    ]
