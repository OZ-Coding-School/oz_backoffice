"""HRD 출결 동기화 (AT-8b, decisions T38·T40·T49): 조회할 날짜·바뀐 칸·재조회 일치."""

import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta

import pytest

from app.contexts.attendance.application.hrd_sync import HrdAttendanceSyncService, HrdSyncResult
from app.contexts.attendance.application.roster import RosterLink, RosterStudent
from app.contexts.attendance.domain.enums import HrdRecheckResult, IssueResult
from app.contexts.attendance.domain.hrd_sync import (
    HrdDayValues,
    ReflectedIssue,
    poll_dates,
    recheck_result,
)
from app.contexts.attendance.domain.settings import AttendanceSettings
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


@pytest.mark.parametrize(
    ("result", "code", "expected"),
    [
        (IssueResult.OUTING, "04", HrdRecheckResult.MATCH),
        (IssueResult.LATE, "03", HrdRecheckResult.MATCH),
        (IssueResult.EARLY_LEAVE, "05", HrdRecheckResult.MATCH),
        (IssueResult.ABSENT, "02", HrdRecheckResult.MATCH),
        (IssueResult.LATE, "01", HrdRecheckResult.MISMATCH),
        (IssueResult.ABSENT, None, HrdRecheckResult.MISMATCH),  # 그날 HRD 행 없음·휴가
    ],
)
def test_recheck_result(result: IssueResult, code: str | None, expected: HrdRecheckResult) -> None:
    assert recheck_result(result, code) == expected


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
    trainee: str, day: date, code: str | None = "02", entry: int | None = None
) -> HrdAttendance:
    return HrdAttendance(trainee, "x", day, code, "결석" if code == "02" else "출석", entry, None)


@dataclass
class FakeDirectory:
    course: tuple[str, int] | None = ("AIG001", 7)
    holidays: set[date] = field(default_factory=set)

    async def hrd_course(self, cohort_id: uuid.UUID) -> tuple[str, int] | None:
        return self.course

    async def roster(self, cohort_id: uuid.UUID) -> list[RosterStudent]:
        return roster()

    async def ongoing_cohort_ids(self) -> list[uuid.UUID]:
        return [COHORT]

    async def public_holidays(self, start: date, end: date) -> set[date]:
        return self.holidays


@dataclass
class FakeSettings:
    async def get_by_cohort(self, cohort_id: uuid.UUID) -> AttendanceSettings | None:
        return None

    async def lock_by_cohort(self, cohort_id: uuid.UUID) -> AttendanceSettings | None:
        return None

    async def add(self, settings: AttendanceSettings) -> None: ...

    async def save(self, settings: AttendanceSettings) -> None: ...


@dataclass
class FakeStore:
    days: dict[tuple[uuid.UUID, date], HrdDayValues] = field(default_factory=dict)
    fetched: dict[tuple[uuid.UUID, date], datetime] = field(default_factory=dict)
    rechecked: dict[tuple[uuid.UUID, date], datetime] = field(default_factory=dict)
    issues: dict[date, list[ReflectedIssue]] = field(default_factory=dict)
    awaiting: set[date] = field(default_factory=set)
    marks: list[tuple[uuid.UUID, HrdRecheckResult]] = field(default_factory=list)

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

    async def reflected_issues(self, cohort_id: uuid.UUID, day: date) -> list[ReflectedIssue]:
        return self.issues.get(day, [])

    async def awaiting_recheck_dates(
        self, cohort_id: uuid.UUID, reflected_before: datetime
    ) -> set[date]:
        return set(self.awaiting)

    async def set_recheck(
        self, results: list[tuple[uuid.UUID, HrdRecheckResult]], now: datetime
    ) -> None:
        self.marks.extend(results)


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
) -> HrdAttendanceSyncService:
    return HrdAttendanceSyncService(
        directory=directory or FakeDirectory(),
        settings=FakeSettings(),
        store=store,
        source=source,
        audit=audit or FakeAudit(),  # type: ignore[arg-type]  # 기록만 확인하는 가짜
        clock=FixedClock(now.astimezone(UTC)),
        uow=FakeUow(),  # type: ignore[arg-type]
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


async def test_recheck_daily_yesterday_and_reflected_dates() -> None:
    earlier = date(2026, 11, 30)
    issue_kim = ReflectedIssue(uuid.uuid4(), KIM, IssueResult.LATE)
    issue_lee = ReflectedIssue(uuid.uuid4(), LEE, IssueResult.OUTING)
    store = FakeStore(awaiting={earlier}, issues={MON: [issue_kim], earlier: [issue_lee]})
    source = FakeSource([row("1", MON, "03", 640), row("2", earlier, "01", 600)])
    results = await service(kst(TUE, 6), store, source).recheck_daily()
    days = [r.day for r in only(results)]
    assert days == [earlier, MON]
    assert source.calls == [(2026, 11), (2026, 12)]  # 달마다 한 번
    assert store.rechecked[(KIM, MON)] == kst(TUE, 6)
    assert sorted(store.marks, key=lambda m: str(m[1])) == sorted(
        [
            (issue_kim.issue_id, HrdRecheckResult.MATCH),
            (issue_lee.issue_id, HrdRecheckResult.MISMATCH),
        ],
        key=lambda m: str(m[1]),
    )


async def test_recheck_daily_skips_non_monitoring_yesterday() -> None:
    store = FakeStore()
    sunday_morning = kst(date(2026, 12, 20), 6)  # 어제는 토요일
    assert await service(sunday_morning, store, FakeSource()).recheck_daily() == {}


async def test_resync_button() -> None:
    issue = ReflectedIssue(uuid.uuid4(), KIM, IssueResult.ABSENT)
    store = FakeStore(issues={MON: [issue]})
    audit = FakeAudit()
    source = FakeSource([row("1", MON, "02"), row("9", MON)])
    result = await service(kst(TUE, 14), store, source, audit=audit).resync(
        COHORT, MON, actor_id=ACTOR
    )
    assert (result.created, result.unlinked, result.recheck_match) == (1, 1, 1)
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
