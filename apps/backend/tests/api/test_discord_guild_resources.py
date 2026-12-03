"""디스코드 채널·카테고리·역할 API (DB-4): 트리·만들기·수정(비트 보존)·삭제 확인·위험 권한·범위."""

import json
from typing import Any

import pytest
import respx
from httpx import AsyncClient

from app.contexts.audit.infrastructure.models import AuditLogModel
from app.contexts.discord.domain.enums import DiscordGuildType
from app.contexts.discord.infrastructure.models import DiscordGuildModel
from app.core.config import Settings
from tests.api.test_discord_guilds import _link, _staff, admin, discord
from tests.factories.academy import create_cohort

pytestmark = pytest.mark.api

__all__ = ["admin", "discord"]  # 다른 모듈의 픽스처를 쓴다

API = "/api/v1/admin/discord/guilds/1"
READ, MANAGE = "discord.guild.read", "discord.guild.manage"
VIEW, SEND, ATTACH = 1 << 10, 1 << 11, 1 << 15
UNKNOWN = 1 << 45


def _channel(cid: str, name: str, type_: int = 0, **extra: Any) -> dict[str, Any]:
    return {"id": cid, "name": name, "type": type_, "position": 0, "guild_id": "1", **extra}


ROLES = [
    {"id": "1", "name": "@everyone", "position": 0, "permissions": "0"},
    {"id": "50", "name": "봇", "position": 5, "permissions": "8", "managed": True},
    {"id": "60", "name": "HC 8기", "position": 3, "permissions": str(UNKNOWN | 8), "color": 255},
    {"id": "61", "name": "운영진", "position": 7, "permissions": "0"},
]


def _roles(mock: respx.MockRouter) -> respx.Route:
    mock.get("/users/@me").respond(json={"id": "900", "username": "oz-bot"})
    mock.get("/guilds/1/members/900").respond(json={"roles": ["50"]})
    return mock.get("/guilds/1/roles").respond(json=ROLES)


def _body(route: respx.Route, index: int = -1) -> Any:
    return json.loads(route.calls[index].request.content)


async def test_channel_tree_and_cache(
    client: AsyncClient, admin: dict[str, str], discord: respx.MockRouter
) -> None:
    route = discord.get("/guilds/1/channels").respond(
        json=[
            _channel("10", "공지", position=1, parent_id="30"),
            _channel("11", "음성", 2, position=0, parent_id="30"),
            _channel("12", "자유", position=0, parent_id="30"),
            _channel("30", "운영", 4, position=0),
            _channel("40", "밖", position=3),
        ]
    )
    response = await client.get(f"{API}/channels", headers=admin)
    assert response.status_code == 200, response.text
    tree = response.json()
    assert tree["categories"][0]["name"] == "운영"
    # 텍스트 계열이 음성보다 먼저, 같은 종류는 위치순
    assert [c["name"] for c in tree["categories"][0]["channels"]] == ["자유", "공지", "음성"]
    assert [c["type"] for c in tree["categories"][0]["channels"]] == ["TEXT", "TEXT", "VOICE"]
    assert [c["id"] for c in tree["uncategorized"]] == ["40"]
    await client.get(f"{API}/channels", headers=admin)
    assert route.call_count == 1  # 60초 캐시
    await client.get(f"{API}/channels", params={"refresh": "true"}, headers=admin)
    assert route.call_count == 2


async def test_create_update_delete_channel(
    client: AsyncClient, admin: dict[str, str], discord: respx.MockRouter
) -> None:
    created = discord.post("/guilds/1/channels").respond(json=_channel("20", "새-채널"))
    response = await client.post(
        f"{API}/channels",
        json={
            "name": "새-채널",
            "parent_id": "30",
            "role_overwrites": [{"role_id": "1", "view_channel": "deny"}],
        },
        headers=admin,
    )
    assert response.status_code == 201, response.text
    assert _body(created) == {
        "name": "새-채널",
        "type": 0,
        "parent_id": "30",
        "permission_overwrites": [{"id": "1", "type": 0, "allow": "0", "deny": str(VIEW)}],
    }
    assert created.calls[0].request.headers["X-Audit-Log-Reason"].startswith("%5Badmin%5D")

    # 수정: 멤버별 설정·다른 비트는 그대로, 역할 보기·보내기만 요청대로
    discord.get("/channels/20").respond(
        json=_channel(
            "20",
            "새-채널",
            permission_overwrites=[
                {"id": "60", "type": 0, "allow": str(VIEW | ATTACH), "deny": "0"},
                {"id": "77", "type": 1, "allow": str(VIEW), "deny": "0"},
            ],
        )
    )
    modified = discord.patch("/channels/20").respond(json=_channel("20", "이름-변경"))
    updated = await client.patch(
        f"{API}/channels/20",
        json={
            "name": "이름-변경",
            "topic": None,
            "role_overwrites": [{"role_id": "60", "send_messages": "allow"}],
        },
        headers=admin,
    )
    assert updated.status_code == 200, updated.text
    assert _body(modified) == {
        "name": "이름-변경",
        "topic": None,
        "permission_overwrites": [
            {"id": "60", "type": 0, "allow": str(ATTACH | SEND), "deny": "0"},
            {"id": "77", "type": 1, "allow": str(VIEW), "deny": "0"},
        ],
    }
    bad = await client.patch(f"{API}/channels/20", json={"name": None}, headers=admin)
    assert bad.status_code == 422

    # 삭제: 이름이 같아야 한다
    deleted = discord.delete("/channels/20").respond(204)
    mismatch = await client.request(
        "DELETE", f"{API}/channels/20", json={"confirm": "다른 이름"}, headers=admin
    )
    assert mismatch.status_code == 422
    assert mismatch.json()["error"]["code"] == "confirm_mismatch"
    assert deleted.call_count == 0
    ok = await client.request(
        "DELETE", f"{API}/channels/20", json={"confirm": "새-채널"}, headers=admin
    )
    assert ok.status_code == 204
    logs = await AuditLogModel.filter(action__startswith="discord.channel")
    assert sorted(log.action for log in logs) == [
        "discord.channel.create",
        "discord.channel.delete",
        "discord.channel.update",
    ]


async def test_channel_of_other_guild_and_category_rules(
    client: AsyncClient, admin: dict[str, str], discord: respx.MockRouter
) -> None:
    discord.get("/channels/20").respond(json={**_channel("20", "남의 채널"), "guild_id": "2"})
    other = await client.patch(f"{API}/channels/20", json={"name": "x"}, headers=admin)
    assert other.json()["error"]["code"] == "channel_not_found"
    category = {"type": "CATEGORY", "name": "운영", "parent_id": "30"}
    assert (await client.post(f"{API}/channels", json=category, headers=admin)).status_code == 422


async def test_roles_list_create_update_delete(
    client: AsyncClient, admin: dict[str, str], discord: respx.MockRouter
) -> None:
    _roles(discord)
    listed = await client.get(f"{API}/roles", headers=admin)
    assert listed.status_code == 200, listed.text
    items = listed.json()["items"]
    assert [r["name"] for r in items] == ["운영진", "봇", "HC 8기", "@everyone"]  # 위부터
    by_name = {r["name"]: r for r in items}
    assert by_name["HC 8기"]["manageable"] is True
    assert by_name["HC 8기"]["color"] == "#0000FF"
    assert by_name["HC 8기"]["permissions"] == ["ADMINISTRATOR"]  # 모르는 비트는 목록에 없음
    assert (by_name["운영진"]["manageable"], by_name["봇"]["manageable"]) == (False, False)
    assert by_name["@everyone"]["is_everyone"] is True

    created = discord.post("/guilds/1/roles").respond(json={**ROLES[2], "id": "62"})
    response = await client.post(
        f"{API}/roles",
        json={"name": "HC 9기", "color": "#00ff00", "permissions": ["VIEW_CHANNEL"]},
        headers=admin,
    )
    assert response.status_code == 201, response.text
    assert _body(created) == {
        "name": "HC 9기",
        "color": 0x00FF00,
        "hoist": False,
        "mentionable": False,
        "permissions": str(VIEW),
    }

    # 수정: 모르는 비트는 그대로 둔다 (관리자 권한을 떼는 것은 최고 관리자라 허용)
    modified = discord.patch("/guilds/1/roles/60").respond(json=ROLES[2])
    updated = await client.patch(
        f"{API}/roles/60", json={"permissions": ["VIEW_CHANNEL"], "color": None}, headers=admin
    )
    assert updated.status_code == 200, updated.text
    assert _body(modified) == {"color": 0, "permissions": str(UNKNOWN | VIEW)}

    managed = await client.patch(f"{API}/roles/50", json={"name": "x"}, headers=admin)
    assert managed.json()["error"]["code"] == "role_not_editable"
    everyone = await client.request(
        "DELETE", f"{API}/roles/1", json={"confirm": "@everyone"}, headers=admin
    )
    assert everyone.json()["error"]["code"] == "role_not_editable"
    missing = await client.patch(f"{API}/roles/404", json={"name": "x"}, headers=admin)
    assert missing.json()["error"]["code"] == "role_not_found"
    discord.delete("/guilds/1/roles/60").respond(204)
    deleted = await client.request(
        "DELETE", f"{API}/roles/60", json={"confirm": "HC 8기"}, headers=admin
    )
    assert deleted.status_code == 204


async def test_reorder_roles(
    client: AsyncClient, admin: dict[str, str], discord: respx.MockRouter
) -> None:
    _roles(discord)
    route = discord.patch("/guilds/1/roles").respond(json=ROLES)
    response = await client.patch(
        f"{API}/roles/positions",
        json={"positions": [{"role_id": "60", "position": 4}]},
        headers=admin,
    )
    assert response.status_code == 200, response.text
    assert _body(route) == [{"id": "60", "position": 4}]
    assert len(response.json()["items"]) == 4


async def test_dangerous_permissions_super_admin_only(
    client: AsyncClient, settings: Settings, discord: respx.MockRouter
) -> None:
    """G9: 위험 권한을 붙이거나 떼는 것은 최고 관리자만, 다른 권한은 관리 권한이면 된다."""
    staff = await _staff(settings, {READ, MANAGE}, all_data=True)
    _roles(discord)
    created = discord.post("/guilds/1/roles").respond(json={**ROLES[3], "id": "62"})
    modified = discord.patch("/guilds/1/roles/60").respond(json=ROLES[2])

    add = await client.post(
        f"{API}/roles", json={"name": "위험", "permissions": ["MANAGE_GUILD"]}, headers=staff
    )
    assert add.status_code == 403
    assert add.json()["error"]["code"] == "dangerous_permission_super_admin_only"
    remove = await client.patch(f"{API}/roles/60", json={"permissions": []}, headers=staff)
    assert remove.status_code == 403  # 관리자 권한을 떼는 것도 막는다
    assert (created.call_count, modified.call_count) == (0, 0)

    keep = await client.patch(
        f"{API}/roles/60", json={"permissions": ["ADMINISTRATOR", "VIEW_CHANNEL"]}, headers=staff
    )
    assert keep.status_code == 200, keep.text
    plain = await client.post(
        f"{API}/roles", json={"name": "평범", "permissions": ["VIEW_CHANNEL"]}, headers=staff
    )
    assert plain.status_code == 201


async def test_scope_and_discord_errors(
    client: AsyncClient, settings: Settings, admin: dict[str, str], discord: respx.MockRouter
) -> None:
    cohort = await create_cohort()
    await _link(cohort, "1")
    await DiscordGuildModel.create(discord_guild_id="3", guild_type=DiscordGuildType.ALUMNI)
    scoped = await _staff(settings, {READ, MANAGE}, cohort_ids=(cohort.id,))
    reader = await _staff(settings, {READ}, cohort_ids=(cohort.id,))
    discord.get("/guilds/1/channels").respond(json=[])
    discord.get("/guilds/3/channels").respond(json=[])

    assert (await client.get(f"{API}/channels", headers=scoped)).status_code == 200
    alumni = "/api/v1/admin/discord/guilds/3/channels"
    assert (await client.get(alumni, headers=scoped)).status_code == 403  # 수료생 서버는 전체만
    body = {"name": "새-채널"}
    assert (await client.post(f"{API}/channels", json=body, headers=reader)).status_code == 403

    # Discord 403(봇 권한·역할 순서) → 409, 400 → 422(Discord 문장 포함)
    route = discord.post("/guilds/1/channels")
    route.respond(403, json={"code": 50013, "message": "Missing Permissions"})
    denied = await client.post(f"{API}/channels", json=body, headers=scoped)
    assert denied.status_code == 409
    assert denied.json()["error"]["code"] == "discord_missing_permissions"
    route.respond(400, json={"code": 50035, "message": "Invalid Form Body"})
    rejected = await client.post(f"{API}/channels", json=body, headers=admin)
    assert rejected.status_code == 422
    assert "Invalid Form Body" in rejected.json()["error"]["message"]
