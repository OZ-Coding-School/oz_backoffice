"""입실 점검 두 번 (재설계 R-3a, decisions T81 ①·T85·T87 ②③)."""

import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime

import pytest

from app.contexts.attendance.application.entry_check import (
    Check,
    EntryCheckService,
    on_leave,
    qr_missing,
)
from app.contexts.attendance.application.roster import RosterLink, RosterStudent
from app.contexts.attendance.domain.enums import DmKind
from app.contexts.attendance.domain.hrd_sync import HrdDayValues
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.attendance.domain.state import Presence
from app.core.clock import FixedClock
from app.shared.errors import ServiceUnavailableError
from app.shared.time import KST
from tests.fakes.uow import FakeUnitOfWork

pytestmark = pytest.mark.unit

COHORT = uuid.uuid4()
DAY = date(2026, 12, 22)  # 화요일
LINKED, UNLINKED, LEAVE, PAUSED = (uuid.uuid4() for _ in range(4))


def kst(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, 22, hour, minute, tzinfo=KST)


def student(student_id: uuid.UUID, *, hrd: bool = True, paused: bool = False) -> RosterStudent:
    link = RosterLink(paused_from=DAY, paused_until=DAY) if paused else RosterLink()
    return RosterStudent(
        student_id, f"학생{student_id.hex[:4]}", "ENROLLED", link, "T1" if hrd else None
    )


@dataclass
class Fakes:
    settings: AttendanceSettings | None = field(
        default_factory=lambda: AttendanceSettings(cohort_id=COHORT)
    )
    hrd: dict[uuid.UUID, HrdDayValues] = field(default_factory=dict)
    qr_sent: set[uuid.UUID] = field(default_factory=set)
    presences: dict[uuid.UUID, Presence] = field(default_factory=dict)
    added: dict[uuid.UUID, list[DmKind]] = field(default_factory=dict)
    at: list[datetime] = field(default_factory=list)
    synced: list[uuid.UUID] = field(default_factory=list)
    sync_fails: int = 0
    claimed: set[tuple[uuid.UUID, date, str]] = field(default_factory=set)
    holidays: set[date] = field(default_factory=set)

    # settings
    async def get_by_cohort(self, cohort_id: uuid.UUID) -> AttendanceSettings | None:
        return self.settings

    # directory
    async def roster(self, cohort_id: uuid.UUID) -> list[RosterStudent]:
        return [
            student(LINKED),
            student(UNLINKED, hrd=False),
            student(LEAVE),
            student(PAUSED, paused=True),
        ]

    async def ongoing_cohort_ids(self) -> list[uuid.UUID]:
        return [COHORT]

    async def public_holidays(self, start: date, end: date) -> set[date]:
        return self.holidays

    # records
    async def hrd_values(self, cohort_id: uuid.UUID, day: date) -> dict[uuid.UUID, HrdDayValues]:
        return self.hrd

    # 입실 점검 DM 큐
    async def enqueue_entry_dms(
        self,
        cohort_id: uuid.UUID,
        day: date,
        found: Mapping[uuid.UUID, DmKind],
        *,
        at: datetime,
        now: datetime,
    ) -> int:
        for sid, kind in found.items():
            self.added.setdefault(sid, []).append(kind)
        self.at.append(at)
        return len(found)

    async def entry_dm_students(
        self, cohort_id: uuid.UUID, day: date, kind: DmKind
    ) -> set[uuid.UUID]:
        assert kind is DmKind.QR_MISSING
        return self.qr_sent

    # zep
    async def presence(self, student_id: uuid.UUID) -> Presence | None:
        return self.presences.get(student_id)

    # hrd
    async def sync_today(self, cohort_id: uuid.UUID) -> object:
        if self.sync_fails:
            self.sync_fails -= 1
            raise ServiceUnavailableError("HRD 장애", code="hrd_unavailable")
        self.synced.append(cohort_id)
        return None

    # gate
    async def claim_check(self, cohort_id: uuid.UUID, day: date, check: Check) -> bool:
        key = (cohort_id, day, check)
        if key in self.claimed:
            return False
        self.claimed.add(key)
        return True

    async def release_check(self, cohort_id: uuid.UUID, day: date, check: Check) -> None:
        self.claimed.discard((cohort_id, day, check))


def service(fakes: Fakes, now: datetime, *, hrd: bool = True) -> EntryCheckService:
    return EntryCheckService(
        settings=fakes,  # type: ignore[arg-type]  # 쓰는 메서드만 구현
        directory=fakes,
        records=fakes,  # type: ignore[arg-type]  # 쓰는 메서드만 구현
        dms=fakes,
        zep=fakes,  # type: ignore[arg-type]  # 쓰는 메서드만 구현
        hrd=fakes if hrd else None,
        gate=fakes,
        clock=FixedClock(now),
        uow=FakeUnitOfWork(),
    )


LEAVE_VALUES = HrdDayValues(
    entry_minute=None, exit_minute=None, status_code=None, status_name="휴가"
)
ENTERED = HrdDayValues(entry_minute=600, exit_minute=None, status_code="02", status_name="입실")
NOT_YET = HrdDayValues(entry_minute=None, exit_minute=None, status_code=None, status_name=None)


def test_leave_and_qr_rules() -> None:
    assert on_leave(LEAVE_VALUES)
    assert not on_leave(NOT_YET)
    assert not on_leave(None)
    assert qr_missing(True, None)
    assert qr_missing(True, NOT_YET)
    assert not qr_missing(True, ENTERED)
    assert not qr_missing(True, LEAVE_VALUES)
    assert not qr_missing(False, None)


async def test_qr_check_syncs_hrd_then_marks_linked_without_qr() -> None:
    fakes = Fakes(hrd={LINKED: NOT_YET, LEAVE: LEAVE_VALUES})
    result = await service(fakes, kst(10, 5)).run()
    assert fakes.synced == [COHORT]
    assert fakes.added == {LINKED: [DmKind.QR_MISSING]}  # 미연결·휴가·일시 제외는 없음
    assert fakes.at == [kst(10, 5)]  # 히스토리 없이 점검 시각으로 DM (T94 ③)
    assert (result.qr_checked, result.created) == (1, 1)
    # 같은 날 다시 돌아도 한 번만
    again = await service(fakes, kst(10, 6)).run()
    assert again.qr_checked == 0
    assert fakes.synced == [COHORT]


async def test_qr_check_only_until_deadline_and_needs_hrd() -> None:
    fakes = Fakes(hrd={LINKED: NOT_YET})
    assert (await service(fakes, kst(10, 4)).run()).qr_checked == 0
    assert (await service(fakes, kst(10, 10)).run()).qr_checked == 0  # 마감부터는 놓친 것
    assert (await service(fakes, kst(10, 5), hrd=False).run()).qr_checked == 0
    assert fakes.added == {}


async def test_hrd_failure_retries_next_minute() -> None:
    fakes = Fakes(hrd={LINKED: NOT_YET, LEAVE: LEAVE_VALUES}, sync_fails=1)
    first = await service(fakes, kst(10, 5)).run()
    assert (first.skipped, first.qr_checked) == (1, 0)
    second = await service(fakes, kst(10, 6)).run()
    assert second.qr_checked == 1
    assert fakes.added == {LINKED: [DmKind.QR_MISSING]}


async def test_zep_check_marks_absent_and_camera_off() -> None:
    fakes = Fakes(
        hrd={LINKED: ENTERED, LEAVE: LEAVE_VALUES},
        presences={UNLINKED: Presence(online=True, camera_on=False)},
    )
    result = await service(fakes, kst(10, 11)).run()
    assert fakes.synced == []  # ZEP 점검은 HRD를 따로 받지 않는다
    assert fakes.added == {
        LINKED: [DmKind.ZEP_ABSENT],
        UNLINKED: [DmKind.CAMERA_OFF],
    }
    assert result.zep_checked == 1


async def test_zep_check_skips_ready_students_and_qr_dm_receivers() -> None:
    fakes = Fakes(
        hrd={LINKED: NOT_YET, LEAVE: LEAVE_VALUES},
        qr_sent={LINKED},
        presences={UNLINKED: Presence(online=True, camera_on=True)},
    )
    await service(fakes, kst(10, 15)).run()
    assert fakes.added == {}

    # QR DM을 받았지만 그사이 QR을 찍었으면 ZEP 점검을 한다
    fakes = Fakes(hrd={LINKED: ENTERED, LEAVE: LEAVE_VALUES}, qr_sent={LINKED})
    await service(fakes, kst(10, 11)).run()
    assert fakes.added[LINKED] == [DmKind.ZEP_ABSENT]


async def test_zep_check_window_is_five_minutes() -> None:
    fakes = Fakes()
    assert (await service(fakes, kst(10, 16)).run()).zep_checked == 0
    assert fakes.added == {}


async def test_no_checks_on_non_monitoring_day_or_without_settings() -> None:
    fakes = Fakes(holidays={DAY})
    assert (await service(fakes, kst(10, 11)).run()).zep_checked == 0
    fakes = Fakes(settings=None)
    assert (await service(fakes, kst(10, 11)).run()).zep_checked == 0
