"""Slack 서명 검증과 Web API 클라이언트 (decisions T5, 원본 verifySlackSignature)."""

import hashlib
import hmac
import json
from urllib.parse import parse_qs

import httpx
import pytest
import respx

from app.integrations.slack.client import BASE_URL, SlackApiError, SlackWebClient
from app.integrations.slack.signature import verify_slack_signature

pytestmark = pytest.mark.unit

SECRET = "shhh"
NOW = 1_764_637_200.0


def sign(body: bytes, ts: str, secret: str = SECRET) -> str:
    base = b"v0:" + ts.encode() + b":" + body
    return "v0=" + hmac.new(secret.encode(), base, hashlib.sha256).hexdigest()


@pytest.mark.parametrize(
    ("ts", "signature_secret", "expected"),
    [
        (str(int(NOW)), SECRET, True),
        (str(int(NOW) - 300), SECRET, True),  # 경계: 정확히 300초
        (str(int(NOW) - 301), SECRET, False),  # 오래된 요청
        (str(int(NOW) + 301), SECRET, False),
        (str(int(NOW)), "other", False),  # 위조
    ],
)
def test_signature(ts: str, signature_secret: str, expected: bool) -> None:
    body = b'{"type":"event_callback"}'
    signature = sign(body, ts, signature_secret)
    assert (
        verify_slack_signature(
            signing_secret=SECRET, timestamp=ts, body=body, signature=signature, now_epoch=NOW
        )
        is expected
    )


@pytest.mark.parametrize(
    ("secret", "ts", "signature"), [("", "1", "v0=x"), (SECRET, "abc", "v0=x"), (SECRET, "1", "")]
)
def test_signature_rejects_missing_values(secret: str, ts: str, signature: str) -> None:
    assert not verify_slack_signature(
        signing_secret=secret, timestamp=ts, body=b"", signature=signature, now_epoch=NOW
    )


async def _client(sleeps: list[float]) -> SlackWebClient:
    async def sleep(seconds: float) -> None:
        sleeps.append(seconds)

    return SlackWebClient("xoxb-test", httpx.AsyncClient(), sleep=sleep)


@respx.mock
async def test_auth_test_and_bearer_token() -> None:
    route = respx.post(BASE_URL + "auth.test").respond(
        json={"ok": True, "team_id": "T1", "team": "오즈", "user_id": "U9", "user": "zep-bot"}
    )
    auth = await (await _client([])).auth_test()
    assert (auth.team_id, auth.team_name, auth.bot_name) == ("T1", "오즈", "zep-bot")
    assert route.calls[0].request.headers["Authorization"] == "Bearer xoxb-test"


@respx.mock
async def test_ok_false_raises_slack_error() -> None:
    respx.post(BASE_URL + "auth.test").respond(json={"ok": False, "error": "invalid_auth"})
    with pytest.raises(SlackApiError) as exc:
        await (await _client([])).auth_test()
    assert exc.value.error == "invalid_auth"


@respx.mock
async def test_429_waits_retry_after_then_succeeds() -> None:
    sleeps: list[float] = []
    respx.post(BASE_URL + "auth.test").mock(
        side_effect=[
            httpx.Response(429, headers={"Retry-After": "2"}),
            httpx.Response(200, json={"ok": True, "team_id": "T1"}),
        ]
    )
    assert (await (await _client(sleeps)).auth_test()).team_id == "T1"
    assert sleeps == [2.0]


@respx.mock
async def test_429_gives_up_after_three_attempts() -> None:
    sleeps: list[float] = []
    respx.post(BASE_URL + "auth.test").respond(429, headers={"Retry-After": "99"})
    with pytest.raises(SlackApiError) as exc:
        await (await _client(sleeps)).auth_test()
    assert exc.value.error == "http_429"
    assert sleeps == [30.0, 30.0]  # 한 번에 30초까지


@respx.mock
async def test_network_error() -> None:
    respx.post(BASE_URL + "auth.test").mock(side_effect=httpx.ConnectError("down"))
    with pytest.raises(SlackApiError) as exc:
        await (await _client([])).auth_test()
    assert exc.value.error == "network_error"


@respx.mock
async def test_channels_paginate() -> None:
    route = respx.post(BASE_URL + "conversations.list").mock(
        side_effect=[
            httpx.Response(
                200,
                json={
                    "ok": True,
                    "channels": [{"id": "C1", "name": "zep-log", "is_member": True}],
                    "response_metadata": {"next_cursor": "next"},
                },
            ),
            httpx.Response(
                200,
                json={
                    "ok": True,
                    "channels": [{"id": "G2", "name": "notice", "is_private": True}],
                    "response_metadata": {"next_cursor": ""},
                },
            ),
        ]
    )
    channels = await (await _client([])).list_channels()
    assert [(c.id, c.is_private, c.is_member) for c in channels] == [
        ("C1", False, True),
        ("G2", True, False),
    ]
    assert b"cursor=next" in route.calls[1].request.content


@respx.mock
async def test_members_skip_bots_and_deleted() -> None:
    respx.post(BASE_URL + "users.list").respond(
        json={
            "ok": True,
            "members": [
                {"id": "U1", "name": "kim", "profile": {"real_name": "김조교", "display_name": ""}},
                {"id": "U2", "name": "bot", "is_bot": True},
                {"id": "U3", "name": "gone", "deleted": True},
                {"id": "USLACKBOT", "name": "slackbot"},
                {
                    "id": "U4",
                    "name": "lee",
                    "profile": {"real_name": "이매니저", "display_name": "매니저"},
                },
            ],
        }
    )
    members = await (await _client([])).list_members()
    assert [(m.id, m.name, m.real_name) for m in members] == [
        ("U1", "김조교", "김조교"),
        ("U4", "매니저", "이매니저"),
    ]


@respx.mock
async def test_channel_info_and_not_found() -> None:
    route = respx.post(BASE_URL + "conversations.info")
    route.side_effect = [
        httpx.Response(
            200,
            json={
                "ok": True,
                "channel": {"id": "C1", "name": "zep-log", "is_private": True, "is_member": False},
            },
        ),
        httpx.Response(200, json={"ok": False, "error": "channel_not_found"}),
        httpx.Response(200, json={"ok": False, "error": "missing_scope"}),
    ]
    client = await _client([])
    channel = await client.channel_info("C1")
    assert channel is not None
    assert (channel.name, channel.is_private, channel.is_member) == ("zep-log", True, False)
    assert b"channel=C1" in route.calls[0].request.content
    assert await client.channel_info("C2") is None
    with pytest.raises(SlackApiError) as e:
        await client.channel_info("C3")
    assert e.value.error == "missing_scope"


@respx.mock
async def test_create_private_channel_and_name_taken() -> None:
    route = respx.post(BASE_URL + "conversations.create")
    route.side_effect = [
        httpx.Response(200, json={"ok": True, "channel": {"id": "C9", "name": "al-출결알림"}}),
        httpx.Response(200, json={"ok": False, "error": "name_taken"}),
    ]
    client = await _client([])
    channel = await client.create_private_channel("al-출결알림")
    assert (channel.id, channel.name, channel.is_private, channel.is_member) == (
        "C9",
        "al-출결알림",
        True,
        True,
    )
    assert b"is_private=true" in route.calls[0].request.content
    with pytest.raises(SlackApiError) as e:
        await client.create_private_channel("al-출결알림")
    assert e.value.error == "name_taken"


@respx.mock
async def test_invite_reports_failed_users() -> None:
    route = respx.post(BASE_URL + "conversations.invite")
    route.side_effect = [
        httpx.Response(
            200,
            json={
                "ok": True,
                "errors": [
                    {"user": "U2", "ok": False, "error": "user_not_found"},
                    {"user": "U3", "ok": False, "error": "already_in_channel"},
                ],
            },
        ),
        httpx.Response(200, json={"ok": False, "error": "not_in_channel"}),
        httpx.Response(200, json={"ok": False, "error": "already_in_channel"}),
    ]
    client = await _client([])
    assert await client.invite("C9", ["U1", "U2", "U3"]) == {"U2": "user_not_found"}
    assert b"force=true" in route.calls[0].request.content
    assert await client.invite("C9", ["U1", "U2"]) == {
        "U1": "not_in_channel",
        "U2": "not_in_channel",
    }
    assert await client.invite("C9", ["U1"]) == {}
    assert await client.invite("C9", []) == {}
    assert len(route.calls) == 3


@respx.mock
async def test_post_and_update_message() -> None:
    post = respx.post(BASE_URL + "chat.postMessage").mock(
        return_value=httpx.Response(200, json={"ok": True, "channel": "C9", "ts": "1765.0001"})
    )
    update = respx.post(BASE_URL + "chat.update")
    update.side_effect = [
        httpx.Response(200, json={"ok": True}),
        httpx.Response(200, json={"ok": False, "error": "message_not_found"}),
    ]
    client = await _client([])
    blocks = [{"type": "section", "text": {"type": "mrkdwn", "text": "조기 퇴실"}}]
    posted = await client.post_message("C9", "조기 퇴실", blocks)
    assert (posted.channel_id, posted.ts) == ("C9", "1765.0001")
    sent = parse_qs(post.calls[0].request.content.decode())
    assert json.loads(sent["blocks"][0]) == blocks
    assert sent["unfurl_links"] == ["false"]
    await client.update_message("C9", "1765.0001", "조기 퇴실", [])
    assert parse_qs(update.calls[0].request.content.decode())["ts"] == ["1765.0001"]
    with pytest.raises(SlackApiError) as e:
        await client.update_message("C9", "1765.0001", "조기 퇴실", [])
    assert e.value.error == "message_not_found"


@respx.mock
async def test_color_puts_blocks_in_attachment_without_top_text() -> None:
    post = respx.post(BASE_URL + "chat.postMessage").mock(
        return_value=httpx.Response(200, json={"ok": True, "channel": "C9", "ts": "1765.0002"})
    )
    update = respx.post(BASE_URL + "chat.update").mock(
        return_value=httpx.Response(200, json={"ok": True})
    )
    client = await _client([])
    blocks = [{"type": "section", "text": {"type": "mrkdwn", "text": "조기 퇴실"}}]
    await client.post_message("C9", "조기 퇴실", blocks, "#E8912D")
    sent = parse_qs(post.calls[0].request.content.decode())
    assert "text" not in sent  # 위 글은 첨부 위에 보여서 보내지 않는다
    assert "blocks" not in sent
    assert json.loads(sent["attachments"][0]) == [
        {"color": "#E8912D", "fallback": "조기 퇴실", "blocks": blocks}
    ]
    await client.update_message("C9", "1765.0002", "조기 퇴실", blocks, "#2EB67D")
    edited = parse_qs(update.calls[0].request.content.decode())
    assert json.loads(edited["attachments"][0])[0]["color"] == "#2EB67D"
    assert "blocks" not in edited


@respx.mock
async def test_open_view_and_post_ephemeral() -> None:
    opened = respx.post(BASE_URL + "views.open").respond(json={"ok": True})
    ephemeral = respx.post(BASE_URL + "chat.postEphemeral").respond(json={"ok": True})
    client = await _client([])
    view = {"type": "modal", "callback_id": "cb"}
    await client.open_view("trigger-1", view)
    sent = parse_qs(opened.calls[0].request.content.decode())
    assert sent["trigger_id"] == ["trigger-1"]
    assert json.loads(sent["view"][0]) == view
    await client.post_ephemeral("C9", "U1", "권한 없음")
    note = parse_qs(ephemeral.calls[0].request.content.decode())
    assert (note["channel"], note["user"], note["text"]) == (["C9"], ["U1"], ["권한 없음"])
