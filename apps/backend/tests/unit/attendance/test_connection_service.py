"""봇 연결 상태·디렉터리 (decisions T5·T10): console·설정 없음·연결·실패."""

from dataclasses import dataclass, field

import httpx
import pytest

from app.contexts.attendance.application.connection import AttendanceConnectionService, DriverState
from app.contexts.attendance.domain.messaging import (
    DirectoryChannel,
    DirectoryMember,
    MessagingError,
    SlackIdentity,
)
from app.core.config import Settings
from app.core.messaging import build_discord, build_slack
from app.shared.errors import ServiceUnavailableError

pytestmark = pytest.mark.unit


@dataclass
class FakeSlack:
    fail: str | None = None
    team_id: str = "T1"

    async def identity(self) -> SlackIdentity:
        if self.fail:
            raise MessagingError(self.fail)
        return SlackIdentity(team_id=self.team_id, team_name="오즈", bot_name="zep-bot")

    async def channels(self) -> list[DirectoryChannel]:
        if self.fail:
            raise MessagingError(self.fail)
        return [DirectoryChannel(id="C2", name="z"), DirectoryChannel(id="C1", name="a")]

    async def members(self) -> list[DirectoryMember]:
        return [DirectoryMember(id="U2", name="이"), DirectoryMember(id="U1", name="김")]

    async def channel(self, channel_id: str) -> DirectoryChannel | None:
        return None

    async def create_private_channel(self, name: str) -> DirectoryChannel:
        return DirectoryChannel(id="C0NEW00001", name=name, is_private=True)

    async def invite(self, channel_id: str, user_ids: list[str]) -> dict[str, str]:
        return {}


@dataclass
class FakeDiscord:
    fail: str | None = None
    channels: list[DirectoryChannel] = field(default_factory=list)

    async def bot_name(self) -> str:
        if self.fail:
            raise MessagingError(self.fail)
        return "출결 봇"

    async def guild_count(self) -> int:
        return 3

    async def text_channels(self, guild_id: str) -> list[DirectoryChannel]:
        if self.fail:
            raise MessagingError(self.fail)
        return self.channels

    async def guild_name(self, guild_id: str) -> str | None:
        return None

    async def guild_members(self, guild_id: str) -> list[DirectoryMember]:
        return []

    async def send_direct_message(self, user_id: str, content: str) -> None:
        return None


def service(
    *,
    slack_state: DriverState = "ready",
    slack: FakeSlack | None = None,
    team_id: str = "",
    discord_state: DriverState = "ready",
    discord: FakeDiscord | None = None,
) -> AttendanceConnectionService:
    return AttendanceConnectionService(
        slack_state=slack_state,
        slack=slack,
        expected_team_id=team_id,
        discord_state=discord_state,
        discord=discord,
    )


async def test_console_status_and_empty_directories() -> None:
    svc = service(slack_state="console", discord_state="console")
    status = await svc.status()
    assert (status.slack.state, status.discord.state) == ("console", "console")
    assert await svc.slack_channels() == []
    assert await svc.slack_members() == []
    assert await svc.discord_channels("10") == []


async def test_not_configured_status_and_503() -> None:
    svc = service(slack_state="not_configured", discord_state="not_configured")
    status = await svc.status()
    assert (status.slack.state, status.discord.state) == ("not_configured", "not_configured")
    for call, code in (
        (svc.slack_channels(), "slack_not_configured"),
        (svc.slack_members(), "slack_not_configured"),
        (svc.discord_channels("10"), "discord_not_configured"),
    ):
        with pytest.raises(ServiceUnavailableError) as exc:
            await call
        assert exc.value.code == code


@pytest.mark.parametrize(("expected", "matches"), [("", None), ("T1", True), ("T9", False)])
async def test_connected_status_checks_team(expected: str, matches: bool | None) -> None:
    status = await service(slack=FakeSlack(), team_id=expected, discord=FakeDiscord()).status()
    assert status.slack.state == "connected"
    assert (status.slack.team_name, status.slack.bot_name) == ("오즈", "zep-bot")
    assert status.slack.team_matches is matches
    assert (status.discord.state, status.discord.bot_name, status.discord.guild_count) == (
        "connected",
        "출결 봇",
        3,
    )


async def test_failure_is_status_not_error() -> None:
    status = await service(
        slack=FakeSlack(fail="invalid_auth"), discord=FakeDiscord(fail="http_401")
    ).status()
    assert (status.slack.state, status.slack.error) == ("error", "invalid_auth")
    assert (status.discord.state, status.discord.error) == ("error", "http_401")


async def test_directories_sorted_and_failures_503() -> None:
    svc = service(slack=FakeSlack(), discord=FakeDiscord(channels=[DirectoryChannel("5", "안내")]))
    assert [c.id for c in await svc.slack_channels()] == ["C1", "C2"]
    assert [m.id for m in await svc.slack_members()] == ["U1", "U2"]
    assert [c.id for c in await svc.discord_channels("10")] == ["5"]
    failing = service(slack=FakeSlack(fail="ratelimited"), discord=FakeDiscord(fail="http_403"))
    with pytest.raises(ServiceUnavailableError) as slack_exc:
        await failing.slack_channels()
    assert slack_exc.value.code == "slack_unavailable"
    with pytest.raises(ServiceUnavailableError) as discord_exc:
        await failing.discord_channels("10")
    assert discord_exc.value.code == "discord_unavailable"


@pytest.mark.parametrize(
    ("values", "slack_state", "discord_state"),
    [
        ({}, "console", "console"),
        ({"environment": "production"}, "not_configured", "not_configured"),
        (
            {"slack_driver": "slack", "discord_driver": "discord"},
            "not_configured",
            "not_configured",
        ),
        (
            {
                "slack_driver": "slack",
                "slack_bot_token": "xoxb",
                "discord_driver": "discord",
                "discord_bot_token": "abc",
            },
            "ready",
            "ready",
        ),
    ],
)
async def test_driver_selection(
    values: dict[str, str], slack_state: str, discord_state: str
) -> None:
    base = {
        "environment": "local",
        "slack_driver": "console",
        "slack_bot_token": "",
        "discord_driver": "console",
        "discord_bot_token": "",
    }
    settings = Settings(_env_file=None, **{**base, **values})  # type: ignore[arg-type]
    async with httpx.AsyncClient() as http:
        slack, discord = build_slack(settings, http), build_discord(settings, http)
    assert (slack.state, discord.state) == (slack_state, discord_state)
    assert (slack.client is not None) is (slack_state == "ready")
    assert (discord.client is not None) is (discord_state == "ready")
