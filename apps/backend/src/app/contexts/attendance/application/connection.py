"""봇 연결 상태와 Slack·Discord 디렉터리 조회 (decisions T5·T10).

원본: `/api/connection`·`/api/directory`·`/api/setup/discord`.

- 토큰은 환경 변수에만 있고 응답에 넣지 않는다.
- 연결 상태는 실패해도 오류 대신 상태(`error`)로 보여 준다.
- 디렉터리(채널·멤버)는 console이면 빈 목록, 설정이 없거나 호출이 실패하면 503.
"""

from dataclasses import dataclass
from typing import Literal

from app.contexts.attendance.domain.messaging import (
    DirectoryChannel,
    DirectoryMember,
    DiscordDirectory,
    MessagingError,
    SlackDirectory,
)
from app.shared.errors import ServiceUnavailableError

DriverState = Literal["console", "not_configured", "ready"]
ConnectionState = Literal["console", "not_configured", "connected", "error"]


@dataclass(frozen=True, slots=True)
class SlackStatus:
    state: ConnectionState
    team_id: str | None = None
    team_name: str | None = None
    bot_name: str | None = None
    team_matches: bool | None = None  # SLACK_WORKSPACE_ID가 있으면 일치 여부
    error: str | None = None


@dataclass(frozen=True, slots=True)
class DiscordStatus:
    state: ConnectionState
    bot_name: str | None = None
    guild_count: int | None = None
    error: str | None = None


@dataclass(frozen=True, slots=True)
class ConnectionStatus:
    slack: SlackStatus
    discord: DiscordStatus


class AttendanceConnectionService:
    def __init__(
        self,
        *,
        slack_state: DriverState,
        slack: SlackDirectory | None,
        expected_team_id: str,
        discord_state: DriverState,
        discord: DiscordDirectory | None,
    ) -> None:
        self._slack_state = slack_state
        self._slack = slack
        self._team_id = expected_team_id
        self._discord_state = discord_state
        self._discord = discord

    async def status(self) -> ConnectionStatus:
        return ConnectionStatus(
            slack=await self._slack_status(), discord=await self._discord_status()
        )

    async def slack_ready(self) -> bool:
        """감시 시작 조건 (T15): 실제 Slack 연결이 되고 워크스페이스가 맞을 때만."""
        slack = await self._slack_status()
        return slack.state == "connected" and slack.team_matches is not False

    async def slack_status(self) -> SlackStatus:
        return await self._slack_status()

    @property
    def discord_state(self) -> DriverState:
        return self._discord_state if self._discord is None else "ready"

    async def slack_channel(self, channel_id: str) -> DirectoryChannel | None:
        """설정 점검용. Slack 봇이 없으면 None, 호출 실패는 `MessagingError`."""
        return None if self._slack is None else await self._slack.channel(channel_id)

    async def discord_guild_name(self, guild_id: str) -> str | None:
        """설정 점검용. 봇이 없거나 서버에 없으면 None, 호출 실패는 `MessagingError`."""
        return None if self._discord is None else await self._discord.guild_name(guild_id)

    async def _slack_status(self) -> SlackStatus:
        if self._slack is None:
            return SlackStatus(
                state="console" if self._slack_state == "console" else "not_configured"
            )
        try:
            me = await self._slack.identity()
        except MessagingError as e:
            return SlackStatus(state="error", error=e.reason)
        return SlackStatus(
            state="connected",
            team_id=me.team_id,
            team_name=me.team_name,
            bot_name=me.bot_name,
            team_matches=(me.team_id == self._team_id) if self._team_id else None,
        )

    async def _discord_status(self) -> DiscordStatus:
        if self._discord is None:
            state: ConnectionState = (
                "console" if self._discord_state == "console" else "not_configured"
            )
            return DiscordStatus(state=state)
        try:
            name = await self._discord.bot_name()
            count = await self._discord.guild_count()
        except MessagingError as e:
            return DiscordStatus(state="error", error=e.reason)
        return DiscordStatus(state="connected", bot_name=name, guild_count=count)

    async def slack_channels(self) -> list[DirectoryChannel]:
        slack = self._require_slack()
        if slack is None:
            return []
        try:
            channels = await slack.channels()
        except MessagingError as e:
            raise _slack_failed() from e
        return sorted(channels, key=lambda c: c.name)

    async def slack_members(self) -> list[DirectoryMember]:
        slack = self._require_slack()
        if slack is None:
            return []
        try:
            members = await slack.members()
        except MessagingError as e:
            raise _slack_failed() from e
        return sorted(members, key=lambda m: m.name)

    async def discord_channels(self, guild_id: str) -> list[DirectoryChannel]:
        if self._discord is None:
            if self._discord_state == "console":
                return []
            raise ServiceUnavailableError(
                "Discord 봇 연결이 설정되지 않았습니다.", code="discord_not_configured"
            )
        try:
            return await self._discord.text_channels(guild_id)
        except MessagingError as e:
            raise ServiceUnavailableError(
                "Discord에서 채널 목록을 가져오지 못했습니다. "
                "봇이 서버에 들어가 있는지 확인해 주세요.",
                code="discord_unavailable",
            ) from e

    def discord_for_use(self) -> DiscordDirectory | None:
        """수강생 디스코드(멤버 고르기·시험 DM)용. console이면 None, 설정이 없으면 503."""
        if self._discord is None and self._discord_state != "console":
            raise ServiceUnavailableError(
                "Discord 봇 연결이 설정되지 않았습니다.", code="discord_not_configured"
            )
        return self._discord

    def slack_for_write(self) -> SlackDirectory:
        """채널 만들기용. 실제 Slack이 없으면(console·설정 없음) 503."""
        if self._slack is None:
            raise ServiceUnavailableError(
                "Slack 봇 연결이 설정되지 않았습니다.", code="slack_not_configured"
            )
        return self._slack

    def _require_slack(self) -> SlackDirectory | None:
        """console이면 None(빈 목록), 설정이 없으면 503."""
        if self._slack is None and self._slack_state != "console":
            raise ServiceUnavailableError(
                "Slack 봇 연결이 설정되지 않았습니다.", code="slack_not_configured"
            )
        return self._slack


def _slack_failed() -> ServiceUnavailableError:
    return ServiceUnavailableError(
        "Slack에서 목록을 가져오지 못했습니다. 잠시 후 다시 시도해 주세요.",
        code="slack_unavailable",
    )
