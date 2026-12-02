"""Slack·Discord 디렉터리 포트와 값 (decisions T5·T10).

응용 계층이 쓰고, infrastructure의 게이트웨이가 구현한다(외부 오류는 `MessagingError`로 바꾼다).
"""

from dataclasses import dataclass
from typing import Protocol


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


class DiscordDirectory(Protocol):
    async def bot_name(self) -> str: ...
    async def guild_count(self) -> int: ...
    async def text_channels(self, guild_id: str) -> list[DirectoryChannel]: ...
