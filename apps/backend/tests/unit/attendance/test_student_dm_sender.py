"""수강생 DM 발송·미입실 DM 넣기 (decisions T58 ⑦⑧⑩·T62, 계획 AT-13c-2a)."""

import dataclasses
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

import pytest

from app.contexts.attendance.application.roster import RosterLink, RosterStudent
from app.contexts.attendance.application.student_dm_sender import (
    CONSOLE_MESSAGE_ID,
    NoEntryPlanner,
    StudentDmSender,
)
from app.contexts.attendance.domain.correction import (
    Correction,
    CorrectionRequest,
    CorrectionStatus,
)
from app.contexts.attendance.domain.delivery import DmJob, SendOutcome
from app.contexts.attendance.domain.enums import (
    BreakKind,
    CheckResult,
    CheckStatus,
    DeliveryStatus,
    DmKind,
    HistoryType,
)
from app.contexts.attendance.domain.history_check import HistoryRecord
from app.contexts.attendance.domain.messaging import MessagingError
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.attendance.domain.state import IntervalRow, SlackRef
from app.core.clock import FixedClock
from app.shared.time import KST
from tests.fakes.attendance import FakeDeliveries

pytestmark = pytest.mark.unit

DAY = date(2026, 12, 16)  # 수요일, 기본 일정 10:00~18:50
COHORT, KIM = uuid.uuid4(), uuid.uuid4()
DISCORD_ID = "300000000000000001"


def kst(hour: int, minute: int = 0, day: int = 16) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=KST)


def student(
    student_id: uuid.UUID = KIM, *, discord: str | None = DISCORD_ID, status: str = "ENROLLED"
) -> RosterStudent:
    return RosterStudent(
        student_id=student_id,
        name="김오즈",
        status=status,
        link=RosterLink(discord_user_id=discord),
    )


@dataclass
class FakeSettings:
    value: AttendanceSettings | None = field(
        default_factory=lambda: AttendanceSettings(cohort_id=COHORT, student_dm_enabled=True)
    )

    async def get_by_cohort(self, cohort_id: uuid.UUID) -> AttendanceSettings | None:
        return self.value


@dataclass
class FakeHistories:
    rows: dict[uuid.UUID, HistoryRecord] = field(default_factory=dict)
    intervals: list[IntervalRow] = field(default_factory=list)
    ready: datetime | None = None
    warnings: list[IntervalRow] = field(default_factory=list)

    async def month_warnings(self, student_id: uuid.UUID, day: date) -> list[IntervalRow]:
        return list(self.warnings)

    async def get_history(
        self, cohort_id: uuid.UUID, history_id: uuid.UUID, *, lock: bool = False
    ) -> HistoryRecord | None:
        return self.rows.get(history_id)

    async def ready_at(self, student_id: uuid.UUID, day: date) -> datetime | None:
        return self.ready

    async def day_intervals(self, student_id: uuid.UUID, day: date) -> list[IntervalRow]:
        return list(self.intervals)

    async def history_by_break(
        self, break_id: uuid.UUID, type: HistoryType
    ) -> HistoryRecord | None:
        return next(
            (
                r
                for r in self.rows.values()
                if r.type is type and r.interval is not None and r.interval.id == break_id
            ),
            None,
        )


@dataclass
class FakeCorrections:
    rows: dict[uuid.UUID, Correction] = field(default_factory=dict)

    async def get_correction(
        self, cohort_id: uuid.UUID, correction_id: uuid.UUID, *, lock: bool = False
    ) -> Correction | None:
        return self.rows.get(correction_id)


@dataclass
class FakeDayHistories:
    types: dict[uuid.UUID, set[HistoryType]] = field(default_factory=dict)

    async def history_types(
        self, cohort_id: uuid.UUID, day: date
    ) -> dict[uuid.UUID, set[HistoryType]]:
        return self.types


@dataclass
class FakeDirectory:
    students: list[RosterStudent] = field(default_factory=lambda: [student()])
    cohorts: list[uuid.UUID] = field(default_factory=lambda: [COHORT])
    holidays: set[date] = field(default_factory=set)

    async def roster(self, cohort_id: uuid.UUID) -> list[RosterStudent]:
        return self.students

    async def ongoing_cohort_ids(self) -> list[uuid.UUID]:
        return self.cohorts

    async def public_holidays(self, start: date, end: date) -> set[date]:
        return self.holidays


@dataclass
class FakeDiscord:
    fail: str | None = None
    sent: list[tuple[str, str]] = field(default_factory=list)

    async def send_direct_message(self, user_id: str, content: str) -> None:
        if self.fail:
            raise MessagingError(self.fail)
        self.sent.append((user_id, content))


class Env:
    def __init__(self, now: datetime | None = None, *, console: bool = False) -> None:
        self.deliveries = FakeDeliveries()
        self.histories = FakeHistories()
        self.day_histories = FakeDayHistories()
        self.corrections = FakeCorrections()
        self.settings = FakeSettings()
        self.directory = FakeDirectory()
        self.discord = FakeDiscord()
        self.console = console
        self.clock = FixedClock(now or kst(10, 31))

    async def run(self) -> dict[str, int]:
        sender = StudentDmSender(
            deliveries=self.deliveries,
            histories=self.histories,  # type: ignore[arg-type]  # 쓰는 메서드만 구현
            day_histories=self.day_histories,  # type: ignore[arg-type]
            corrections=self.corrections,  # type: ignore[arg-type]
            settings=self.settings,  # type: ignore[arg-type]
            directory=self.directory,
            discord=None if self.console else self.discord,  # type: ignore[arg-type]
            clock=self.clock,
        )
        return (await sender.run()).results

    def queue(
        self,
        kind: DmKind,
        at: datetime,
        *,
        history: HistoryRecord | None = None,
        break_id: uuid.UUID | None = None,
        expires_at: datetime | None = None,
        attempts: int = 1,
        values: tuple[tuple[str, str], ...] = (),
        correction: Correction | None = None,
    ) -> DmJob:
        if history is not None:
            self.histories.rows[history.id] = history
        if correction is not None:
            self.corrections.rows[correction.id] = correction
        job = DmJob(
            id=uuid.uuid4().hex,
            cohort_id=COHORT,
            student_id=KIM,
            kind=kind,
            at=at,
            history_id=history.id if history else None,
            break_id=break_id,
            expires_at=expires_at,
            attempts=attempts,
            claimed_at=self.clock.now(),
            values=values,
            correction_id=correction.id if correction else None,
        )
        self.deliveries.dms.append(job)
        return job

    def outcome(self) -> SendOutcome:
        ((_, outcome, _, _),) = self.deliveries.finished
        return outcome


def late_history(status: CheckStatus = CheckStatus.PENDING) -> HistoryRecord:
    return HistoryRecord(
        id=uuid.uuid4(),
        cohort_id=COHORT,
        student_id=KIM,
        attend_date=DAY,
        type=HistoryType.ZEP_LATE_ENTRY,
        occurred_at=kst(10, 30),
        needs_check=True,
        check_status=status,
        check_result=CheckResult.NO_CORRECTION if status is CheckStatus.DONE else None,
    )


# ---------------------------------------------------------------- 발송
async def test_sends_filled_message_to_student() -> None:
    env = Env()
    env.queue(DmKind.LATE_ENTRY, kst(10, 30), history=late_history())
    env.histories.ready = kst(10, 30)
    assert await env.run() == {"SENT": 1}
    ((to, content),) = env.discord.sent
    assert to == DISCORD_ID
    assert content.startswith("## [오즈코딩스쿨 2026.12.16 (수) 출결 안내]")
    assert "김오즈 님, 2026.12.16 (수) 지각 입실로" in content
    assert "{" not in content
    assert env.outcome() == SendOutcome(DeliveryStatus.SENT)


async def test_console_records_sent_without_sending() -> None:
    env = Env(console=True)
    env.queue(DmKind.MID_EXIT, kst(15), history=late_history())
    assert await env.run() == {"SENT": 1}
    assert env.discord.sent == []
    ((_, _, channel, ts),) = env.deliveries.finished
    assert (channel, ts) == (None, CONSOLE_MESSAGE_ID)


@pytest.mark.parametrize(
    ("setup", "reason"),
    [
        ("dm_off", "dm_off"),
        ("no_settings", "dm_off"),
        ("next_day", "day_passed"),
        ("missing", "history_missing"),
        ("checked", "already_checked"),
        ("left", "student_missing"),
    ],
)
async def test_cancels(setup: str, reason: str) -> None:
    env = Env(kst(0, 5, day=17) if setup == "next_day" else kst(10, 31))
    history = late_history(CheckStatus.DONE if setup == "checked" else CheckStatus.PENDING)
    env.queue(DmKind.LATE_ENTRY, kst(10, 30), history=history)
    if setup == "dm_off":
        env.settings.value = AttendanceSettings(cohort_id=COHORT)
    if setup == "no_settings":
        env.settings.value = None
    if setup == "missing":
        env.histories.rows.clear()
    if setup == "left":
        env.directory.students = []
    assert await env.run() == {"CANCELLED": 1}
    assert env.outcome() == SendOutcome(DeliveryStatus.CANCELLED, reason)
    assert env.discord.sent == []


async def test_sends_late_within_same_day() -> None:
    env = Env(kst(23, 50))  # 그날 안이면 늦어도 보냄 (T62 ⑤)
    env.queue(DmKind.LATE_ENTRY, kst(10, 30), history=late_history())
    assert await env.run() == {"SENT": 1}


async def test_no_entry_canceled_when_too_late_or_ready() -> None:
    env = Env(kst(10, 16))
    env.queue(DmKind.NO_ENTRY, kst(10, 11), expires_at=kst(10, 16))
    assert await env.run() == {"CANCELLED": 1}
    assert env.outcome().error == "too_late"

    env = Env(kst(10, 12))
    env.day_histories.types = {KIM: {HistoryType.READY}}
    env.queue(DmKind.NO_ENTRY, kst(10, 11), expires_at=kst(10, 16))
    assert await env.run() == {"CANCELLED": 1}
    assert env.outcome().error == "ready"


async def test_break_over_with_canceled_warning_is_canceled() -> None:
    env = Env(kst(14, 22))
    interval = IntervalRow(
        id=uuid.uuid4(), kind=BreakKind.CAMERA_OFF, started_at=kst(14), start=SlackRef("1", "off")
    )
    history = HistoryRecord(
        id=uuid.uuid4(),
        cohort_id=COHORT,
        student_id=KIM,
        attend_date=DAY,
        type=HistoryType.BREAK_OVER_LIMIT,
        occurred_at=kst(14, 20),
        interval=interval,
        needs_check=True,
        check_status=CheckStatus.PENDING,
    )
    env.queue(DmKind.BREAK_OVER, kst(14, 21), history=history)
    assert await env.run() == {"CANCELLED": 1}
    assert env.outcome().error == "warning_canceled"


async def test_missing_discord_id_fails() -> None:
    env = Env()
    env.directory.students = [student(discord=None)]
    env.queue(DmKind.LATE_ENTRY, kst(10, 30), history=late_history())
    assert await env.run() == {"FAILED": 1}
    assert env.outcome() == SendOutcome(DeliveryStatus.FAILED, "no_discord_id")


@pytest.mark.parametrize(
    ("reason", "status"),
    [
        ("dm_blocked", DeliveryStatus.FAILED),
        ("http_500", DeliveryStatus.UNCERTAIN),
        ("http_429", DeliveryStatus.PENDING),
    ],
)
async def test_discord_failures(reason: str, status: DeliveryStatus) -> None:
    env = Env()
    env.discord.fail = reason
    env.queue(DmKind.LATE_ENTRY, kst(10, 30), history=late_history())
    await env.run()
    assert env.outcome().status is status


async def test_low_participation_reads_exit_checks() -> None:
    env = Env(kst(18, 1))
    over = IntervalRow(
        id=uuid.uuid4(),
        kind=BreakKind.ZEP_EXIT,
        started_at=kst(13),
        start=SlackRef("1", "퇴장"),
        ended_at=kst(17),
        end=SlackRef("2", "카메라 ON"),
        minutes=240,
    )
    env.histories.intervals = [over]
    env.histories.ready = kst(9, 55)
    check = HistoryRecord(
        id=uuid.uuid4(),
        cohort_id=COHORT,
        student_id=KIM,
        attend_date=DAY,
        type=HistoryType.EXIT_OVER_LIMIT,
        occurred_at=kst(13, 20),
        interval=over,
        needs_check=True,
        check_status=CheckStatus.DONE,
        check_result=CheckResult.CORRECTION_REQUESTED,
    )
    env.histories.rows[check.id] = check
    low = HistoryRecord(
        id=uuid.uuid4(),
        cohort_id=COHORT,
        student_id=KIM,
        attend_date=DAY,
        type=HistoryType.LOW_PARTICIPATION,
        occurred_at=kst(18),
        needs_check=True,
        check_status=CheckStatus.PENDING,
    )
    env.queue(DmKind.LOW_PARTICIPATION, kst(18), history=low)
    assert await env.run() == {"SENT": 1}
    ((_, content),) = env.discord.sent
    assert "13:00(퇴실) ~ 17:00(복귀) (240분, 출결 정정 완료)" in content


async def test_break_return_without_history() -> None:
    env = Env(kst(14, 11))
    back = IntervalRow(
        id=uuid.uuid4(),
        kind=BreakKind.CAMERA_OFF,
        started_at=kst(14),
        start=SlackRef("1", "off"),
        ended_at=kst(14, 10),
        end=SlackRef("2", "on"),
        minutes=10,
    )
    env.histories.intervals = [back]
    env.queue(DmKind.BREAK_RETURN, kst(14, 10), break_id=back.id)
    assert await env.run() == {"SENT": 1}
    ((_, content),) = env.discord.sent
    assert "14:00" in content
    assert "14:10" in content


# ---------------------------------------------------------------- 미입실 DM 넣기
class PlannerEnv:
    def __init__(self, now: datetime) -> None:
        self.deliveries = FakeDeliveries()
        self.day_histories = FakeDayHistories()
        self.settings = FakeSettings()
        self.directory = FakeDirectory()
        self.clock = FixedClock(now)

    async def enqueue(self) -> int:
        planner = NoEntryPlanner(
            dms=self.deliveries,
            day_histories=self.day_histories,  # type: ignore[arg-type]  # 쓰는 메서드만 구현
            settings=self.settings,  # type: ignore[arg-type]
            directory=self.directory,
            clock=self.clock,
        )
        return await planner.enqueue()


async def test_planner_enqueues_for_monitored_students_not_ready() -> None:
    env = PlannerEnv(kst(10, 12))
    ready, other_cohort_status = uuid.uuid4(), uuid.uuid4()
    env.directory.students = [
        student(),
        student(ready),
        student(other_cohort_status, status="DROPPED"),
    ]
    env.day_histories.types = {ready: {HistoryType.READY}}
    assert await env.enqueue() == 1
    (trigger,) = env.deliveries.dm_triggers
    assert (trigger.kind, trigger.student_id, trigger.at) == (DmKind.NO_ENTRY, KIM, kst(10, 11))
    assert trigger.expires_at == kst(10, 11) + timedelta(minutes=5)


@pytest.mark.parametrize(
    ("now", "setup"),
    [
        (kst(10, 10), None),  # 아직 유예 안
        (kst(10, 16), None),  # 5분 지남
        (kst(10, 12), "dm_off"),
        (kst(10, 12), "holiday"),
        (datetime(2026, 12, 19, 10, 12, tzinfo=KST), None),  # 토요일
    ],
)
async def test_planner_skips(now: datetime, setup: str | None) -> None:
    env = PlannerEnv(now)
    if setup == "dm_off":
        env.settings.value = AttendanceSettings(cohort_id=COHORT)
    if setup == "holiday":
        env.directory.holidays = {DAY}
    assert await env.enqueue() == 0
    assert env.deliveries.dm_triggers == []


# ---------------------------------------------------------------- 처리 결과 (T63)
def checked_exit(*, seq: int | None = None) -> HistoryRecord:
    interval = IntervalRow(
        id=uuid.uuid4(),
        kind=BreakKind.ZEP_EXIT,
        started_at=kst(14),
        start=SlackRef("1", "퇴장"),
        ended_at=kst(14, 30),
        end=SlackRef("2", "카메라 ON"),
        minutes=30,
        counted_as_break=True,
        over_limit_seq=seq,
    )
    return HistoryRecord(
        id=uuid.uuid4(),
        cohort_id=COHORT,
        student_id=KIM,
        attend_date=DAY,
        type=HistoryType.EXIT_OVER_LIMIT,
        occurred_at=kst(14, 20),
        interval=interval,
        needs_check=True,
        check_status=CheckStatus.DONE,
        check_result=CheckResult.NO_CORRECTION,
        memo="장애",
    )


async def test_result_dm_next_day_uses_reason_day_and_records_prediction() -> None:
    env = Env(kst(10, 5, day=17))  # 다음 날 처리, 처리한 그날 안
    history = checked_exit(seq=2)
    env.histories.intervals = [history.interval]  # type: ignore[list-item]  # 구간 있음
    job = env.queue(DmKind.BREAK_WARNED, kst(10, 0, day=17), history=history)
    assert await env.run() == {"SENT": 1}  # 확인 완료 히스토리여도 처리 결과는 보냄
    ((_, content),) = env.discord.sent
    assert content.startswith("## [오즈코딩스쿨 2026.12.17 (목) 출결 관련 처리 알림]")
    assert "2026.12.16 (수) 14:00 ~ 14:30 ZEP 퇴실 시간(30분)" in content
    assert env.deliveries.recorded == {job.id: ("BREAK_WARNED", "외출")}


async def test_result_dm_after_processing_day_is_canceled() -> None:
    env = Env(kst(0, 1, day=18))
    env.queue(DmKind.BREAK_TREATED, kst(23, 50, day=17), history=checked_exit())
    assert await env.run() == {"CANCELLED": 1}
    assert env.outcome().error == "day_passed"


async def test_instant_dm_records_template_without_prediction() -> None:
    env = Env(console=True)
    job = env.queue(DmKind.MID_EXIT, kst(15), history=late_history())
    await env.run()
    assert env.deliveries.recorded == {job.id: ("MID_EXIT", None)}
    late = env.queue(DmKind.LATE_ENTRY, kst(10, 30), history=late_history())
    await env.run()
    assert env.deliveries.recorded[late.id] == ("LATE_ENTRY", "지각")


async def test_warning_canceled_counts_month_warnings() -> None:
    env = Env(kst(16))
    history = checked_exit()
    env.histories.warnings = [checked_exit(seq=1).interval]  # type: ignore[list-item]
    env.queue(
        DmKind.WARNING_CANCELED,
        kst(15, 59),
        history=history,
        values=(("외출 예정 취소 안내", ""),),
    )
    assert await env.run() == {"SENT": 1}
    ((_, content),) = env.discord.sent
    assert "- 이번 달 경고 누적: 1회" in content
    assert "- 경고 취소 사유: 장애" in content


# ---------------------------------------------------------------- 출결 정정 DM (AT-13c-2b-2)
def correction(
    *histories: HistoryRecord, status: CorrectionStatus = CorrectionStatus.PENDING
) -> Correction:
    return Correction(
        id=uuid.uuid4(),
        cohort_id=COHORT,
        student_id=KIM,
        attend_date=DAY,
        request=CorrectionRequest(code="04", entry_minute=None, exit_minute=None, reason="장애"),
        memo=None,
        status=status,
        requested_by=uuid.uuid4(),
        requested_at=kst(10, 0, day=17),
        history_ids=tuple(h.id for h in histories),
    )


async def test_correction_created_lists_evidence_in_time_order() -> None:
    env = Env(kst(10, 5, day=17))
    late, exit_ = late_history(), checked_exit()
    for h in (exit_, late):
        env.histories.rows[h.id] = h
    env.histories.intervals = [exit_.interval]  # type: ignore[list-item]
    c = correction(exit_, late)
    job = env.queue(
        DmKind.CORRECTION_CREATED, kst(10, 0, day=17), correction=c, values=(("요청 출결", "외출"),)
    )
    assert await env.run() == {"SENT": 1}
    ((_, content),) = env.discord.sent
    assert content.startswith("## [오즈코딩스쿨 2026.12.17 (목) 출결 정정 처리 알림]")
    assert "ZEP 입실 지연, ZEP 퇴실 제한 초과 이력에 대해서" in content
    assert "출결 정정 처리(외출)하였음" in content
    assert (
        "- 사유 발생일: 2026.12.16 (수)\n"
        "- ZEP 입실 후 카메라를 켠 시각: 10:30\n"
        "- ZEP 퇴실 ~ 재입실: 14:00 ~ 14:30, 30분\n"
        "- 정정 사유: 장애"
    ) in content
    assert content.count("-# - ") == 3  # 유형별 각주 둘 + 반영 안내
    assert content.endswith("운영진에게 문의해 주세요.")
    assert env.deliveries.recorded == {job.id: ("CORRECTION_CREATED", None)}


async def test_correction_break_over_shows_month_warnings() -> None:
    env = Env(kst(10, 5, day=17))
    over = dataclasses.replace(checked_exit(seq=2), type=HistoryType.BREAK_OVER_LIMIT)
    env.histories.rows[over.id] = over
    env.histories.warnings = [over.interval, over.interval]  # type: ignore[list-item]
    env.queue(
        DmKind.CORRECTION_CREATED,
        kst(10, 0, day=17),
        correction=correction(over),
        values=(("요청 출결", "외출"),),
    )
    assert await env.run() == {"SENT": 1}
    ((_, content),) = env.discord.sent
    assert "- 휴식 소요 시간: 14:00 ~ 14:30, 30분\n- 이번 달 경고 누적: 2회" in content


@pytest.mark.parametrize(
    ("kind", "status", "result"),
    [
        (DmKind.CORRECTION_CREATED, CorrectionStatus.CANCELED, "correction_canceled"),
        (DmKind.CORRECTION_CHANGED, CorrectionStatus.CANCELED, "correction_canceled"),
        (DmKind.CORRECTION_CANCELED, CorrectionStatus.PENDING, "not_canceled"),
    ],
)
async def test_correction_dm_canceled_when_state_changed(
    kind: DmKind, status: CorrectionStatus, result: str
) -> None:
    env = Env(kst(11, day=17))
    late = late_history()
    env.histories.rows[late.id] = late
    env.queue(kind, kst(10, 0, day=17), correction=correction(late, status=status))
    assert await env.run() == {"CANCELLED": 1}
    assert env.outcome().error == result


async def test_correction_missing_is_canceled() -> None:
    env = Env(kst(11, day=17))
    env.queue(DmKind.CORRECTION_CANCELED, kst(10, 0, day=17))
    assert await env.run() == {"CANCELLED": 1}
    assert env.outcome().error == "correction_missing"


async def test_correction_changed_and_canceled_use_preset_labels() -> None:
    env = Env(kst(11, day=17))
    late = late_history()
    env.histories.rows[late.id] = late
    env.queue(
        DmKind.CORRECTION_CHANGED,
        kst(10, 0, day=17),
        correction=correction(late),
        values=(("이전 요청 출결", "지각 (입실 10:15)"), ("요청 출결", "외출")),
    )
    env.queue(
        DmKind.CORRECTION_CANCELED,
        kst(10, 30, day=17),
        correction=correction(late, status=CorrectionStatus.CANCELED),
        values=(("요청 출결", "외출"),),
    )
    assert await env.run() == {"SENT": 2}
    changed, canceled = (content for _, content in env.discord.sent)
    assert "출결 정정 변경 알림" in changed
    assert "- 변경 전: 지각 (입실 10:15)\n- 변경 후: 외출\n- 정정 사유: 장애" in changed
    assert "2026.12.16 (수) 출결 정정(외출)이 취소되었음" in canceled


async def test_correction_dm_after_processing_day_is_canceled() -> None:
    env = Env(kst(0, 1, day=18))
    late = late_history()
    env.histories.rows[late.id] = late
    env.queue(DmKind.CORRECTION_CREATED, kst(23, 0, day=17), correction=correction(late))
    assert await env.run() == {"CANCELLED": 1}
    assert env.outcome().error == "day_passed"
