"""출결 수강생 디스코드 도구 (AT-4b, decisions T10·T31): 서버 멤버·시험 DM."""

import uuid
from collections.abc import Collection
from dataclasses import dataclass, field
from datetime import date

import pytest

from app.contexts.attendance.application.discord_tools import AttendanceDiscordService
from app.contexts.attendance.application.roster import RosterLink, RosterStudent
from app.contexts.attendance.application.settings_service import (
    AlertStaffMember,
    AttendanceCohort,
)
from app.contexts.attendance.domain.messaging import (
    DirectoryChannel,
    DirectoryMember,
    DiscordDirectory,
    MessagingError,
)
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.shared.errors import BusinessRuleViolation, NotFoundError, ServiceUnavailableError

pytestmark = pytest.mark.unit

GUILD = "900000000000000001"
STAFF_DISCORD = "100000000000000001"
TODAY = date(2026, 12, 16)  # 수요일


@dataclass
class FakeDiscord:
    in_guild: bool = True
    fail: str | None = None
    members: list[DirectoryMember] = field(default_factory=list)
    sent: list[tuple[str, str]] = field(default_factory=list)

    async def bot_name(self) -> str:
        return "봇"

    async def guild_count(self) -> int:
        return 1

    async def text_channels(self, guild_id: str) -> list[DirectoryChannel]:
        return []

    async def guild_name(self, guild_id: str) -> str | None:
        return "AH 7기" if self.in_guild else None

    async def guild_members(self, guild_id: str) -> list[DirectoryMember]:
        if self.fail:
            raise MessagingError(self.fail)
        return self.members

    async def send_direct_message(self, user_id: str, content: str) -> None:
        if self.fail:
            raise MessagingError(self.fail)
        self.sent.append((user_id, content))


@dataclass
class Access:
    discord: FakeDiscord | None

    def discord_for_use(self) -> DiscordDirectory | None:
        return self.discord


@dataclass
class Directory:
    cohort_row: AttendanceCohort | None
    students: list[RosterStudent] = field(default_factory=list)
    staff: AlertStaffMember | None = None

    async def cohort(self, cohort_id: uuid.UUID) -> AttendanceCohort | None:
        return self.cohort_row

    async def roster(self, cohort_id: uuid.UUID) -> list[RosterStudent]:
        return self.students

    async def save_roster_link(
        self, student_id: uuid.UUID, link: RosterLink, *, actor_id: uuid.UUID
    ) -> None:
        raise AssertionError

    async def staff_member(self, user_id: uuid.UUID) -> AlertStaffMember | None:
        return self.staff


@dataclass
class Settings:
    row: AttendanceSettings | None = None

    async def get_by_cohort(self, cohort_id: uuid.UUID) -> AttendanceSettings | None:
        return self.row

    async def list_by_cohorts(self, cohort_ids: Collection[uuid.UUID]) -> list[AttendanceSettings]:
        return []

    async def lock_by_cohort(self, cohort_id: uuid.UUID) -> AttendanceSettings | None:
        return self.row

    async def add(self, settings: AttendanceSettings) -> None:
        raise AssertionError

    async def save(self, settings: AttendanceSettings) -> None:
        raise AssertionError


def cohort(guild: str | None = GUILD) -> AttendanceCohort:
    return AttendanceCohort(
        cohort_id=uuid.uuid4(),
        bootcamp_id=uuid.uuid4(),
        slack_channel_id=None,
        discord_guild_id=guild,
        bootcamp_code="AH",
        cohort_number=7,
    )


def staff(discord: str | None = STAFF_DISCORD) -> AlertStaffMember:
    return AlertStaffMember(
        employee_id=uuid.uuid4(), name="김운영", slack_member_id=None, discord_user_id=discord
    )


def build(
    directory: Directory, discord: FakeDiscord | None, settings: AttendanceSettings | None = None
) -> AttendanceDiscordService:
    return AttendanceDiscordService(
        directory=directory, settings=Settings(settings), access=Access(discord)
    )


async def test_members_sorted_with_linked_student() -> None:
    linked = RosterStudent(
        student_id=uuid.uuid4(),
        name="홍길동",
        status="ENROLLED",
        link=RosterLink(discord_user_id="222222222222222222"),
    )
    discord = FakeDiscord(
        members=[
            DirectoryMember(id="222222222222222222", name="길동", real_name="gildong"),
            DirectoryMember(id="111111111111111111", name="가나", real_name="gana"),
        ]
    )
    row = cohort()
    members = await build(Directory(row, [linked]), discord).members(row.cohort_id)
    assert [(m.name, m.username, m.student_name) for m in members] == [
        ("가나", "gana", None),
        ("길동", "gildong", "홍길동"),
    ]
    assert members[1].student_id == linked.student_id


async def test_members_errors() -> None:
    row = cohort()
    with pytest.raises(NotFoundError):
        await build(Directory(None), FakeDiscord()).members(row.cohort_id)
    with pytest.raises(BusinessRuleViolation) as e:
        await build(Directory(cohort(None)), FakeDiscord()).members(row.cohort_id)
    assert e.value.code == "discord_guild_not_linked"
    with pytest.raises(BusinessRuleViolation) as e:
        await build(Directory(row), FakeDiscord(in_guild=False)).members(row.cohort_id)
    assert e.value.code == "discord_bot_not_in_guild"
    with pytest.raises(ServiceUnavailableError):
        await build(Directory(row), FakeDiscord(fail="http_500")).members(row.cohort_id)
    assert await build(Directory(row), None).members(row.cohort_id) == []  # console


async def test_send_test_sends_connection_text_to_staff() -> None:
    row = cohort()
    target = RosterStudent(
        student_id=uuid.uuid4(), name="홍길동", status="ENROLLED", link=RosterLink()
    )
    discord = FakeDiscord()
    service = build(Directory(row, [target], staff()), discord)

    result = await service.send_test(
        row.cohort_id, student_id=target.student_id, actor_id=uuid.uuid4()
    )
    assert result.sent is True
    ((to, content),) = discord.sent
    assert to == STAFF_DISCORD
    assert content == "[시험] 홍길동님, 출결 알림 디스코드 DM 연결을 확인하는 메시지입니다."

    # 수강생을 고르지 않으면 운영진 이름
    plain = build(Directory(row, [], staff()), FakeDiscord())
    result = await plain.send_test(row.cohort_id, student_id=None, actor_id=uuid.uuid4())
    assert result.content.startswith("[시험] 김운영님,")

    # console이면 보내지 않고 문구만
    console = build(Directory(row, [], staff()), None)
    result = await console.send_test(row.cohort_id, student_id=None, actor_id=uuid.uuid4())
    assert result.sent is False


@pytest.mark.parametrize(
    ("directory_staff", "fail", "code"),
    [
        (None, None, "staff_discord_id_missing"),
        ("no_discord", None, "staff_discord_id_missing"),
        ("ok", "dm_blocked", "discord_dm_blocked"),
        ("ok", "unknown_user", "discord_unknown_user"),
        ("ok", "http_500", "discord_unavailable"),
    ],
)
async def test_send_test_errors(directory_staff: str | None, fail: str | None, code: str) -> None:
    row = cohort()
    member = {None: None, "no_discord": staff(None), "ok": staff()}[directory_staff]
    service = build(Directory(row, [], member), FakeDiscord(fail=fail))
    with pytest.raises((BusinessRuleViolation, ServiceUnavailableError)) as e:
        await service.send_test(
            row.cohort_id,
            student_id=None,
            actor_id=uuid.uuid4(),
        )
    assert getattr(e.value, "code", None) == code


async def test_send_test_other_cohort_student_404() -> None:
    row = cohort()
    service = build(Directory(row, [], staff()), FakeDiscord())
    with pytest.raises(NotFoundError):
        await service.send_test(
            row.cohort_id,
            student_id=uuid.uuid4(),
            actor_id=uuid.uuid4(),
        )
