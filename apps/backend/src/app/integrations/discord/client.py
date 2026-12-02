"""Discord REST v10 클라이언트 (출결 안내, decisions T5·T10).

- 봇 토큰은 `Authorization: Bot <token>`. 토큰·응답 본문은 로그에 남기지 않는다.
- 429는 본문 `retry_after`(초, 없으면 `Retry-After`)만큼 기다렸다가 다시 부른다(최대 3번, 30초까지).
- 서버 멤버 목록은 봇에 SERVER MEMBERS INTENT가 켜져 있어야 한다(아니면 403).
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

import httpx

logger = logging.getLogger(__name__)

BASE_URL = "https://discord.com/api/v10"
MAX_ATTEMPTS = 3
MAX_RETRY_AFTER_SECONDS = 30
MEMBER_PAGE_LIMIT = 1000
TEXT_CHANNEL_TYPES = (0, 5)  # 텍스트, 공지

Sleep = Callable[[float], Awaitable[None]]


class DiscordApiError(Exception):
    """Discord 호출 실패. `status`는 HTTP 상태(네트워크 오류면 0), `code`는 Discord 오류 코드."""

    def __init__(self, path: str, status: int, code: int | None = None) -> None:
        super().__init__(f"{path}: {status} {code}")
        self.path = path
        self.status = status
        self.code = code


@dataclass(frozen=True, slots=True)
class DiscordBot:
    id: str
    name: str


@dataclass(frozen=True, slots=True)
class DiscordGuild:
    id: str
    name: str


@dataclass(frozen=True, slots=True)
class DiscordChannel:
    id: str
    name: str


@dataclass(frozen=True, slots=True)
class DiscordMember:
    id: str
    name: str  # 서버 별명 > 전역 표시 이름 > 사용자 이름
    username: str


class DiscordClient:
    def __init__(
        self, token: str, http: httpx.AsyncClient, *, sleep: Sleep = asyncio.sleep
    ) -> None:
        self._token = token
        self._http = http
        self._sleep = sleep

    async def request(self, method: str, path: str, **kwargs: Any) -> Any:
        headers = {"Authorization": f"Bot {self._token}"}
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                response = await self._http.request(
                    method, BASE_URL + path, headers=headers, timeout=10, **kwargs
                )
            except httpx.HTTPError as e:
                logger.warning("Discord %s 호출 실패: %s", path, type(e).__name__)
                raise DiscordApiError(path, 0) from e
            if response.status_code == 429 and attempt < MAX_ATTEMPTS:
                wait = _retry_after(response)
                logger.info("Discord %s 429, %s초 뒤 다시 시도", path, wait)
                await self._sleep(wait)
                continue
            if response.status_code >= 400:
                raise DiscordApiError(path, response.status_code, _error_code(response))
            if response.status_code == 204:
                return None
            try:
                return response.json()
            except ValueError as e:
                raise DiscordApiError(path, response.status_code) from e
        raise DiscordApiError(path, 429)

    async def get_me(self) -> DiscordBot:
        data = await self.request("GET", "/users/@me")
        name = data.get("global_name") or data.get("username") or ""
        return DiscordBot(id=str(data["id"]), name=str(name))

    async def list_guilds(self) -> list[DiscordGuild]:
        data = await self.request("GET", "/users/@me/guilds")
        return [DiscordGuild(id=str(g["id"]), name=str(g.get("name", ""))) for g in data or []]

    async def list_text_channels(self, guild_id: str) -> list[DiscordChannel]:
        data = await self.request("GET", f"/guilds/{guild_id}/channels")
        rows = sorted(
            (c for c in data or [] if c.get("type") in TEXT_CHANNEL_TYPES),
            key=lambda c: (c.get("position") or 0, str(c.get("name", ""))),
        )
        return [DiscordChannel(id=str(c["id"]), name=str(c.get("name", ""))) for c in rows]

    async def list_members(self, guild_id: str) -> list[DiscordMember]:
        """서버 멤버 (봇 제외). 1000명씩 `after`로 넘긴다."""
        members: list[DiscordMember] = []
        after = "0"
        while True:
            page = await self.request(
                "GET",
                f"/guilds/{guild_id}/members",
                params={"limit": MEMBER_PAGE_LIMIT, "after": after},
            )
            for row in page or []:
                user = row.get("user") or {}
                if user.get("bot"):
                    continue
                username = str(user.get("username", ""))
                name = row.get("nick") or user.get("global_name") or username
                members.append(DiscordMember(id=str(user["id"]), name=str(name), username=username))
            if not page or len(page) < MEMBER_PAGE_LIMIT:
                return members
            after = str(page[-1]["user"]["id"])


def _retry_after(response: httpx.Response) -> float:
    seconds: float
    try:
        seconds = float(response.json().get("retry_after"))
    except (ValueError, TypeError, AttributeError):
        try:
            seconds = float(response.headers.get("Retry-After", "1"))
        except ValueError:
            seconds = 1.0
    return min(max(seconds, 0.0), MAX_RETRY_AFTER_SECONDS)


def _error_code(response: httpx.Response) -> int | None:
    try:
        code = response.json().get("code")
    except (ValueError, AttributeError):
        return None
    return code if isinstance(code, int) else None
