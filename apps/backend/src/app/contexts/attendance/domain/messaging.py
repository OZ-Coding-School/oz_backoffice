"""Slack·Discord 디렉터리 포트와 값 (decisions T5·T10).

응용 계층이 쓰고, infrastructure의 게이트웨이가 구현한다(외부 오류는 `MessagingError`로 바꾼다).
"""

from dataclasses import dataclass
from typing import Any, Protocol


class MessagingError(Exception):
    """Slack·Discord 호출 실패. reason은 상대 서비스의 오류 코드(`invalid_auth`, `http_403` 등)."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class SlackIdentity:
    team_id: str
    team_name: str
    bot_name: str


@dataclass(frozen=True, slots=True)
class DirectoryChannel:
    id: str
    name: str
    is_private: bool = False
    is_member: bool = True  # 봇이 채널에 들어가 있는지 (Discord는 항상 True)


@dataclass(frozen=True, slots=True)
class DirectoryMember:
    id: str
    name: str
    real_name: str = ""


class SlackDirectory(Protocol):
    async def identity(self) -> SlackIdentity: ...
    async def channels(self) -> list[DirectoryChannel]: ...
    async def members(self) -> list[DirectoryMember]: ...
    async def channel(self, channel_id: str) -> DirectoryChannel | None:
        """없거나 봇이 볼 수 없으면 None."""
        ...

    async def create_private_channel(self, name: str) -> DirectoryChannel:
        """비공개 채널을 만든다(봇은 들어가 있음). 실패는 `MessagingError`(`name_taken` 등)."""
        ...

    async def invite(self, channel_id: str, user_ids: list[str]) -> dict[str, str]:
        """초대하지 못한 사람 → Slack 오류 코드."""
        ...


class DiscordDirectory(Protocol):
    async def bot_name(self) -> str: ...
    async def guild_count(self) -> int: ...
    async def text_channels(self, guild_id: str) -> list[DirectoryChannel]: ...
    async def guild_name(self, guild_id: str) -> str | None:
        """봇이 들어간 서버 이름. 봇이 없거나 없는 서버면 None."""
        ...

    async def guild_members(self, guild_id: str) -> list[DirectoryMember]:
        """서버 멤버(봇 제외). `name`은 서버 별명 > 표시 이름 > 사용자 이름,
        `real_name`은 사용자 이름."""
        ...

    async def send_direct_message(self, user_id: str, content: str) -> None:
        """DM을 보낸다. 실패는 `MessagingError`(`dm_blocked`·`unknown_user`·`http_*`)."""
        ...


@dataclass(frozen=True, slots=True)
class PostedMessage:
    channel_id: str
    ts: str


class SlackPoster(Protocol):
    """과정 알림 채널 발송 (AT-13, T58). 실패는 `MessagingError`(Slack 오류 코드 또는 `http_5xx`·
    `network_error`·`invalid_response`)."""

    async def post(
        self, channel_id: str, text: str, blocks: list[dict[str, Any]], color: str | None = None
    ) -> PostedMessage:
        """`color`가 있으면 왼쪽 색 띠 안에 블록을 넣는다(T74)."""
        ...

    async def update(
        self,
        channel_id: str,
        ts: str,
        text: str,
        blocks: list[dict[str, Any]],
        color: str | None = None,
    ) -> None: ...


class SlackInteractor(Protocol):
    """Slack 버튼에 답하기 (R-3b, T88). 실패는 `MessagingError`."""

    async def open_view(self, trigger_id: str, view: dict[str, Any]) -> None: ...

    async def post_ephemeral(self, channel_id: str, user_id: str, text: str) -> None:
        """누른 사람에게만 보이는 안내."""
        ...
