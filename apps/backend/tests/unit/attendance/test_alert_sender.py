"""출결 Slack 즉시 알림 발송 서비스 (AT-13a, decisions T21·T58)."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

import pytest

from app.contexts.attendance.application.alert_sender import AlertSender, SummaryPlanner
from app.contexts.attendance.application.roster import RosterLink, RosterStudent
from app.contexts.attendance.application.settings_service import (
    AlertStaff,
    AlertStaffMember,
    AttendanceCohort,
)
from app.contexts.attendance.domain.delivery import (
    MAX_SEND_ATTEMPTS,
    RETRY_AFTER,
    AlertJob,
    SendOutcome,
    SummaryJob,
    UpdateJob,
)
from app.contexts.attendance.domain.enums import (
    CheckResult,
    CheckStatus,
    DeliveryStatus,
    HistoryType,
)
from app.contexts.attendance.domain.history_check import (
    CheckFilter,
    HistoryQuery,
    HistoryRecord,
)
from app.contexts.attendance.domain.messaging import MessagingError, PostedMessage
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.core.clock import FixedClock
from app.shared.time import KST

pytestmark = pytest.mark.unit

COHORT = uuid.uuid4()
STUDENT = uuid.uuid4()
CHECKER = uuid.uuid4()
DAY = date(2026, 12, 10)
NOW = datetime(2026, 12, 10, 14, 0, tzinfo=KST)


@dataclass
class FakeDeliveries:
    alerts: list[AlertJob] = field(default_factory=list)
    summaries: list[SummaryJob] = field(default_factory=list)
    summary_targets: list[tuple[uuid.UUID, date]] = field(default_factory=list)
    updates: list[UpdateJob] = field(default_factory=list)
    finished: list[tuple[str, SendOutcome, str | None, str | None]] = field(default_factory=list)
    update_results: list[tuple[str, str | None, datetime | None]] = field(default_factory=list)
    enqueued_for: list[date] = field(default_factory=list)
    requested: list[uuid.UUID] = field(default_factory=list)

    async def enqueue_alerts(self, day: date, now: datetime) -> int:
        self.enqueued_for.append(day)
        return len(self.alerts)

    async def enqueue_summaries(
        self, targets: Sequence[tuple[uuid.UUID, date]], now: datetime
    ) -> int:
        self.summary_targets.extend(targets)
        return len(targets)

    async def claim_summary(self, now: datetime) -> SummaryJob | None:
        return self.summaries.pop(0) if self.summaries else None

    async def expire_leases(self, now: datetime) -> int:
        return 0

    async def claim_alert(self, now: datetime) -> AlertJob | None:
        return self.alerts.pop(0) if self.alerts else None

    async def finish_alert(
        self,
        job: AlertJob | SummaryJob,
        outcome: SendOutcome,
        *,
        channel_id: str | None,
        ts: str | None,
        now: datetime,
    ) -> None:
        self.finished.append((job.id, outcome, channel_id, ts))

    async def request_updates(self, history_ids: Sequence[uuid.UUID], now: datetime) -> None:
        self.requested.extend(history_ids)

    async def claim_update(self, now: datetime) -> UpdateJob | None:
        return self.updates.pop(0) if self.updates else None

    async def finish_update(
        self, job: UpdateJob, *, error: str | None, retry_at: datetime | None
    ) -> None:
        self.update_results.append((job.id, error, retry_at))


@dataclass
class FakeHistories:
    rows: dict[uuid.UUID, HistoryRecord] = field(default_factory=dict)

    async def get_history(
        self, cohort_id: uuid.UUID, history_id: uuid.UUID, *, lock: bool = False
    ) -> HistoryRecord | None:
        return self.rows.get(history_id)

    def _match(self, query: HistoryQuery) -> list[HistoryRecord]:
        return [
            r
            for r in self.rows.values()
            if (query.start is None or r.attend_date >= query.start)
            and (query.end is None or r.attend_date <= query.end)
        ]

    async def list_histories(
        self, cohort_id: uuid.UUID, query: HistoryQuery
    ) -> list[HistoryRecord]:
        assert query.check == "pending"
        return [
            r for r in self._match(query) if r.needs_check and r.check_status is CheckStatus.PENDING
        ]

    async def count_histories(
        self, cohort_id: uuid.UUID, query: HistoryQuery
    ) -> dict[CheckFilter, int]:
        found = self._match(query)
        pending = [r for r in found if r.needs_check and r.check_status is CheckStatus.PENDING]
        return {"pending": len(pending), "done": 0, "reference": 0}


@dataclass
class FakeSettings:
    value: AttendanceSettings | None = None

    async def get_by_cohort(self, cohort_id: uuid.UUID) -> AttendanceSettings | None:
        return self.value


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

    async def user_names(self, user_ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
        return {CHECKER: "김조교"} if CHECKER in user_ids else {}


@dataclass
class FakePoster:
    fail: list[str] = field(default_factory=list)
    posts: list[tuple[str, str, list[dict[str, Any]]]] = field(default_factory=list)
    edits: list[tuple[str, str, list[dict[str, Any]]]] = field(default_factory=list)

    async def post(self, channel_id: str, text: str, blocks: list[dict[str, Any]]) -> PostedMessage:
        if self.fail:
            raise MessagingError(self.fail.pop(0))
        self.posts.append((channel_id, text, blocks))
        return PostedMessage(channel_id=channel_id, ts="1765.1")

    async def update(
        self, channel_id: str, ts: str, text: str, blocks: list[dict[str, Any]]
    ) -> None:
        if self.fail:
            raise MessagingError(self.fail.pop(0))
        self.edits.append((channel_id, ts, blocks))


def history(**values: Any) -> HistoryRecord:
    base: dict[str, Any] = {
        "id": uuid.uuid4(),
        "cohort_id": COHORT,
        "student_id": STUDENT,
        "attend_date": DAY,
        "type": HistoryType.ZEP_LATE_ENTRY,
        "occurred_at": NOW - timedelta(hours=3),
        "needs_check": True,
        "check_status": CheckStatus.PENDING,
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

    def sender(self) -> AlertSender:
        return AlertSender(
            deliveries=self.deliveries,
            histories=self.histories,  # type: ignore[arg-type]  # 쓰는 메서드만 구현
            settings=self.settings,  # type: ignore[arg-type]  # 쓰는 메서드만 구현
            directory=self.directory,
            poster=self.poster,
            clock=self.clock,
            frontend_base_url="https://bo.example/",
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
    assert text == "ZEP 입실 지연 · 홍길동 (AIG 7기)"
    assert blocks[1]["elements"][0]["text"].endswith("담당: <@U1>")  # 매니저는 태그 안 함
    assert blocks[2]["elements"][-1]["url"] == (
        f"https://bo.example/admin/attendance/corrections?cohort={COHORT}&history={record.id}"
    )
    assert world.deliveries.finished == [
        (job.id, SendOutcome(DeliveryStatus.SENT), "C-ALERT", "1765.1")
    ]


async def test_already_processed_is_sent_with_processed_line() -> None:
    world = World()
    world.queue(
        history(
            check_status=CheckStatus.DONE,
            check_result=CheckResult.NO_CORRECTION,
            checked_by=CHECKER,
            checked_at=NOW,
        )
    )
    await world.sender().run()
    ((_, _, blocks),) = world.poster.posts
    assert blocks[-1]["elements"][0]["text"] == "✅ 정정 불필요 · 김조교 · 12/10(목) 14:00"


@pytest.mark.parametrize(
    ("setup", "expected"),
    [
        ("off", SendOutcome(DeliveryStatus.CANCELLED, "alerts_off")),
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
        SendOutcome(DeliveryStatus.UNCERTAIN, "network_error"),
        SendOutcome(DeliveryStatus.FAILED, "not_in_channel"),
        SendOutcome(DeliveryStatus.FAILED, "ratelimited"),
    ]
    assert summary.results == {"PENDING": 1, "UNCERTAIN": 1, "FAILED": 2}


async def test_updates_redraw_current_state() -> None:
    world = World()
    record = history(
        check_status=CheckStatus.DONE,
        check_result=CheckResult.CORRECTION_REQUESTED,
        checked_by=CHECKER,
        checked_at=NOW,
    )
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
    assert [b["type"] for b in blocks] == ["section", "context", "context"]
    assert world.deliveries.update_results == [("d1", None, None)]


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


SUMMARY_DAY = DAY - timedelta(days=1)  # 12/9(수) 요약을 12/10 08:00에 보낸다
MORNING = datetime(2026, 12, 10, 8, 0, tzinfo=KST)
OTHER = uuid.uuid4()


def summary_world(*records: HistoryRecord) -> World:
    world = World(clock=FixedClock(MORNING))
    for record in records:
        world.histories.rows[record.id] = record
    world.deliveries.summaries.append(
        SummaryJob(id="s-1", cohort_id=COHORT, day=SUMMARY_DAY, attempts=1, claimed_at=MORNING)
    )
    return world


async def test_summary_lists_pending_by_student_and_tags_everyone() -> None:
    late = history(
        attend_date=SUMMARY_DAY,
        type=HistoryType.NO_CHECKOUT,
        occurred_at=datetime(2026, 12, 9, 19, 50, tzinfo=KST),
    )
    entry = history(attend_date=SUMMARY_DAY, occurred_at=datetime(2026, 12, 9, 10, 10, tzinfo=KST))
    done = history(attend_date=SUMMARY_DAY, check_status=CheckStatus.DONE)
    old = history(attend_date=SUMMARY_DAY - timedelta(days=3))
    too_old = history(attend_date=SUMMARY_DAY - timedelta(days=8))
    world = summary_world(late, entry, done, old, too_old)

    summary = await world.sender().run()

    assert summary.summaries == {"SENT": 1}
    ((channel, text, blocks),) = world.poster.posts
    assert channel == "C-ALERT"
    assert text == "출결 아침 요약 · AIG 7기 · 12/9(수) · 확인 대기 2건"
    texts = [b["text"]["text"] if "text" in b else "" for b in blocks]
    assert texts[2] == (
        "*홍길동*\n• ZEP 입실 지연 · 10:10 · 이 시각까지 ZEP 입실·카메라 ON이 없음"
        "\n• 미퇴실 · 19:50 · 퇴실 마감까지 HRD 퇴실 기록 없음"
    )
    contexts = [b["elements"][0]["text"] for b in blocks if b["type"] == "context"]
    assert contexts == [
        "전날 확인 대기 2건 · 수강생 1명",
        "⏳ 지난 미확인 1건 (최근 7일)",
        "담당: <@U1> <@U9>",
    ]
    assert blocks[-1]["elements"][0]["url"] == (
        f"https://bo.example/admin/attendance/histories?cohort={COHORT}&date=2026-12-09"
    )
    assert world.deliveries.finished == [
        ("s-1", SendOutcome(DeliveryStatus.SENT), "C-ALERT", "1765.1")
    ]


async def test_summary_without_anything_says_nothing_special() -> None:
    world = summary_world()
    await world.sender().run()
    ((_, text, blocks),) = world.poster.posts
    assert text.endswith("특이사항 없음")
    assert blocks[1]["text"]["text"] == "✅ 특이사항 없음"
    assert blocks[2]["elements"][0]["text"] == "담당: <@U1> <@U9>"  # 특이사항 없음에도 태그


@pytest.mark.parametrize(
    ("setup", "expected"),
    [
        ("off", SendOutcome(DeliveryStatus.CANCELLED, "alerts_off")),
        ("late", SendOutcome(DeliveryStatus.CANCELLED, "day_passed")),
        ("no_channel", SendOutcome(DeliveryStatus.FAILED, "no_channel")),
    ],
)
async def test_summary_not_sent(setup: str, expected: SendOutcome) -> None:
    world = summary_world()
    if setup == "off":
        world.settings.value = AttendanceSettings(cohort_id=COHORT)
    elif setup == "late":
        world.clock = FixedClock(MORNING + timedelta(days=1))
    else:
        world.directory.channel = None
    await world.sender().run()
    assert not world.poster.posts
    assert world.deliveries.finished == [("s-1", expected, None, None)]


async def test_summary_late_same_day_is_sent() -> None:
    world = summary_world()
    world.clock = FixedClock(MORNING.replace(hour=23, minute=59))
    await world.sender().run()
    assert len(world.poster.posts) == 1


@dataclass
class FakeSummaryDirectory:
    cohorts: list[uuid.UUID]
    holidays: set[date] = field(default_factory=set)

    async def ongoing_cohort_ids(self) -> list[uuid.UUID]:
        return self.cohorts

    async def public_holidays(self, start: date, end: date) -> set[date]:
        return self.holidays


@dataclass
class FakeCohortSettings:
    values: dict[uuid.UUID, AttendanceSettings]

    async def get_by_cohort(self, cohort_id: uuid.UUID) -> AttendanceSettings | None:
        return self.values.get(cohort_id)


@pytest.mark.parametrize(
    ("today", "holidays", "expected"),
    [
        (date(2026, 12, 10), set(), [(COHORT, date(2026, 12, 9))]),  # 목요일 아침: 수요일 요약
        (date(2026, 12, 14), set(), []),  # 월요일 아침: 일요일은 감시일 아님
        (date(2026, 12, 10), {date(2026, 12, 9)}, []),  # 전날이 공휴일
    ],
)
async def test_planner_targets_alert_cohorts_after_monitoring_day(
    today: date, holidays: set[date], expected: list[tuple[uuid.UUID, date]]
) -> None:
    deliveries = FakeDeliveries()
    planner = SummaryPlanner(
        deliveries=deliveries,
        settings=FakeCohortSettings(  # type: ignore[arg-type]  # 쓰는 메서드만 구현
            {
                COHORT: AttendanceSettings(cohort_id=COHORT, slack_alerts_enabled=True),
                OTHER: AttendanceSettings(cohort_id=OTHER),  # 알림 꺼짐
            }
        ),
        directory=FakeSummaryDirectory([COHORT, OTHER, uuid.uuid4()], holidays),
        clock=FixedClock(datetime(today.year, today.month, today.day, 8, tzinfo=KST)),
    )
    assert await planner.enqueue_daily() == len(expected)
    assert deliveries.summary_targets == expected
