"""출결 수강생 연결 (AT-4a·AT-4c, decisions T3·T31·T33): 동명이인 표시·감시 제외·저장 규칙."""

import uuid
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime
from typing import Any

import pytest

from app.contexts.attendance.application.roster import (
    AttendanceRosterService,
    RosterLink,
    RosterStudent,
    build_entries,
)
from app.contexts.attendance.application.settings_service import AttendanceCohort
from app.core.clock import FixedClock
from app.shared.errors import BusinessRuleViolation, ConflictError, NotFoundError

pytestmark = pytest.mark.unit

TODAY = date(2026, 12, 10)
NOW = datetime(2026, 12, 10, 1, 0, tzinfo=UTC)  # KST 10:00
COHORT = AttendanceCohort(
    cohort_id=uuid.uuid4(),
    bootcamp_id=uuid.uuid4(),
    slack_channel_id=None,
    bootcamp_code="AH",
    cohort_number=7,
)


def student(name: str, status: str = "ENROLLED", **link: Any) -> RosterStudent:
    return RosterStudent(
        student_id=uuid.uuid4(),
        name=name,
        status=status,
        link=RosterLink(**link),
    )


def auto(nickname: str) -> dict[str, Any]:
    return {"zep_nickname": nickname, "zep_nickname_source": "auto"}


def test_entries_duplicate_and_exclusions() -> None:
    rows = [
        student("김수강", **auto("AH_07_김수강")),
        student("홍길동", **auto("AH_07_홍길동A")),
        student("홍길동", **auto("AH_07_홍길동B")),
        student("박하차", status="DROPPED", **auto("AH_07_박하차")),
        student(
            "최휴가",
            paused_from=date(2026, 12, 9),
            paused_until=date(2026, 12, 10),
            pause_reason="병가",
        ),
        student("정예정", paused_from=date(2026, 12, 11), pause_reason="예비군"),
        student("한무기한", paused_from=date(2026, 12, 1), pause_reason="장기 휴가"),
    ]
    entries = {(e.student.name, e.student.link.zep_nickname): e for e in build_entries(rows, TODAY)}
    assert entries[("홍길동", "AH_07_홍길동A")].duplicate_name is True
    assert entries[("김수강", "AH_07_김수강")].duplicate_name is False
    by_name = {e.student.name: e for e in build_entries(rows, TODAY)}
    assert (by_name["박하차"].monitored, by_name["박하차"].excluded_reason) == (
        False,
        "not_enrolled",
    )
    assert by_name["최휴가"].excluded_reason == "paused"
    assert by_name["정예정"].monitored is True  # 아직 시작 전
    assert by_name["한무기한"].excluded_reason == "paused"


def test_entries_vacation_day() -> None:
    """승인된 휴가 날은 감시 제외(휴가), 일시 감시 제외가 먼저다 (VA-3c-2, V18)."""
    rows = [
        replace(student("오늘휴가"), vacation_days=frozenset({TODAY})),
        replace(student("내일휴가"), vacation_days=frozenset({date(2026, 12, 11)})),
        replace(
            student("둘다", paused_from=date(2026, 12, 1), pause_reason="병가"),
            vacation_days=frozenset({TODAY}),
        ),
    ]
    by_name = {e.student.name: e for e in build_entries(rows, TODAY)}
    assert (by_name["오늘휴가"].monitored, by_name["오늘휴가"].excluded_reason) == (
        False,
        "vacation",
    )
    assert (by_name["내일휴가"].monitored, by_name["내일휴가"].excluded_reason) == (True, None)
    assert by_name["둘다"].excluded_reason == "paused"


@dataclass
class FakeDirectory:
    students: list[RosterStudent]
    saved: list[tuple[uuid.UUID, RosterLink]] = field(default_factory=list)
    auto_value: str = "AH_07_자동"

    async def cohort(self, cohort_id: uuid.UUID) -> AttendanceCohort | None:
        return COHORT if cohort_id == COHORT.cohort_id else None

    async def roster(self, cohort_id: uuid.UUID) -> list[RosterStudent]:
        return list(self.students)

    async def save_roster_link(
        self, student_id: uuid.UUID, link: RosterLink, *, actor_id: uuid.UUID
    ) -> None:
        self.saved.append((student_id, link))
        if link.zep_nickname is None:  # 학사가 자동 값을 다시 채운다
            link = replace(link, zep_nickname=self.auto_value, zep_nickname_source="auto")
        self.students = [
            replace(s, link=link) if s.student_id == student_id else s for s in self.students
        ]


def service(directory: FakeDirectory) -> AttendanceRosterService:
    return AttendanceRosterService(directory=directory, clock=FixedClock(NOW))


async def test_update_sources() -> None:
    kim = student("김수강", **auto("AH_07_김수강"))
    directory = FakeDirectory([kim])
    svc, actor = service(directory), uuid.uuid4()

    # 지금 값 그대로면 출처를 바꾸지 않는다
    entry = await svc.update(
        COHORT.cohort_id, kim.student_id, RosterLink(zep_nickname=" AH_07_김수강 "), actor_id=actor
    )
    assert directory.saved[-1][1].zep_nickname_source == "auto"
    assert entry.student.link.zep_nickname == "AH_07_김수강"

    # 다른 값이면 직접 지정
    entry = await svc.update(
        COHORT.cohort_id, kim.student_id, RosterLink(zep_nickname="김수강(AH7)"), actor_id=actor
    )
    assert entry.student.link.zep_nickname_source == "manual"

    # 비우면 자동으로 되돌림 (학사가 다시 채움)
    entry = await svc.update(
        COHORT.cohort_id, kim.student_id, RosterLink(zep_nickname="  "), actor_id=actor
    )
    assert directory.saved[-1][1].zep_nickname is None
    assert (entry.student.link.zep_nickname, entry.student.link.zep_nickname_source) == (
        "AH_07_자동",
        "auto",
    )


async def test_update_pause_rules() -> None:
    kim = student("김수강")
    directory = FakeDirectory([kim])
    svc = service(directory)
    with pytest.raises(BusinessRuleViolation):
        await svc.update(
            COHORT.cohort_id,
            kim.student_id,
            RosterLink(paused_from=TODAY, pause_reason="  "),
            actor_id=uuid.uuid4(),
        )
    await svc.update(
        COHORT.cohort_id,
        kim.student_id,
        RosterLink(paused_until=TODAY, pause_reason="무시"),
        actor_id=uuid.uuid4(),
    )
    saved = directory.saved[-1][1]
    assert (saved.paused_until, saved.pause_reason) == (None, None)


async def test_update_conflicts() -> None:
    kim = student("김수강", **auto("AH_07_김수강"))
    lee = student("이수강", zep_nickname="저장닉", zep_nickname_source="manual")
    discord = student("최디코", discord_user_id="123456789012345678")
    svc = service(FakeDirectory([kim, lee, discord]))
    for link, code in [
        (RosterLink(zep_nickname="저장닉"), "attendance_nickname_taken"),
        (RosterLink(zep_nickname="ah_07_김수강"), "attendance_nickname_taken"),  # 대소문자 무시
        (RosterLink(discord_user_id="123456789012345678"), "attendance_discord_taken"),
    ]:
        target = discord if link.zep_nickname else kim
        with pytest.raises(ConflictError) as e:
            await svc.update(COHORT.cohort_id, target.student_id, link, actor_id=uuid.uuid4())
        assert e.value.code == code


async def test_not_found() -> None:
    svc = service(FakeDirectory([]))
    with pytest.raises(NotFoundError):
        await svc.roster(uuid.uuid4())
    with pytest.raises(NotFoundError):
        await svc.update(COHORT.cohort_id, uuid.uuid4(), RosterLink(), actor_id=uuid.uuid4())
