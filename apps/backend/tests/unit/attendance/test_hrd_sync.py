"""HRD 출결 동기화 (AT-8b·AT-10c·AT-11·AT-12b, decisions T38·T49·T53·T55·T56·T57).

조회할 날짜·바뀐 칸·재조회·하루 마감·출결 정정 반영.
"""

import uuid
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta

import pytest

from app.contexts.attendance.application.hrd_sync import HrdAttendanceSyncService, HrdSyncResult
from app.contexts.attendance.application.roster import RosterLink, RosterStudent
from app.contexts.attendance.domain.enums import HistoryType
from app.contexts.attendance.domain.hrd_sync import HrdDayValues, poll_dates
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.attendance.domain.state import HistoryDraft
from app.core.clock import FixedClock
from app.integrations.hrd.client import HrdAttendance
from app.shared.errors import BusinessRuleViolation, NotFoundError, ServiceUnavailableError
from app.shared.time import KST

pytestmark = pytest.mark.unit

MON, TUE, SAT = date(2026, 12, 14), date(2026, 12, 15), date(2026, 12, 19)
SETTINGS = AttendanceSettings(cohort_id=uuid.uuid4())  # 기본 10:00~18:50, 월~금


def kst(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=KST)


@pytest.mark.parametrize(
    ("now", "expected"),
    [
        (kst(TUE, 8, 59), []),  # 감시 시작(09:00) 전, 전날 꼬리(00:10) 지남
        (kst(TUE, 9, 0), [TUE]),
        (kst(TUE, 23, 59), [TUE]),
        (kst(TUE, 0, 5), [MON]),  # 자정 + 10분까지 전날
        (kst(TUE, 0, 10), []),
        (kst(SAT, 12, 0), []),  # 수업 요일 아님
    ],
)
def test_poll_dates_window(now: datetime, expected: list[date]) -> None:
    assert poll_dates(SETTINGS, now, set()) == expected


def test_poll_dates_friday_tail_and_holidays() -> None:
    fri = date(2026, 12, 18)
    assert poll_dates(SETTINGS, kst(fri + timedelta(days=1), 0, 1), set()) == [fri]
    assert poll_dates(SETTINGS, kst(TUE, 10), {TUE}) == []
    closed = SETTINGS.changed({"closed_days": (TUE,)})
    assert poll_dates(closed, kst(TUE, 10), set()) == []


# ---------------------------------------------------------------- 서비스
COHORT = uuid.uuid4()
KIM, LEE = uuid.uuid4(), uuid.uuid4()
ACTOR = uuid.uuid4()


def roster() -> list[RosterStudent]:
    return [
        RosterStudent(KIM, "김오즈", "ENROLLED", RosterLink(), hrd_trainee_id="1"),
        RosterStudent(LEE, "이오즈", "ENROLLED", RosterLink(), hrd_trainee_id="2"),
        RosterStudent(uuid.uuid4(), "연결안됨", "ENROLLED", RosterLink()),
    ]


def row(
    trainee: str,
    day: date,
    code: str | None = "02",
    entry: int | None = None,
    exit_: int | None = None,
) -> HrdAttendance:
    name = "결석" if code == "02" else "출석"
    return HrdAttendance(trainee, "x", day, code, name, entry, exit_)


@dataclass
class FakeDirectory:
    course: tuple[str, int] | None = ("AIG001", 7)
    holidays: set[date] = field(default_factory=set)
    students: list[RosterStudent] = field(default_factory=roster)

    async def hrd_course(self, cohort_id: uuid.UUID) -> tuple[str, int] | None:
        return self.course

    async def roster(self, cohort_id: uuid.UUID) -> list[RosterStudent]:
        return self.students

    async def ongoing_cohort_ids(self) -> list[uuid.UUID]:
        return [COHORT]

    async def public_holidays(self, start: date, end: date) -> set[date]:
        return self.holidays


@dataclass
class FakeSettings:
    async def get_by_cohort(self, cohort_id: uuid.UUID) -> AttendanceSettings | None:
        return None

    async def list_by_cohorts(self, cohort_ids: Collection[uuid.UUID]) -> list[AttendanceSettings]:
        return []

    async def lock_by_cohort(self, cohort_id: uuid.UUID) -> AttendanceSettings | None:
        return None

    async def add(self, settings: AttendanceSettings) -> None: ...

    async def save(self, settings: AttendanceSettings) -> None: ...


@dataclass
class FakeStore:
    days: dict[tuple[uuid.UUID, date], HrdDayValues] = field(default_factory=dict)
    fetched: dict[tuple[uuid.UUID, date], datetime] = field(default_factory=dict)
    rechecked: dict[tuple[uuid.UUID, date], datetime] = field(default_factory=dict)

    async def hrd_values(self, cohort_id: uuid.UUID, day: date) -> dict[uuid.UUID, HrdDayValues]:
        return {sid: v for (sid, d), v in self.days.items() if d == day}

    async def save_hrd(
        self,
        cohort_id: uuid.UUID,
        day: date,
        *,
        created: dict[uuid.UUID, HrdDayValues],
        changed: dict[uuid.UUID, HrdDayValues],
        seen: list[uuid.UUID],
        now: datetime,
        recheck: bool,
    ) -> None:
        for sid, v in {**created, **changed}.items():
            self.days[(sid, day)] = v
        for sid in [*created, *seen]:
            self.fetched[(sid, day)] = now
            if recheck:
                self.rechecked[(sid, day)] = now


@dataclass
class FakeSource:
    rows: list[HrdAttendance] = field(default_factory=list)
    calls: list[tuple[int, int]] = field(default_factory=list)
    fail: bool = False

    async def monthly_attendance(
        self, course_id: str, degree: int, year: int, month: int
    ) -> list[HrdAttendance]:
        self.calls.append((year, month))
        if self.fail:
            raise ServiceUnavailableError("x", code="hrd_unavailable")
        return [r for r in self.rows if (r.day.year, r.day.month) == (year, month)]


@dataclass
class FakeHistories:
    items: list[tuple[uuid.UUID, date, HistoryDraft]] = field(default_factory=list)

    def has(self, student_id: uuid.UUID, day: date, *types: HistoryType) -> None:
        for t in types:
            self.items.append((student_id, day, HistoryDraft(t, kst(day, 10))))

    def types(self, student_id: uuid.UUID, day: date) -> list[HistoryType]:
        return [h.type for sid, d, h in self.items if (sid, d) == (student_id, day)]

    async def history_types(
        self, cohort_id: uuid.UUID, day: date
    ) -> dict[uuid.UUID, set[HistoryType]]:
        found: dict[uuid.UUID, set[HistoryType]] = {}
        for sid, d, h in self.items:
            if d == day:
                found.setdefault(sid, set()).add(h.type)
        return found

    async def add_histories(
        self, cohort_id: uuid.UUID, day: date, histories: Mapping[uuid.UUID, Sequence[HistoryDraft]]
    ) -> int:
        added = 0
        for sid, drafts in histories.items():
            for h in drafts:
                if h.type not in self.types(sid, day):  # 하루 한 번 유일 제약
                    self.items.append((sid, day, h))
                    added += 1
        return added


@dataclass
class FakeWake:
    woken: list[tuple[uuid.UUID, uuid.UUID, datetime | None]] = field(default_factory=list)

    async def set_due(
        self, cohort_id: uuid.UUID, student_id: uuid.UUID, due: datetime | None
    ) -> None:
        self.woken.append((cohort_id, student_id, due))


class FakeUow:
    async def __aenter__(self) -> "FakeUow":
        return self

    async def __aexit__(self, *args: object) -> None: ...


class FakeAudit:
    def __init__(self) -> None:
        self.actions: list[str] = []

    async def record(self, *, action: str, **_: object) -> None:
        self.actions.append(action)


def only(results: dict[uuid.UUID, list[HrdSyncResult] | str]) -> list[HrdSyncResult]:
    value = results[COHORT]
    assert not isinstance(value, str), value
    return value


def service(
    now: datetime,
    store: FakeStore,
    source: FakeSource | None,
    directory: FakeDirectory | None = None,
    audit: FakeAudit | None = None,
    histories: FakeHistories | None = None,
    wake: "FakeWake | None" = None,
) -> HrdAttendanceSyncService:
    return HrdAttendanceSyncService(
        directory=directory or FakeDirectory(),
        settings=FakeSettings(),
        store=store,
        histories=histories or FakeHistories(),
        source=source,
        audit=audit or FakeAudit(),  # type: ignore[arg-type]  # 기록만 확인하는 가짜
        clock=FixedClock(now.astimezone(UTC)),
        uow=FakeUow(),  # type: ignore[arg-type]
        wake=wake,
    )


async def test_poll_creates_then_updates_only_changes() -> None:
    store = FakeStore()
    source = FakeSource([row("1", TUE), row("2", TUE), row("9", TUE), row("1", MON, "01", 600)])
    first = await service(kst(TUE, 9, 5), store, source).poll()
    (result,) = only(first)
    assert (result.day, result.hrd_rows, result.created, result.updated, result.unlinked) == (
        TUE,
        3,
        2,
        0,
        1,
    )
    assert (MON not in {d for _, d in store.days}) is True  # 조회할 날만 저장

    source.rows[0] = row("1", TUE, "01", 605)  # 김오즈 입실
    second = await service(kst(TUE, 10, 10), store, source).poll()
    (changed,) = only(second)
    assert (changed.created, changed.updated) == (0, 1)
    assert store.days[(KIM, TUE)] == HrdDayValues(605, None, "01", "출석")
    assert store.fetched[(LEE, TUE)] == kst(TUE, 10, 10)  # 안 바뀌어도 조회 시각
    assert store.rechecked == {}


async def test_poll_skips_when_nothing_to_poll_or_not_configured() -> None:
    store = FakeStore()
    assert await service(kst(SAT, 12), store, FakeSource()).poll() == {}
    assert await service(kst(TUE, 10), store, None).poll() == {}
    failing = await service(kst(TUE, 10), store, FakeSource(fail=True)).poll()
    assert failing == {COHORT: "hrd_unavailable"}
    missing = await service(kst(TUE, 10), store, FakeSource(), FakeDirectory(course=None)).poll()
    assert missing == {COHORT: "hrd_course_missing"}


async def test_recheck_daily_yesterday_only() -> None:
    store = FakeStore()
    source = FakeSource([row("1", MON, "03", 640), row("1", TUE, "01", 600)])
    results = await service(kst(TUE, 6), store, source).recheck_daily()
    assert [r.day for r in only(results)] == [MON]
    assert source.calls == [(2026, 12)]
    assert store.days[(KIM, MON)].status_code == "03"
    assert (KIM, TUE) not in store.days
    assert store.rechecked[(KIM, MON)] == kst(TUE, 6)


async def test_recheck_daily_skips_non_monitoring_yesterday() -> None:
    store = FakeStore()
    sunday_morning = kst(date(2026, 12, 20), 6)  # 어제는 토요일
    assert await service(sunday_morning, store, FakeSource()).recheck_daily() == {}


async def test_resync_button() -> None:
    store = FakeStore()
    audit = FakeAudit()
    source = FakeSource([row("1", MON, "02"), row("9", MON)])
    result = await service(kst(TUE, 14), store, source, audit=audit).resync(
        COHORT, MON, actor_id=ACTOR
    )
    assert (result.created, result.unlinked) == (1, 1)
    assert audit.actions == ["attendance.hrd.resync"]
    assert store.rechecked[(KIM, MON)] == kst(TUE, 14)

    with pytest.raises(BusinessRuleViolation) as e:
        await service(kst(TUE, 14), store, source).resync(
            COHORT, TUE + timedelta(days=1), actor_id=ACTOR
        )
    assert e.value.code == "attendance_hrd_sync_future"
    with pytest.raises(ServiceUnavailableError) as u:
        await service(kst(TUE, 14), store, None).resync(COHORT, MON, actor_id=ACTOR)
    assert u.value.code == "hrd_not_configured"
    with pytest.raises(NotFoundError):
        await service(kst(TUE, 14), store, source, FakeDirectory(course=None)).resync(
            COHORT, MON, actor_id=ACTOR
        )


# ---------------------------------------------------------------- 하루 마감 (AT-11, T55)


async def test_poll_during_day_does_not_close() -> None:
    histories = FakeHistories()
    source = FakeSource([row("1", TUE, "01", 600)])
    (result,) = only(await service(kst(TUE, 20), FakeStore(), source, histories=histories).poll())
    assert result.closed == 0
    assert histories.items == []


async def test_poll_after_midnight_closes_yesterday_once() -> None:
    store, histories = FakeStore(), FakeHistories()
    histories.has(KIM, MON, HistoryType.ZEP_ENTERED, HistoryType.READY)
    source = FakeSource([row("1", MON, "01", 600), row("2", MON, "02")])  # 이오즈는 입실 QR 없음
    (result,) = only(await service(kst(TUE, 0, 0), store, source, histories=histories).poll())
    assert result.closed == 1
    assert histories.types(KIM, MON)[-1] == HistoryType.NO_CHECKOUT
    assert histories.types(LEE, MON) == []
    (again,) = only(await service(kst(TUE, 0, 5), store, source, histories=histories).poll())
    assert again.closed == 0  # 이미 있는 것은 그대로


async def test_recheck_adds_only_new_closing_histories() -> None:
    store, histories = FakeStore(), FakeHistories()
    histories.has(KIM, MON, HistoryType.ZEP_ENTERED, HistoryType.READY)
    source = FakeSource([row("1", MON, "01", 600)])
    await service(kst(TUE, 0, 0), store, source, histories=histories).poll()
    (result,) = only(await service(kst(TUE, 6), store, source, histories=histories).recheck_daily())
    assert result.closed == 0  # 이미 있는 미퇴실은 다시 만들지 않는다
    assert histories.types(KIM, MON)[2:] == [HistoryType.NO_CHECKOUT]


async def test_closing_only_monitored_and_not_dropped() -> None:
    paused, left, dropped = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    students = [
        RosterStudent(paused, "a", "ENROLLED", RosterLink(paused_from=MON), hrd_trainee_id="3"),
        RosterStudent(left, "b", "DROPPED", RosterLink(), hrd_trainee_id="4"),
        RosterStudent(dropped, "c", "ENROLLED", RosterLink(), hrd_trainee_id="5"),
    ]
    histories = FakeHistories()
    source = FakeSource(
        [row("3", MON, "01", 600), row("4", MON, "01", 600), row("5", MON, "99", 600)]
    )
    directory = FakeDirectory(students=students)
    await service(kst(TUE, 6), FakeStore(), source, directory, histories=histories).recheck_daily()
    assert histories.items == []


async def test_resync_closes_past_day_only() -> None:
    histories = FakeHistories()
    source = FakeSource([row("1", MON, "01", 600), row("1", TUE, "01", 600)])
    store = FakeStore()
    today = await service(kst(TUE, 23), store, source, histories=histories).resync(
        COHORT, TUE, actor_id=ACTOR
    )
    assert today.closed == 0
    past = await service(kst(TUE, 23), store, source, histories=histories).resync(
        COHORT, MON, actor_id=ACTOR
    )
    assert past.closed == 1  # 미퇴실 (종일 미참여는 없앰, T80)


# ---------------------------------------------------------------- 출결 정정 반영 (AT-12b)


# ---------------------------------------------------------------- 휴식 계산 깨우기 (T84 ②)


async def test_poll_wakes_students_when_today_entry_arrives() -> None:
    """오늘 HRD 입실 QR이 새로 오거나 바뀐 수강생만 휴식 계산을 깨운다 (QR 입실부터 계산)."""
    store, wake = FakeStore(), FakeWake()
    source = FakeSource([row("1", TUE, "01", 600), row("2", TUE)])  # 이오즈는 입실 QR 없음
    await service(kst(TUE, 10, 5), store, source, wake=wake).poll()
    assert wake.woken == [(COHORT, KIM, kst(TUE, 10, 5))]
    await service(kst(TUE, 10, 10), store, source, wake=wake).poll()
    assert len(wake.woken) == 1  # 같은 입실이면 다시 깨우지 않는다
    source.rows = [row("1", TUE, "01", 600), row("2", TUE, "01", 610)]
    await service(kst(TUE, 10, 15), store, source, wake=wake).poll()
    assert wake.woken[1:] == [(COHORT, LEE, kst(TUE, 10, 15))]


async def test_poll_does_not_wake_for_past_days() -> None:
    store, wake = FakeStore(), FakeWake()
    source = FakeSource([row("1", MON, "01", 600)])
    await service(kst(TUE, 0, 0), store, source, wake=wake).poll()
    assert wake.woken == []


# ---------------------------------------------------------------- 미퇴실 공유·DM 넣기 (R-4, T89)


@dataclass
class FakeSummaries:
    no_checkout: list[tuple[uuid.UUID, date, datetime, datetime]] = field(default_factory=list)

    async def enqueue_end_summary(
        self, cohort_id: uuid.UUID, day: date, *, due_at: datetime, until: datetime, now: datetime
    ) -> bool:
        raise AssertionError("HRD 동기화는 종료 요약을 넣지 않는다")

    async def enqueue_no_checkout(
        self, cohort_id: uuid.UUID, day: date, *, due_at: datetime, until: datetime, now: datetime
    ) -> int:
        self.no_checkout.append((cohort_id, day, due_at, until))
        return 0

    async def claim_summary(self, now: datetime) -> None:
        return None


def summary_service(
    now: datetime,
    source: FakeSource,
    summaries: FakeSummaries,
    directory: FakeDirectory | None = None,
) -> HrdAttendanceSyncService:
    return HrdAttendanceSyncService(
        directory=directory or FakeDirectory(),
        settings=FakeSettings(),
        store=FakeStore(),
        histories=FakeHistories(),
        source=source,
        audit=FakeAudit(),  # type: ignore[arg-type]  # 기록만 확인하는 가짜
        clock=FixedClock(now.astimezone(UTC)),
        uow=FakeUow(),  # type: ignore[arg-type]
        summaries=summaries,
    )


async def test_midnight_poll_enqueues_no_checkout_for_next_monitoring_day() -> None:
    summaries = FakeSummaries()
    source = FakeSource([row("1", MON, "01", 600)])
    await summary_service(kst(TUE, 0, 5), source, summaries).poll()
    assert summaries.no_checkout == [(COHORT, MON, kst(TUE, 9), kst(TUE, 9, 30))]


async def test_friday_no_checkout_goes_out_monday_skipping_holiday() -> None:
    fri = date(2026, 12, 18)
    summaries = FakeSummaries()
    directory = FakeDirectory(holidays={date(2026, 12, 21)})  # 월요일 공휴일
    source = FakeSource([row("1", fri, "01", 600)])
    await summary_service(kst(SAT, 0, 5), source, summaries, directory).poll()
    tue = date(2026, 12, 22)
    assert summaries.no_checkout == [(COHORT, fri, kst(tue, 9), kst(tue, 9, 30))]


async def test_recheck_and_resync_do_not_enqueue_no_checkout() -> None:
    summaries = FakeSummaries()
    source = FakeSource([row("1", MON, "01", 600)])
    await summary_service(kst(TUE, 6), source, summaries).recheck_daily()
    await summary_service(kst(TUE, 14), source, summaries).resync(COHORT, MON, actor_id=ACTOR)
    await summary_service(kst(TUE, 20), FakeSource([row("1", TUE)]), summaries).poll()  # 오늘
    assert summaries.no_checkout == []
