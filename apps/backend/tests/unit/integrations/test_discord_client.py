"""Discord REST v10 클라이언트 (decisions T5·T10)."""

import json
from typing import Any
from urllib.parse import quote

import httpx
import pytest
import respx

from app.integrations.discord.client import BASE_URL, DiscordApiError, DiscordClient

pytestmark = pytest.mark.unit


def _client(sleeps: list[float] | None = None) -> DiscordClient:
    async def sleep(seconds: float) -> None:
        (sleeps if sleeps is not None else []).append(seconds)

    return DiscordClient("bot-token", httpx.AsyncClient(), sleep=sleep)


@respx.mock
async def test_me_guilds_and_bot_token() -> None:
    me = respx.get(BASE_URL + "/users/@me").respond(
        json={"id": "1", "username": "zep", "global_name": "출결 봇"}
    )
    respx.get(BASE_URL + "/users/@me/guilds").respond(json=[{"id": "10", "name": "헬스케어 8기"}])
    client = _client()
    assert (await client.get_me()).name == "출결 봇"
    assert [g.name for g in await client.list_guilds()] == ["헬스케어 8기"]
    assert me.calls[0].request.headers["Authorization"] == "Bot bot-token"


@respx.mock
async def test_text_channels_only_sorted() -> None:
    respx.get(BASE_URL + "/guilds/10/channels").respond(
        json=[
            {"id": "3", "name": "공지", "type": 5, "position": 2},
            {"id": "4", "name": "음성", "type": 2, "position": 0},
            {"id": "5", "name": "출결-안내", "type": 0, "position": 1},
            {"id": "6", "name": "카테고리", "type": 4, "position": 0},
        ]
    )
    channels = await _client().list_text_channels("10")
    assert [c.id for c in channels] == ["5", "3"]


@respx.mock
async def test_members_paginate_and_skip_bots() -> None:
    first: list[dict[str, Any]] = [
        {"user": {"id": str(i), "username": f"u{i}"}, "nick": None} for i in range(1, 1001)
    ]
    first[0] = {
        "user": {"id": "1", "username": "kim", "global_name": "김오즈"},
        "nick": "김오즈/1조",
        "roles": ["7", 8],
    }
    first[1] = {"user": {"id": "2", "username": "bot", "bot": True}}
    route = respx.get(BASE_URL + "/guilds/10/members").mock(
        side_effect=[
            httpx.Response(200, json=first),
            httpx.Response(200, json=[{"user": {"id": "1001", "username": "last"}}]),
        ]
    )
    members = await _client().list_members("10")
    assert len(members) == 1000  # 1000 + 1 - 봇 1
    assert (members[0].name, members[0].username) == ("김오즈/1조", "kim")
    assert (members[0].role_ids, members[2].role_ids) == (("7", "8"), ())
    assert route.calls[1].request.url.params["after"] == "1000"


@respx.mock
async def test_429_retry_after_body_then_error_status() -> None:
    sleeps: list[float] = []
    respx.get(BASE_URL + "/users/@me").mock(
        side_effect=[
            httpx.Response(429, json={"retry_after": 1.5}),
            httpx.Response(401, json={"code": 0, "message": "401: Unauthorized"}),
        ]
    )
    with pytest.raises(DiscordApiError) as exc:
        await _client(sleeps).get_me()
    assert (exc.value.status, exc.value.code) == (401, 0)
    assert sleeps == [1.5]


@respx.mock
async def test_network_error() -> None:
    respx.get(BASE_URL + "/users/@me").mock(side_effect=httpx.ConnectError("down"))
    with pytest.raises(DiscordApiError) as exc:
        await _client().get_me()
    assert exc.value.status == 0


@respx.mock
async def test_bot_guild_pages_with_counts() -> None:
    first = [{"id": str(i), "name": f"서버 {i}"} for i in range(1, 201)]
    pages = respx.get(BASE_URL + "/users/@me/guilds").mock(
        side_effect=[
            httpx.Response(200, json=first),
            httpx.Response(200, json=[{"id": "201", "name": "마지막", "icon": "x"}]),
        ]
    )
    guilds = await _client().list_bot_guilds()
    assert len(guilds) == 201
    assert guilds[-1].icon_url == "https://cdn.discordapp.com/icons/201/x.png"
    assert pages.calls[0].request.url.params["with_counts"] == "true"
    assert pages.calls[1].request.url.params["after"] == "200"


@respx.mock
async def test_guild_missing_is_none_and_other_errors_raise() -> None:
    respx.get(BASE_URL + "/guilds/1").respond(404, json={"code": 10004})
    respx.get(BASE_URL + "/guilds/2").respond(500)
    client = _client()
    assert await client.get_guild("1") is None
    with pytest.raises(DiscordApiError) as caught:
        await client.get_guild("2")
    assert caught.value.status == 500


@respx.mock
async def test_application_and_bot_ids_are_cached_and_roles() -> None:
    app_route = respx.get(BASE_URL + "/oauth2/applications/@me").respond(json={"id": "77"})
    me = respx.get(BASE_URL + "/users/@me").respond(json={"id": "9", "username": "bot"})
    respx.get(BASE_URL + "/guilds/1/members/9").respond(json={"roles": ["5", "6"]})
    respx.get(BASE_URL + "/guilds/1/roles").respond(
        json=[{"id": "5", "name": "봇", "position": 3, "permissions": "8", "managed": True}]
    )
    client = _client()
    assert [await client.application_id(), await client.application_id()] == ["77", "77"]
    assert await client.bot_role_ids("1") == ["5", "6"]
    assert await client.bot_role_ids("1") == ["5", "6"]
    assert (app_route.call_count, me.call_count) == (1, 1)
    role = (await client.list_roles("1"))[0]
    assert (role.position, role.permissions, role.managed) == (3, 8, True)


@respx.mock
async def test_audit_log_reason_header() -> None:
    route = respx.delete(BASE_URL + "/channels/3").respond(204)
    await _client().request("DELETE", "/channels/3", reason="[admin] 홍길동: 채널 삭제")
    assert route.calls[0].request.headers["X-Audit-Log-Reason"].startswith("%5Badmin%5D")


@respx.mock
async def test_member_roles_and_direct_message() -> None:
    put = respx.put(BASE_URL + "/guilds/10/members/1/roles/7").mock(
        return_value=httpx.Response(204)
    )
    delete = respx.delete(BASE_URL + "/guilds/10/members/1/roles/8").mock(
        return_value=httpx.Response(204)
    )
    dm = respx.post(BASE_URL + "/users/@me/channels").mock(
        return_value=httpx.Response(200, json={"id": "55"})
    )
    sent = respx.post(BASE_URL + "/channels/55/messages").mock(
        return_value=httpx.Response(200, json={"id": "99"})
    )
    client = _client()
    await client.add_member_role("10", "1", "7", reason="역할부여")
    await client.remove_member_role("10", "1", "8", reason="역할부여")
    assert await client.send_direct_message("1", "안내") == "99"
    assert put.calls[0].request.headers["X-Audit-Log-Reason"] == quote("역할부여")
    assert delete.called
    assert json.loads(dm.calls[0].request.content) == {"recipient_id": "1"}
    assert json.loads(sent.calls[0].request.content)["allowed_mentions"]["parse"] == []


@respx.mock
async def test_guild_detail_owner() -> None:
    respx.get(BASE_URL + "/guilds/10").mock(
        return_value=httpx.Response(200, json={"id": "10", "name": "서버", "owner_id": "3"})
    )
    guild = await _client().get_guild("10")
    assert guild is not None
    assert guild.owner_id == "3"
