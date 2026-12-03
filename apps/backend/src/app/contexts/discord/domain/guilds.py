"""디스코드 서버 연결과 Discord 조회 포트 (decisions G4·G9, 계획 DB-3).

서버 이름·아이콘·인원은 DB에 두지 않고 Discord에서 읽어 캐시한다(원본 규칙).
연결은 기수 서버면 `cohorts.discord_guild_id`, 수료생·취업지원 서버면 `discord_guilds`에 둔다.
"""

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol

from app.contexts.discord.domain.enums import DiscordGuildType
from app.shared.ids import new_id

# 봇은 관리자 권한으로 서버에 추가한다 (원본 사용자 결정 2026-10-30).
# 초대 링크와 봇 점검이 같이 쓴다
ADMINISTRATOR = "ADMINISTRATOR"
ADMINISTRATOR_BIT = 1 << 3
BOT_REQUIRED_PERMISSIONS: dict[str, int] = {ADMINISTRATOR: ADMINISTRATOR_BIT}

# 봇이 부여·관리하는 역할 (원본 봇 상수 BASECAMP_ROLE·NICKNAME_CHANGE_REQUIRED_ROLE)
BASECAMP_ROLE = "캠프원"
NICKNAME_CHANGE_REQUIRED_ROLE = "별명을수정해주세요!"


def cohort_role_name(bootcamp_code: str, cohort_number: int) -> str:
    """과정-기수 역할 이름 규칙: `<과정 코드> <기수>기`."""
    return f"{bootcamp_code} {cohort_number}기"


class DiscordCallError(Exception):
    """Discord 호출 실패. status는 HTTP 상태(네트워크 오류면 0)."""

    def __init__(self, status: int, message: str | None = None, code: int | None = None) -> None:
        super().__init__(f"discord status {status}")
        self.status = status
        self.message = message
        self.code = code  # Discord 오류 코드 (예: 10007 Unknown Member)


@dataclass(frozen=True, slots=True)
class GuildInfo:
    id: str
    name: str
    icon_url: str | None
    approximate_member_count: int | None
    approximate_presence_count: int | None
    owner_id: str | None = None  # 서버 상세에서만 채운다


@dataclass(frozen=True, slots=True)
class GuildMember:
    """서버 멤버 (봇 제외). name은 서버 별명 > 전역 표시 이름 > 사용자 이름."""

    id: str
    name: str
    role_ids: tuple[str, ...] = ()  # @everyone 제외


@dataclass(frozen=True, slots=True)
class GuildRole:
    id: str
    name: str
    position: int
    permissions: int
    managed: bool
    color: int = 0
    hoist: bool = False
    mentionable: bool = False


@dataclass(frozen=True, slots=True)
class Overwrite:
    """채널 권한 덮어쓰기. type 0 = 역할(@everyone은 서버 ID), 1 = 멤버."""

    id: str
    type: int
    allow: int
    deny: int


@dataclass(frozen=True, slots=True)
class GuildChannel:
    id: str
    name: str
    type: int
    position: int
    parent_id: str | None
    guild_id: str | None = None
    topic: str | None = None
    overwrites: tuple[Overwrite, ...] = ()


class DiscordGuildGateway(Protocol):
    """봇 토큰으로 Discord를 조회한다. 실패하면 DiscordCallError."""

    async def application_id(self) -> str: ...
    async def bot_guilds(self) -> list[GuildInfo]: ...
    async def guild(self, guild_id: str) -> GuildInfo | None: ...
    async def roles(self, guild_id: str) -> list[GuildRole]: ...
    async def bot_role_ids(self, guild_id: str) -> list[str]: ...
    async def channels(self, guild_id: str) -> list[GuildChannel]: ...
    async def channel(self, channel_id: str) -> GuildChannel | None: ...
    async def create_channel(
        self, guild_id: str, payload: dict[str, Any], *, reason: str
    ) -> GuildChannel: ...
    async def modify_channel(
        self, channel_id: str, payload: dict[str, Any], *, reason: str
    ) -> GuildChannel: ...
    async def delete_channel(self, channel_id: str, *, reason: str) -> None: ...
    async def bot_user_id(self) -> str: ...
    async def send_message(
        self, channel_id: str, content: str, *, role_ids: list[str], user_ids: list[str]
    ) -> str: ...
    async def recent_messages(
        self, channel_id: str, *, after: datetime, limit: int
    ) -> list[tuple[str, str, str]]:
        """(메시지 ID, 보낸 사람 ID, 본문), after 이후."""
        ...

    async def create_role(
        self, guild_id: str, payload: dict[str, Any], *, reason: str
    ) -> GuildRole: ...
    async def modify_role(
        self, guild_id: str, role_id: str, payload: dict[str, Any], *, reason: str
    ) -> GuildRole: ...
    async def delete_role(self, guild_id: str, role_id: str, *, reason: str) -> None: ...
    async def modify_role_positions(
        self, guild_id: str, positions: list[tuple[str, int]], *, reason: str
    ) -> list[GuildRole]: ...


class GuildCache(Protocol):
    """서버 목록·상세 캐시 (Redis, TTL 5분). 연결이 바뀌면 지운다."""

    async def get_guilds(self) -> list[GuildInfo] | None: ...
    async def set_guilds(self, guilds: list[GuildInfo]) -> None: ...
    async def get_guild(self, guild_id: str) -> GuildInfo | None: ...
    async def set_guild(self, guild: GuildInfo) -> None: ...
    async def invalidate(self, *guild_ids: str) -> None: ...


class ResourceCache(Protocol):
    """서버 채널·역할 캐시 (Redis, TTL 60초). 변경에 성공하면 지운다."""

    async def get_channels(self, guild_id: str) -> list[GuildChannel] | None: ...
    async def set_channels(self, guild_id: str, channels: list[GuildChannel]) -> None: ...
    async def get_roles(self, guild_id: str) -> list[GuildRole] | None: ...
    async def set_roles(self, guild_id: str, roles: list[GuildRole]) -> None: ...
    async def invalidate_channels(self, guild_id: str) -> None: ...
    async def invalidate_roles(self, guild_id: str) -> None: ...


@dataclass(kw_only=True, eq=False)
class ConnectedGuild:
    """수료생·취업지원 서버 연결 (`discord_guilds`)."""

    id: uuid.UUID = field(default_factory=new_id)
    discord_guild_id: str
    guild_type: DiscordGuildType  # ALUMNI·INTERNSHIP (기수 서버는 cohorts, DB CHECK)
    created_at: datetime | None = None


class ConnectedGuildRepository(Protocol):
    async def get(self, discord_guild_id: str) -> ConnectedGuild | None: ...
    async def list_by_ids(self, ids: list[uuid.UUID]) -> list[ConnectedGuild]: ...
    async def list_by_discord_ids(self, discord_guild_ids: list[str]) -> list[ConnectedGuild]: ...
    async def list_by_type(self, guild_type: DiscordGuildType) -> list[ConnectedGuild]:
        """연결한 순."""
        ...

    async def add(self, guild: ConnectedGuild) -> None: ...
    async def delete(self, guild: ConnectedGuild) -> None: ...
    async def has_tasks(self, guild: ConnectedGuild) -> bool:
        """이 서버를 대상으로 하는 봇 작업이 있는지 (있으면 해제 409)."""
        ...

    async def result_channel_names(self, cohort_id: uuid.UUID) -> list[str]:
        """기수의 켜진 대상·켜진 작업이 결과를 남기는 채널 이름 (봇 점검)."""
        ...
