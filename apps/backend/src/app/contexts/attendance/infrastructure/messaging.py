"""Slack·Discord 클라이언트를 출결 응용 계층 Protocol로 감싼다.

SlackDirectory·DiscordDirectory 구현. 외부 오류는 `MessagingError(reason)`으로 바꾼다.
reason은 상대 서비스의 오류 코드만 담는다(토큰·본문 없음).
"""

import logging
from typing import Any

from app.contexts.attendance.domain.messaging import (
    DirectoryChannel,
    DirectoryMember,
    MessagingError,
    PostedMessage,
    SlackIdentity,
)
from app.integrations.discord.client import DiscordApiError, DiscordClient
from app.integrations.slack.client import SlackApiError, SlackWebClient

logger = logging.getLogger(__name__)

CONSOLE_TS = "console"


class SlackGateway:
    def __init__(self, client: SlackWebClient) -> None:
        self._client = client

    async def identity(self) -> SlackIdentity:
        try:
            auth = await self._client.auth_test()
        except SlackApiError as e:
            raise MessagingError(e.error) from e
        return SlackIdentity(team_id=auth.team_id, team_name=auth.team_name, bot_name=auth.bot_name)

    async def channels(self) -> list[DirectoryChannel]:
        try:
            rows = await self._client.list_channels()
        except SlackApiError as e:
            raise MessagingError(e.error) from e
        return [
            DirectoryChannel(id=c.id, name=c.name, is_private=c.is_private, is_member=c.is_member)
            for c in rows
        ]

    async def members(self) -> list[DirectoryMember]:
        try:
            rows = await self._client.list_members()
        except SlackApiError as e:
            raise MessagingError(e.error) from e
        return [DirectoryMember(id=m.id, name=m.name, real_name=m.real_name) for m in rows]

    async def channel(self, channel_id: str) -> DirectoryChannel | None:
        try:
            c = await self._client.channel_info(channel_id)
        except SlackApiError as e:
            raise MessagingError(e.error) from e
        if c is None:
            return None
        return DirectoryChannel(
            id=c.id, name=c.name, is_private=c.is_private, is_member=c.is_member
        )

    async def create_private_channel(self, name: str) -> DirectoryChannel:
        try:
            c = await self._client.create_private_channel(name)
        except SlackApiError as e:
            raise MessagingError(e.error) from e
        return DirectoryChannel(id=c.id, name=c.name, is_private=True, is_member=True)

    async def invite(self, channel_id: str, user_ids: list[str]) -> dict[str, str]:
        return await self._client.invite(channel_id, user_ids)


class SlackPosterGateway:
    """과정 알림 채널 발송 (AT-13a)."""

    def __init__(self, client: SlackWebClient) -> None:
        self._client = client

    async def post(
        self, channel_id: str, text: str, blocks: list[dict[str, Any]], color: str | None = None
    ) -> PostedMessage:
        try:
            posted = await self._client.post_message(channel_id, text, blocks, color)
        except SlackApiError as e:
            raise MessagingError(e.error) from e
        return PostedMessage(channel_id=posted.channel_id, ts=posted.ts)

    async def update(
        self,
        channel_id: str,
        ts: str,
        text: str,
        blocks: list[dict[str, Any]],
        color: str | None = None,
    ) -> None:
        try:
            await self._client.update_message(channel_id, ts, text, blocks, color)
        except SlackApiError as e:
            raise MessagingError(e.error) from e

    async def open_view(self, trigger_id: str, view: dict[str, Any]) -> None:
        try:
            await self._client.open_view(trigger_id, view)
        except SlackApiError as e:
            raise MessagingError(e.error) from e

    async def post_ephemeral(self, channel_id: str, user_id: str, text: str) -> None:
        try:
            await self._client.post_ephemeral(channel_id, user_id, text)
        except SlackApiError as e:
            raise MessagingError(e.error) from e


class ConsoleSlackPoster:
    """console 드라이버: 보내지 않고 로그(발송 id·채널만)를 남긴 뒤 보낸 것으로 본다."""

    async def post(
        self, channel_id: str, text: str, blocks: list[dict[str, Any]], color: str | None = None
    ) -> PostedMessage:
        logger.info("[console] Slack 알림 (채널 %s, 블록 %d개)", channel_id, len(blocks))
        return PostedMessage(channel_id=channel_id, ts=CONSOLE_TS)

    async def update(
        self,
        channel_id: str,
        ts: str,
        text: str,
        blocks: list[dict[str, Any]],
        color: str | None = None,
    ) -> None:
        logger.info("[console] Slack 알림 수정 (채널 %s)", channel_id)

    async def open_view(self, trigger_id: str, view: dict[str, Any]) -> None:
        logger.info("[console] Slack 창 열기 (%s)", view.get("callback_id"))

    async def post_ephemeral(self, channel_id: str, user_id: str, text: str) -> None:
        logger.info("[console] Slack 안내 (채널 %s)", channel_id)


class DiscordGateway:
    def __init__(self, client: DiscordClient) -> None:
        self._client = client

    async def bot_name(self) -> str:
        try:
            return (await self._client.get_me()).name
        except DiscordApiError as e:
            raise MessagingError(_reason(e)) from e

    async def guild_count(self) -> int:
        try:
            return len(await self._client.list_guilds())
        except DiscordApiError as e:
            raise MessagingError(_reason(e)) from e

    async def text_channels(self, guild_id: str) -> list[DirectoryChannel]:
        try:
            rows = await self._client.list_text_channels(guild_id)
        except DiscordApiError as e:
            raise MessagingError(_reason(e)) from e
        return [DirectoryChannel(id=c.id, name=c.name) for c in rows]

    async def guild_name(self, guild_id: str) -> str | None:
        try:
            guild = await self._client.get_guild(guild_id)
        except DiscordApiError as e:
            raise MessagingError(_reason(e)) from e
        return guild.name if guild else None

    async def guild_members(self, guild_id: str) -> list[DirectoryMember]:
        try:
            rows = await self._client.list_members(guild_id)
        except DiscordApiError as e:
            raise MessagingError(_reason(e)) from e
        return [DirectoryMember(id=m.id, name=m.name, real_name=m.username) for m in rows]

    async def send_direct_message(self, user_id: str, content: str) -> None:
        try:
            await self._client.send_direct_message(user_id, content)
        except DiscordApiError as e:
            raise MessagingError(_reason(e)) from e


# Discord 오류 코드 → 이유 (DM 실패를 나눠 보여 준다)
_DISCORD_CODES = {50007: "dm_blocked", 10013: "unknown_user", 50035: "unknown_user"}


def _reason(error: DiscordApiError) -> str:
    if error.status == 0:
        return "network_error"
    return _DISCORD_CODES.get(error.code or 0) or f"http_{error.status}"
