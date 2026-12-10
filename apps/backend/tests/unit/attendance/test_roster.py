"""출결 수강생 연결 (AT-4a, decisions T3·T18·T31): 기본 닉네임·동명이인·감시 제외·유일성."""

import uuid
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime

import pytest

from app.contexts.attendance.application.roster import (
    AttendanceRosterService,
    RosterLink,
    RosterStudent,
    build_entries,
    default_nickname,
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


def student(name: str, status: str = "ENROLLED", **link: object) -> RosterStudent:
    return RosterStudent(
        student_id=uuid.uuid4(),
        name=name,
        status=status,
        link=RosterLink(**link),  # type: ignore[arg-type]  # 테스트용 키워드
    )


def test_default_nickname() -> None:
    assert default_nickname("AH", 7, "홍길동") == "AH_7_홍길동"


def test_entries_nickname_source_and_exclusions() -> None:
    rows = [
        student("김수강"),
        student("이저장", zep_nickname="이저장(AH7)"),
        student("박하차", status="DROPPED"),
        student(
            "최휴가",
            paused_from=date(2026, 12, 9),
            paused_until=date(2026, 12, 10),
            pause_reason="병가",
        ),
        student("정예정", paused_from=date(2026, 12, 11), pause_reason="예비군"),
        student("한무기한", paused_from=date(2026, 12, 1), pause_reason="장기 휴가"),
    ]
    entries = {e.student.name: e for e in build_entries(COHORT, rows, TODAY)}
    assert (entries["김수강"].nickname, entries["김수강"].nickname_source) == (
        "AH_7_김수강",
        "default",
    )
    assert (entries["이저장"].nickname, entries["이저장"].nickname_source) == (
        "이저장(AH7)",
        "saved",
    )
    assert entries["이저장"].default_nickname == "AH_7_이저장"
    assert (entries["박하차"].monitored, entries["박하차"].excluded_reason) == (
        False,
        "not_enrolled",
    )
    assert entries["최휴가"].excluded_reason == "paused"  # 끝일 포함
    assert entries["정예정"].monitored is True  # 아직 시작 전
    assert entries["한무기한"].excluded_reason == "paused"  # 끝 없음


def test_same_name_needs_nickname_until_saved() -> None:
    a, b = student("홍길동"), student("홍길동")
    dropped = student("홍길동", status="DROPPED")
    entries = build_entries(COHORT, [a, b, dropped], TODAY)
    assert [e.needs_nickname for e in entries] == [True, True, False]

    saved_a = replace(a, link=RosterLink(zep_nickname="홍길동A"))
    entries = build_entries(COHORT, [saved_a, b, dropped], TODAY)
    assert [e.needs_nickname for e in entries] == [False, False, False]


@dataclass
class Directory:
    students: list[RosterStudent]
    saved: list[tuple[uuid.UUID, RosterLink]] = field(default_factory=list)
    exists: bool = True

    async def cohort(self, cohort_id: uuid.UUID) -> AttendanceCohort | None:
        return COHORT if self.exists else None

    async def roster(self, cohort_id: uuid.UUID) -> list[RosterStudent]:
        return self.students

    async def save_roster_link(
        self, student_id: uuid.UUID, link: RosterLink, *, actor_id: uuid.UUID
    ) -> None:
        self.saved.append((student_id, link))


def service(directory: Directory) -> AttendanceRosterService:
    return AttendanceRosterService(directory=directory, clock=FixedClock(NOW))


async def test_update_normalizes_and_clears_default_nickname() -> None:
    target = student("김수강")
    directory = Directory([target, student("이수강")])
    entry = await service(directory).update(
        COHORT.cohort_id,
        target.student_id,
        RosterLink(
            zep_nickname=" AH_7_김수강 ",
            discord_user_id=" 123456789012345678 ",
            paused_until=date(2026, 12, 31),  # 시작일 없이 온 끝일은 버린다
            pause_reason="  ",
        ),
        actor_id=uuid.uuid4(),
    )
    assert directory.saved == [
        (target.student_id, RosterLink(discord_user_id="123456789012345678"))
    ]
    assert (entry.nickname_source, entry.student.link.discord_user_id) == (
        "default",
        "123456789012345678",
    )


async def test_update_pause_needs_reason_and_marks_excluded() -> None:
    target = student("김수강")
    directory = Directory([target])
    with pytest.raises(BusinessRuleViolation):
        await service(directory).update(
            COHORT.cohort_id,
            target.student_id,
            RosterLink(paused_from=TODAY),
            actor_id=uuid.uuid4(),
        )
    entry = await service(directory).update(
        COHORT.cohort_id,
        target.student_id,
        RosterLink(paused_from=TODAY, pause_reason=" 병가 "),
        actor_id=uuid.uuid4(),
    )
    assert (entry.excluded_reason, entry.student.link.pause_reason) == ("paused", "병가")


async def test_update_conflicts_with_other_students() -> None:
    target = student("김수강")
    other = student("이수강", discord_user_id="123456789012345678")
    saved = student("박수강", zep_nickname="pz")
    directory = Directory([target, other, saved])
    svc = service(directory)
    for link, code in [
        (RosterLink(zep_nickname="AH_7_이수강"), "attendance_nickname_taken"),  # 남의 기본값
        (RosterLink(zep_nickname="pz"), "attendance_nickname_taken"),  # 남의 저장값
        (RosterLink(discord_user_id="123456789012345678"), "attendance_discord_taken"),
    ]:
        with pytest.raises(ConflictError) as e:
            await svc.update(COHORT.cohort_id, target.student_id, link, actor_id=uuid.uuid4())
        assert e.value.code == code
    assert directory.saved == []


async def test_same_name_default_does_not_conflict() -> None:
    a, b = student("홍길동"), student("홍길동")
    directory = Directory([a, b])
    entry = await service(directory).update(
        COHORT.cohort_id, a.student_id, RosterLink(), actor_id=uuid.uuid4()
    )
    assert entry.needs_nickname is True
    entry = await service(directory).update(
        COHORT.cohort_id, a.student_id, RosterLink(zep_nickname="홍길동A"), actor_id=uuid.uuid4()
    )
    assert entry.needs_nickname is False


async def test_update_unknown_student_and_cohort() -> None:
    with pytest.raises(NotFoundError) as e:
        await service(Directory([student("김수강")])).update(
            COHORT.cohort_id, uuid.uuid4(), RosterLink(), actor_id=uuid.uuid4()
        )
    assert e.value.code == "student_not_found"
    with pytest.raises(NotFoundError):
        await service(Directory([], exists=False)).roster(COHORT.cohort_id)
