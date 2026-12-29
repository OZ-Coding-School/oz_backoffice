"""알림·DM 종류별 미리보기·시험 발송 서비스 (decisions T91)."""

import uuid
from collections.abc import Collection
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import pytest

from app.contexts.attendance.application.notice_previews import NoticePreviewService
from app.contexts.attendance.application.settings_service import (
    AlertStaff,
    AlertStaffMember,
    AttendanceCohort,
)
from app.contexts.attendance.domain.enums import (
    DmKind,
    SlackAlertKind,
)
from app.contexts.attendance.domain.messaging import (
    DirectoryChannel,
    DirectoryMember,
    DiscordDirectory,
    MessagingError,
    PostedMessage,
)
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.core.clock import FixedClock
from app.shared.errors import BusinessRuleViolation, NotFoundError, ServiceUnavailableError

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 23, 5, 0, tzinfo=UTC)  # 14:00 KST 수요일
CHANNEL = "C0ALERT"
STAFF_DISCORD = "100000000000000001"


@dataclass
class FakePoster:
    fail: str | None = None
    posts: list[tuple[str, str, list[dict[str, Any]], str | None]] = field(default_factory=list)

    async def post(
        self, channel_id: str, text: str, blocks: list[dict[str, Any]], color: str | None = None
    ) -> PostedMessage:
        if self.fail:
            raise MessagingError(self.fail)
        self.posts.append((channel_id, text, blocks, color))
        return PostedMessage(channel_id=channel_id, ts="1.1")

    async def update(
        self,
        channel_id: str,
        ts: str,
        text: str,
        blocks: list[dict[str, Any]],
        color: str | None = None,
    ) -> None:
        raise AssertionError


@dataclass
class FakeDiscord:
    fail: str | None = None
    sent: list[tuple[str, str]] = field(default_factory=list)

    async def bot_name(self) -> str:
        return "봇"

    async def guild_count(self) -> int:
        return 1

    async def text_channels(self, guild_id: str) -> list[DirectoryChannel]:
        return []

    async def guild_name(self, guild_id: str) -> str | None:
        return None

    async def guild_members(self, guild_id: str) -> list[DirectoryMember]:
        return []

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
    row: AttendanceCohort | None
    staff: AlertStaff = field(default_factory=AlertStaff)
    me: AlertStaffMember | None = None

    async def cohort(self, cohort_id: uuid.UUID) -> AttendanceCohort | None:
        return self.row

    async def alert_staff(self, cohort_id: uuid.UUID) -> AlertStaff:
        return self.staff

    async def staff_member(self, user_id: uuid.UUID) -> AlertStaffMember | None:
        return self.me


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


def member(name: str, slack: str | None, discord: str | None = None) -> AlertStaffMember:
    return AlertStaffMember(
        employee_id=uuid.uuid4(), name=name, slack_member_id=slack, discord_user_id=discord
    )


def cohort(channel: str | None = CHANNEL) -> AttendanceCohort:
    return AttendanceCohort(
        cohort_id=uuid.uuid4(),
        bootcamp_id=uuid.uuid4(),
        slack_channel_id=channel,
        bootcamp_code="AH",
        bootcamp_name="AI 헬스케어",
        cohort_number=8,
    )


def build(
    directory: Directory,
    *,
    poster: FakePoster | None = None,
    console: bool = False,
    discord: FakeDiscord | None = None,
    settings: AttendanceSettings | None = None,
) -> NoticePreviewService:
    return NoticePreviewService(
        settings=Settings(settings),
        directory=directory,
        discord=Access(discord),
        slack=poster,
        slack_console=console,
        clock=FixedClock(NOW),
        frontend_base_url="http://front/",
    )


async def test_previews_all_kinds_with_tags_and_names() -> None:
    row = cohort()
    staff = AlertStaff(
        assistants=(member("김조교", "UA"), member("이조교", None)),
        managers=(member("박매니저", "UM"),),
    )
    settings = AttendanceSettings(cohort_id=row.cohort_id, break_limit_minutes=15)
    result = await build(Directory(row, staff), settings=settings).previews(row.cohort_id)

    assert [p.kind for p in result.slack] == list(SlackAlertKind)  # 휴가 포함 (V16)
    assert [p.kind for p in result.dm] == list(DmKind)
    assert result.mention_names == {"UA": "김조교", "UM": "박매니저"}
    by_kind = {p.kind: p for p in result.slack}
    over = str(by_kind[SlackAlertKind.BREAK_OVER_LIMIT].blocks)
    assert "<@UA>" in over  # 휴식 알림은 조교만
    assert "<@UM>" not in over
    assert "<@UM>" in str(by_kind[SlackAlertKind.ABSENCE_TARGET].blocks)
    assert "<@UM>" in str(by_kind[SlackAlertKind.END_SUMMARY].blocks)
    vacation = str(by_kind[SlackAlertKind.VACATION_REQUESTED].blocks)
    assert "<@UA> <@UM>" in vacation  # 휴가 알림은 조교 + 매니저
    assert f"http://front/admin/attendance/vacations?cohort={row.cohort_id}" in vacation
    assert "AI 헬스케어 8기" in over
    assert f"http://front/admin/attendance/status?cohort={row.cohort_id}" in over
    assert by_kind[SlackAlertKind.BREAK_OVER_LIMIT].label == "1회 휴식 제한 초과"
    dm = {p.kind: p for p in result.dm}
    assert "휴식 제한 기준(15분)" in dm[DmKind.BREAK_OVER_LIMIT].content
    assert dm[DmKind.NO_CHECKOUT].label == "미퇴실 자동 결석 안내"


async def test_previews_unknown_cohort_404() -> None:
    with pytest.raises(NotFoundError):
        await build(Directory(None)).previews(uuid.uuid4())


async def test_slack_test_posts_test_message_without_tags() -> None:
    row = cohort()
    poster = FakePoster()
    staff = AlertStaff(assistants=(member("김조교", "UA"),))
    service = build(Directory(row, staff), poster=poster)

    result = await service.send_slack_test(row.cohort_id, SlackAlertKind.BREAK_OVER_LIMIT)
    assert (result.sent, result.channel_id) == (True, CHANNEL)
    ((channel, text, blocks, color),) = poster.posts
    assert channel == CHANNEL
    assert text.startswith("[테스트] ")
    assert "<@" not in str(blocks)
    assert blocks[0]["text"]["text"].startswith("⚠️ *[테스트] ")
    assert color is not None


async def test_vacation_slack_test_links_vacation_screen() -> None:
    row = cohort()
    poster = FakePoster()
    service = build(Directory(row, AlertStaff(assistants=(member("김조교", "UA"),))), poster=poster)

    await service.send_slack_test(row.cohort_id, SlackAlertKind.VACATION_REQUESTED)
    ((_, text, blocks, _),) = poster.posts
    assert text.startswith("[테스트] 휴가 신청 | ")
    assert "<@" not in str(blocks)
    assert blocks[0]["text"]["text"].startswith("🌴 *[테스트] 휴가 신청*")
    url = blocks[-1]["elements"][0]["url"]
    assert url == f"http://front/admin/attendance/vacations?cohort={row.cohort_id}"


async def test_slack_test_console_and_errors() -> None:
    row = cohort()
    console = build(Directory(row), console=True)
    result = await console.send_slack_test(row.cohort_id, SlackAlertKind.END_SUMMARY)
    assert result.sent is False

    with pytest.raises(BusinessRuleViolation) as e:
        await build(Directory(cohort(None)), poster=FakePoster()).send_slack_test(
            row.cohort_id, SlackAlertKind.END_SUMMARY
        )
    assert e.value.code == "attendance_slack_channel_missing"
    with pytest.raises(ServiceUnavailableError) as u:
        await build(Directory(row)).send_slack_test(row.cohort_id, SlackAlertKind.END_SUMMARY)
    assert u.value.code == "slack_not_configured"
    with pytest.raises(BusinessRuleViolation) as n:
        await build(Directory(row), poster=FakePoster(fail="not_in_channel")).send_slack_test(
            row.cohort_id, SlackAlertKind.END_SUMMARY
        )
    assert n.value.code == "slack_bot_not_in_channel"
    with pytest.raises(ServiceUnavailableError) as f:
        await build(Directory(row), poster=FakePoster(fail="http_500")).send_slack_test(
            row.cohort_id, SlackAlertKind.END_SUMMARY
        )
    assert f.value.code == "slack_unavailable"


async def test_dm_test_sends_sample_to_me() -> None:
    row = cohort()
    discord = FakeDiscord()
    me = member("김운영", None, STAFF_DISCORD)
    service = build(Directory(row, me=me), discord=discord)

    result = await service.send_dm_test(
        row.cohort_id, DmKind.BREAK_REMAINING, actor_id=uuid.uuid4()
    )
    assert result.sent is True
    ((to, content),) = discord.sent
    assert to == STAFF_DISCORD
    assert content == result.content
    assert content.startswith("## [테스트] [오즈코딩스쿨 2026.12.23(수) 잔여 휴식시간 안내]")
    assert "김오즈 님" in content

    console = build(Directory(row, me=me), discord=None)
    assert (
        await console.send_dm_test(row.cohort_id, DmKind.QR_MISSING, actor_id=uuid.uuid4())
    ).sent is False


@pytest.mark.parametrize(
    ("me", "fail", "code"),
    [
        (None, None, "staff_discord_id_missing"),
        ("no_discord", None, "staff_discord_id_missing"),
        ("ok", "dm_blocked", "discord_dm_blocked"),
        ("ok", "unknown_user", "discord_unknown_user"),
        ("ok", "http_500", "discord_unavailable"),
    ],
)
async def test_dm_test_errors(me: str | None, fail: str | None, code: str) -> None:
    row = cohort()
    staff_row = {
        None: None,
        "no_discord": member("김운영", None),
        "ok": member("김운영", None, STAFF_DISCORD),
    }[me]
    service = build(Directory(row, me=staff_row), discord=FakeDiscord(fail=fail))
    with pytest.raises((BusinessRuleViolation, ServiceUnavailableError)) as e:
        await service.send_dm_test(row.cohort_id, DmKind.QR_MISSING, actor_id=uuid.uuid4())
    assert getattr(e.value, "code", None) == code
