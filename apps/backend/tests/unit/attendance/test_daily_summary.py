"""종료 요약 넣기 (재설계 R-4, decisions T89 ②)."""

import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime

import pytest

from app.contexts.attendance.application.daily_summary import EndSummaryScheduler
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.core.clock import FixedClock
from app.shared.time import KST
from tests.fakes.uow import FakeUnitOfWork

pytestmark = pytest.mark.unit

COHORT = uuid.uuid4()
TUE = date(2026, 12, 22)  # 기본 일정 10:00~18:50 → 18:51부터 19:21 전까지


@dataclass
class FakeDirectory:
    holidays: set[date] = field(default_factory=set)

    async def ongoing_cohort_ids(self) -> list[uuid.UUID]:
        return [COHORT]

    async def public_holidays(self, start: date, end: date) -> set[date]:
        return self.holidays


@dataclass
class FakeSettings:
    value: AttendanceSettings | None = field(
        default_factory=lambda: AttendanceSettings(cohort_id=COHORT, slack_alerts_enabled=True)
    )

    async def get_by_cohort(self, cohort_id: uuid.UUID) -> AttendanceSettings | None:
        return self.value


@dataclass
class FakeQueue:
    added: list[tuple[uuid.UUID, date, datetime, datetime]] = field(default_factory=list)

    async def enqueue_end_summary(
        self, cohort_id: uuid.UUID, day: date, *, due_at: datetime, until: datetime, now: datetime
    ) -> bool:
        self.added.append((cohort_id, day, due_at, until))
        return True


def at(day: date, hour: int, minute: int, second: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute, second, tzinfo=KST)


async def run(
    now: datetime,
    *,
    settings: FakeSettings | None = None,
    directory: FakeDirectory | None = None,
) -> FakeQueue:
    queue = FakeQueue()
    await EndSummaryScheduler(
        settings=settings or FakeSettings(),  # type: ignore[arg-type]  # 쓰는 메서드만 구현
        directory=directory or FakeDirectory(),
        queue=queue,  # type: ignore[arg-type]  # 쓰는 메서드만 구현
        clock=FixedClock(now.astimezone(UTC)),
        uow=FakeUnitOfWork(),
    ).run()
    return queue


@pytest.mark.parametrize(
    ("now", "added"),
    [
        (at(TUE, 18, 50, 59), False),  # 종료 1분 뒤 전
        (at(TUE, 18, 51), True),
        (at(TUE, 19, 20, 59), True),  # 30분 안
        (at(TUE, 19, 21), False),  # 30분 지남 → 그날은 보내지 않음
    ],
)
async def test_window_after_schedule_end(now: datetime, added: bool) -> None:
    queue = await run(now)
    expected = [(COHORT, TUE, at(TUE, 18, 51), at(TUE, 19, 21))] if added else []
    assert queue.added == expected


async def test_skips_non_monitoring_day_and_alerts_off() -> None:
    assert (await run(at(date(2026, 12, 26), 18, 55))).added == []  # 토요일
    holiday = FakeDirectory(holidays={TUE})
    assert (await run(at(TUE, 18, 55), directory=holiday)).added == []
    off = FakeSettings(AttendanceSettings(cohort_id=COHORT))
    assert (await run(at(TUE, 18, 55), settings=off)).added == []
    missing = FakeSettings(None)
    assert (await run(at(TUE, 18, 55), settings=missing)).added == []
