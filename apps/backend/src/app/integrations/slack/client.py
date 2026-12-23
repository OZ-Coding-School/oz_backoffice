"""Slack Web API 클라이언트 (출결 감시, decisions T5).

- Slack은 오류도 200 + `{"ok": false, "error": ...}`로 준다. ok가 아니면 `SlackApiError`.
- 429는 `Retry-After`(초)만큼 기다렸다가 다시 부른다(최대 3번, 한 번에 30초까지).
- 토큰·응답 본문은 로그에 남기지 않는다.
"""

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

import httpx

from app.core.integration_status import report_failure, report_success

logger = logging.getLogger(__name__)

BASE_URL = "https://slack.com/api/"
MAX_ATTEMPTS = 3
MAX_RETRY_AFTER_SECONDS = 30
PAGE_LIMIT = 200

# 연결 문제로 보는 Slack 오류 (그 밖의 오류는 채널·대상 하나의 문제, decisions T66)
CONNECTION_ERRORS = frozenset(
    {
        "network_error",
        "timeout",
        "ratelimited",
        "invalid_auth",
        "not_authed",
        "account_inactive",
        "token_revoked",
        "token_expired",
        "missing_scope",
        "http_401",
        "http_403",
        "http_429",
        "invalid_response",
        "internal_error",
        "fatal_error",
        "service_unavailable",
        "request_timeout",
    }
)

Sleep = Callable[[float], Awaitable[None]]


class SlackApiError(Exception):
    """Slack 호출 실패.

    `error`는 Slack 오류 코드(`invalid_auth`, `ratelimited` 등) 또는 HTTP 사유.
    """

    def __init__(self, method: str, error: str) -> None:
        super().__init__(f"{method}: {error}")
        self.method = method
        self.error = error


@dataclass(frozen=True, slots=True)
class SlackAuth:
    team_id: str
    team_name: str
    bot_user_id: str
    bot_name: str


@dataclass(frozen=True, slots=True)
class SlackChannel:
    id: str
    name: str
    is_private: bool
    is_member: bool  # 봇이 채널에 들어가 있는지


@dataclass(frozen=True, slots=True)
class SlackPosted:
    channel_id: str
    ts: str  # 메시지 id (chat.update에 쓴다)


@dataclass(frozen=True, slots=True)
class SlackMember:
    id: str
    name: str  # 표시 이름 (없으면 실명, 없으면 사용자 이름)
    real_name: str


class SlackWebClient:
    def __init__(
        self, token: str, http: httpx.AsyncClient, *, sleep: Sleep = asyncio.sleep
    ) -> None:
        self._token = token
        self._http = http
        self._sleep = sleep

    async def call(self, method: str, **params: Any) -> dict[str, Any]:
        try:
            payload = await self._call(method, **params)
        except SlackApiError as e:
            if e.error in CONNECTION_ERRORS or e.error.startswith("http_5"):
                report_failure("slack", f"Slack {method}", e.error)
            raise
        report_success("slack", f"Slack {method}")
        return payload

    async def _call(self, method: str, **params: Any) -> dict[str, Any]:
        headers = {"Authorization": f"Bearer {self._token}"}
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                response = await self._http.post(
                    BASE_URL + method, data=params, headers=headers, timeout=10
                )
            except httpx.TimeoutException as e:
                logger.warning("Slack %s 호출 실패: %s", method, type(e).__name__)
                raise SlackApiError(method, "timeout") from e
            except httpx.HTTPError as e:
                logger.warning("Slack %s 호출 실패: %s", method, type(e).__name__)
                raise SlackApiError(method, "network_error") from e
            if response.status_code == 429 and attempt < MAX_ATTEMPTS:
                wait = _retry_after(response)
                logger.info("Slack %s 429, %s초 뒤 다시 시도", method, wait)
                await self._sleep(wait)
                continue
            if response.status_code >= 400:
                raise SlackApiError(method, f"http_{response.status_code}")
            try:
                payload = response.json()
            except ValueError as e:
                raise SlackApiError(method, "invalid_response") from e
            if not isinstance(payload, dict) or not payload.get("ok"):
                error = payload.get("error") if isinstance(payload, dict) else None
                raise SlackApiError(method, str(error or "unknown_error"))
            return payload
        raise SlackApiError(method, "ratelimited")

    async def auth_test(self) -> SlackAuth:
        data = await self.call("auth.test")
        return SlackAuth(
            team_id=str(data.get("team_id", "")),
            team_name=str(data.get("team", "")),
            bot_user_id=str(data.get("user_id", "")),
            bot_name=str(data.get("user", "")),
        )

    async def list_channels(self) -> list[SlackChannel]:
        """봇이 볼 수 있는 공개·비공개 채널 (보관된 채널 제외)."""
        rows = await self._paginate(
            "conversations.list",
            "channels",
            types="public_channel,private_channel",
            exclude_archived="true",
        )
        return [
            SlackChannel(
                id=str(row["id"]),
                name=str(row.get("name", "")),
                is_private=bool(row.get("is_private")),
                is_member=bool(row.get("is_member")),
            )
            for row in rows
        ]

    async def channel_info(self, channel_id: str) -> SlackChannel | None:
        """채널 하나. 없거나 봇이 볼 수 없는 비공개 채널이면 None (`channel_not_found`)."""
        try:
            data = await self.call("conversations.info", channel=channel_id)
        except SlackApiError as e:
            if e.error == "channel_not_found":
                return None
            raise
        row = data.get("channel") or {}
        return SlackChannel(
            id=str(row.get("id", channel_id)),
            name=str(row.get("name", "")),
            is_private=bool(row.get("is_private")),
            is_member=bool(row.get("is_member")),
        )

    async def create_private_channel(self, name: str) -> SlackChannel:
        """비공개 채널을 만든다. 봇은 만든 채널에 들어가 있다 (`groups:write`, T27).

        같은 이름이 있으면 `name_taken`, 막힌 워크스페이스면 `restricted_action`.
        """
        data = await self.call("conversations.create", name=name, is_private="true")
        row = data.get("channel") or {}
        return SlackChannel(
            id=str(row.get("id", "")),
            name=str(row.get("name", name)),
            is_private=True,
            is_member=True,
        )

    async def invite(self, channel_id: str, user_ids: list[str]) -> dict[str, str]:
        """여러 명을 한 번에 초대하고 초대하지 못한 사람 → 오류 코드를 돌려준다.

        `force`로 잘못된 사람을 건너뛰고 나머지를 초대한다. 이미 들어가 있으면 성공으로 본다.
        호출 자체가 실패하면 모두 그 오류다.
        """
        if not user_ids:
            return {}
        try:
            data = await self.call(
                "conversations.invite", channel=channel_id, users=",".join(user_ids), force="true"
            )
        except SlackApiError as e:
            if e.error == "already_in_channel":
                return {}
            return dict.fromkeys(user_ids, e.error)
        failed: dict[str, str] = {}
        for row in data.get("errors") or []:
            if not isinstance(row, dict):
                continue
            error = str(row.get("error") or "unknown_error")
            if error != "already_in_channel" and row.get("user"):
                failed[str(row["user"])] = error
        return failed

    async def list_members(self) -> list[SlackMember]:
        """사람 멤버만 (봇·삭제된 계정·Slackbot 제외)."""
        rows = await self._paginate("users.list", "members")
        members = []
        for row in rows:
            if row.get("deleted") or row.get("is_bot") or row.get("id") == "USLACKBOT":
                continue
            profile = row.get("profile") or {}
            real_name = str(profile.get("real_name") or row.get("real_name") or "")
            display = str(profile.get("display_name") or real_name or row.get("name") or "")
            members.append(SlackMember(id=str(row["id"]), name=display, real_name=real_name))
        return members

    async def post_message(
        self, channel_id: str, text: str, blocks: list[dict[str, Any]], color: str | None = None
    ) -> SlackPosted:
        """채널에 메시지를 보낸다 (`chat:write`). `text`는 알림·검색용 대체 글.

        `color`가 있으면 블록을 왼쪽 색 띠가 있는 첨부 안에 넣는다(`_body`).
        """
        data = await self.call(
            "chat.postMessage",
            channel=channel_id,
            unfurl_links="false",
            **_body(text, blocks, color),
        )
        return SlackPosted(channel_id=str(data.get("channel") or channel_id), ts=str(data["ts"]))

    async def update_message(
        self,
        channel_id: str,
        ts: str,
        text: str,
        blocks: list[dict[str, Any]],
        color: str | None = None,
    ) -> None:
        """보낸 메시지를 고친다 (`chat.update`, 봇이 보낸 메시지만)."""
        await self.call("chat.update", channel=channel_id, ts=ts, **_body(text, blocks, color))

    async def open_view(self, trigger_id: str, view: dict[str, Any]) -> None:
        """버튼을 누른 사람에게 창을 연다 (`views.open`, trigger_id는 3초 안에만 쓸 수 있다)."""
        await self.call(
            "views.open", trigger_id=trigger_id, view=json.dumps(view, ensure_ascii=False)
        )

    async def post_ephemeral(self, channel_id: str, user_id: str, text: str) -> None:
        """채널에서 그 사람에게만 보이는 글 (`chat.postEphemeral`, `chat:write`)."""
        await self.call("chat.postEphemeral", channel=channel_id, user=user_id, text=text)

    async def _paginate(self, method: str, key: str, **params: Any) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        cursor = ""
        while True:
            data = await self.call(method, limit=PAGE_LIMIT, cursor=cursor, **params)
            rows.extend(row for row in data.get(key) or [] if isinstance(row, dict))
            cursor = str((data.get("response_metadata") or {}).get("next_cursor") or "")
            if not cursor:
                return rows


def _retry_after(response: httpx.Response) -> float:
    try:
        seconds = float(response.headers.get("Retry-After", "1"))
    except ValueError:
        seconds = 1.0
    return min(max(seconds, 0.0), MAX_RETRY_AFTER_SECONDS)


def _body(text: str, blocks: list[dict[str, Any]], color: str | None) -> dict[str, str]:
    """메시지 본문 인자. 색이 있으면 블록을 첨부(`attachments`) 안에 넣고 위 `text`는 보내지 않는다.

    위 `text`가 있으면 첨부 위에 그대로 보여서, 알림·검색용 글은 첨부의 `fallback`으로 넘긴다.
    """
    if color is None:
        return {"text": text, "blocks": json.dumps(blocks, ensure_ascii=False)}
    attachment = {"color": color, "fallback": text, "blocks": blocks}
    return {"attachments": json.dumps([attachment], ensure_ascii=False)}
