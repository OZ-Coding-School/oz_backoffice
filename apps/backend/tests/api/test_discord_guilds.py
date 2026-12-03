"""디스코드 서버 API (DB-3, decisions G4·G9): 목록·상세·연결·해제·봇 점검·캐시·오류 변환."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
import respx
from fastapi import FastAPI
from httpx import AsyncClient
from pydantic import SecretStr

from app.cli import create_super_admin
from app.contexts.academy.domain.entities import Cohort
from app.contexts.academy.infrastructure.models import CohortModel
from app.contexts.discord.domain.enums import BotTaskScheduleType, BotTaskType, DiscordGuildType
from app.contexts.discord.infrastructure.models import (
    DiscordBotTaskModel,
    DiscordGuildModel,
    DiscordTaskTargetModel,
)
from app.contexts.identity.domain.entities import User
from app.contexts.identity.infrastructure.repositories import TortoiseUserRepository
from app.core.config import Settings
from app.core.dependencies import get_app_settings
from app.core.security import JWTService
from app.integrations.discord.client import BASE_URL
from tests.factories.academy import create_cohort
from tests.factories.access import give_permissions
from tests.factories.staff_review import create_applicant

pytestmark = pytest.mark.api

API = "/api/v1/admin/discord/guilds"
READ, MANAGE = "discord.guild.read", "discord.guild.manage"


def bearer(settings: Settings, user: User) -> dict[str, str]:
    token, _ = JWTService(settings).encode(str(user.id), "access", now=datetime.now(UTC))
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
async def discord(app: FastAPI, settings: Settings) -> AsyncIterator[respx.MockRouter]:
    """Discord 드라이버를 켜고 Discord REST를 respx로 고정한다."""
    configured = settings.model_copy(
        update={"discord_driver": "discord", "discord_bot_token": SecretStr("bot-token")}
    )
    app.dependency_overrides[get_app_settings] = lambda: configured
    app.state.http_client = httpx.AsyncClient()
    with respx.mock(base_url=BASE_URL, assert_all_called=False) as mock:
        yield mock
    await app.state.http_client.aclose()
    app.dependency_overrides.pop(get_app_settings)


@pytest.fixture
async def admin(settings: Settings) -> dict[str, str]:
    result = await create_super_admin("boss@nextrunners.co.kr", settings=settings)
    return bearer(settings, result.user)


async def _staff(settings: Settings, codes: set[str], **scope: Any) -> dict[str, str]:
    user = await create_applicant()
    user.approve(now=datetime.now(UTC))
    await TortoiseUserRepository().save(user)
    await give_permissions(user.id, codes, **scope)
    return bearer(settings, user)


def _guild(guild_id: str, name: str, icon: str | None = None) -> dict[str, Any]:
    return {
        "id": guild_id,
        "name": name,
        "icon": icon,
        "approximate_member_count": 30,
        "approximate_presence_count": 5,
    }


async def _link(cohort: Cohort, guild_id: str) -> None:
    await CohortModel.filter(id=cohort.id).update(discord_guild_id=guild_id)


def _bot_guilds(mock: respx.MockRouter, *guilds: dict[str, Any]) -> respx.Route:
    return mock.get("/users/@me/guilds").respond(json=list(guilds))


async def test_list_visibility_filters_and_cache(
    client: AsyncClient, settings: Settings, admin: dict[str, str], discord: respx.MockRouter
) -> None:
    mine, other = await create_cohort(), await create_cohort()
    await _link(mine, "1")
    await _link(other, "2")
    await DiscordGuildModel.create(discord_guild_id="3", guild_type=DiscordGuildType.ALUMNI)
    route = _bot_guilds(
        discord,
        _guild("2", "나 기수"),
        _guild("1", "가 기수", icon="abc"),
        _guild("3", "다 수료생"),
        _guild("4", "라 미연결"),
    )

    listed = await client.get(API, headers=admin)
    assert listed.status_code == 200, listed.text
    items = listed.json()["items"]
    assert [g["id"] for g in items] == ["1", "2", "3", "4"]  # 이름순
    assert items[0]["icon_url"] == "https://cdn.discordapp.com/icons/1/abc.png"
    assert items[0]["guild_type"] == "COHORT"
    assert items[0]["cohort"]["id"] == str(mine.id)
    assert (items[2]["guild_type"], items[3]["guild_type"]) == ("ALUMNI", None)
    assert route.call_count == 1

    # 캐시: 다시 불러도 Discord를 부르지 않고, refresh면 새로 읽는다
    linked = await client.get(API, params={"linked": "false"}, headers=admin)
    assert [g["id"] for g in linked.json()["items"]] == ["4"]
    alumni = await client.get(API, params={"guild_type": "ALUMNI"}, headers=admin)
    assert [g["id"] for g in alumni.json()["items"]] == ["3"]
    assert route.call_count == 1
    await client.get(API, params={"refresh": "true"}, headers=admin)
    assert route.call_count == 2

    # 기수 담당 직원은 자기 기수 서버만, 전체 범위 직원은 모두 (G9)
    scoped = await _staff(settings, {READ}, cohort_ids=(mine.id,))
    seen = await client.get(API, headers=scoped)
    assert [g["id"] for g in seen.json()["items"]] == ["1"]
    everything = await _staff(settings, {READ}, all_data=True)
    assert len((await client.get(API, headers=everything)).json()["items"]) == 4


async def test_bot_invite(
    client: AsyncClient, admin: dict[str, str], discord: respx.MockRouter
) -> None:
    discord.get("/oauth2/applications/@me").respond(json={"id": "777"})
    response = await client.get(f"{API}/bot-invite", headers=admin)
    assert response.status_code == 200, response.text
    assert response.json() == {
        "url": "https://discord.com/oauth2/authorize?client_id=777&permissions=8&scope=bot",
        "permissions": ["ADMINISTRATOR"],
    }


async def test_detail_scope(
    client: AsyncClient, settings: Settings, admin: dict[str, str], discord: respx.MockRouter
) -> None:
    cohort = await create_cohort()
    await _link(cohort, "1")
    await DiscordGuildModel.create(discord_guild_id="3", guild_type=DiscordGuildType.ALUMNI)
    discord.get("/guilds/1").respond(json=_guild("1", "기수 서버"))
    discord.get("/guilds/3").respond(json=_guild("3", "OZ.NEXT"))
    discord.get("/guilds/9").respond(404, json={"code": 10004})

    scoped = await _staff(settings, {READ}, cohort_ids=(cohort.id,))
    detail = await client.get(f"{API}/1", headers=scoped)
    assert detail.status_code == 200, detail.text
    assert detail.json()["cohort"]["cohort_number"] == cohort.cohort_number
    # 수료생 서버·미연결 서버는 전체 범위만
    assert (await client.get(f"{API}/3", headers=scoped)).status_code == 403
    assert (await client.get(f"{API}/9", headers=scoped)).status_code == 403
    missing = await client.get(f"{API}/9", headers=admin)
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "guild_not_found"


async def test_connect_alumni_and_cohort(
    client: AsyncClient, settings: Settings, admin: dict[str, str], discord: respx.MockRouter
) -> None:
    cohort, other = await create_cohort(), await create_cohort()
    discord.get("/guilds/3").respond(json=_guild("3", "OZ.NEXT"))
    discord.get("/guilds/5").respond(json=_guild("5", "기수 서버"))
    discord.get("/guilds/9").respond(403, json={"code": 50001})
    alumni = {"guild_type": "ALUMNI"}

    scoped = await _staff(settings, {READ, MANAGE}, cohort_ids=(cohort.id,))
    assert (
        await client.post(f"{API}/3/connection", json=alumni, headers=scoped)
    ).status_code == 403
    created = await client.post(f"{API}/3/connection", json=alumni, headers=admin)
    assert created.status_code == 201, created.text
    assert created.json()["guild_type"] == "ALUMNI"
    assert await DiscordGuildModel.filter(discord_guild_id="3").exists()
    again = await client.post(f"{API}/3/connection", json=alumni, headers=admin)
    assert again.json()["error"]["code"] == "guild_already_connected"

    # 기수 서버는 cohorts.discord_guild_id (G4), 담당 기수만
    body = {"guild_type": "COHORT", "cohort_id": str(other.id)}
    assert (await client.post(f"{API}/5/connection", json=body, headers=scoped)).status_code == 403
    body["cohort_id"] = str(cohort.id)
    linked = await client.post(f"{API}/5/connection", json=body, headers=scoped)
    assert linked.status_code == 201, linked.text
    assert linked.json()["cohort"]["id"] == str(cohort.id)
    assert (await CohortModel.get(id=cohort.id)).discord_guild_id == "5"
    # 이미 서버가 있는 기수, 다른 종류로 이미 연결된 서버
    taken = await client.post(f"{API}/9/connection", json=body, headers=admin)
    assert taken.json()["error"]["code"] == "cohort_guild_already_linked"
    as_alumni = await client.post(f"{API}/5/connection", json=alumni, headers=admin)
    assert as_alumni.json()["error"]["code"] == "guild_already_connected"
    # 봇이 없는 서버
    missing = await client.post(f"{API}/9/connection", json=alumni, headers=admin)
    assert missing.status_code == 404
    # 요청 형태: 기수 서버는 기수 필수, 다른 종류는 기수 금지
    for bad in ({"guild_type": "COHORT"}, {"guild_type": "ALUMNI", "cohort_id": str(cohort.id)}):
        assert (
            await client.post(f"{API}/9/connection", json=bad, headers=admin)
        ).status_code == 422


async def test_disconnect(
    client: AsyncClient, settings: Settings, admin: dict[str, str], discord: respx.MockRouter
) -> None:
    cohort = await create_cohort()
    await _link(cohort, "5")
    guild = await DiscordGuildModel.create(discord_guild_id="3", guild_type=DiscordGuildType.ALUMNI)
    task = await DiscordBotTaskModel.create(
        name="수료생 역할부여",
        task_type=BotTaskType.ROLE_AUTOMATION,
        schedule_type=BotTaskScheduleType.CRON,
        cron_expression="0 * * * *",
        target_type=DiscordGuildType.ALUMNI,
        guild_id=guild.id,
    )
    in_use = await client.delete(f"{API}/3/connection", headers=admin)
    assert in_use.status_code == 409
    assert in_use.json()["error"]["code"] == "guild_in_use"
    await task.delete()
    assert (await client.delete(f"{API}/3/connection", headers=admin)).status_code == 204
    assert not await DiscordGuildModel.filter(discord_guild_id="3").exists()

    other_scope = await _staff(settings, {READ, MANAGE}, cohort_ids=((await create_cohort()).id,))
    assert (await client.delete(f"{API}/5/connection", headers=other_scope)).status_code == 403
    assert (await client.delete(f"{API}/5/connection", headers=admin)).status_code == 204
    assert (await CohortModel.get(id=cohort.id)).discord_guild_id is None
    gone = await client.delete(f"{API}/5/connection", headers=admin)
    assert gone.json()["error"]["code"] == "guild_not_connected"


async def test_connect_invalidates_list_cache(
    client: AsyncClient, admin: dict[str, str], discord: respx.MockRouter
) -> None:
    route = _bot_guilds(discord, _guild("3", "OZ.NEXT"))
    discord.get("/guilds/3").respond(json=_guild("3", "OZ.NEXT"))
    await client.get(API, headers=admin)
    await client.post(f"{API}/3/connection", json={"guild_type": "ALUMNI"}, headers=admin)
    listed = await client.get(API, headers=admin)
    assert listed.json()["items"][0]["guild_type"] == "ALUMNI"
    assert route.call_count == 2


async def test_bot_health(
    client: AsyncClient, admin: dict[str, str], discord: respx.MockRouter
) -> None:
    cohort = await create_cohort(code="HC", cohort_number=8)
    await _link(cohort, "1")
    task = await DiscordBotTaskModel.create(
        name="역할부여",
        task_type=BotTaskType.ROLE_AUTOMATION,
        schedule_type=BotTaskScheduleType.CRON,
        cron_expression="0 * * * *",
        result_channel_name="봇-결과",
    )
    await DiscordTaskTargetModel.create(bot_task=task, cohort_id=cohort.id)
    discord.get("/guilds/1/roles").respond(
        json=[
            {"id": "1", "name": "@everyone", "position": 0, "permissions": "0"},
            {"id": "50", "name": "봇", "position": 5, "permissions": "8", "managed": True},
            {"id": "60", "name": "HC 8기", "position": 3, "permissions": "0"},
            {"id": "61", "name": "캠프원", "position": 7, "permissions": "0"},
        ]
    )
    discord.get("/users/@me").respond(json={"id": "900", "username": "oz-bot"})
    discord.get("/guilds/1/members/900").respond(json={"roles": ["50"]})
    discord.get("/guilds/1/channels").respond(json=[{"id": "70", "name": "공지", "type": 0}])

    response = await client.get(f"{API}/1/bot-health", headers=admin)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["permissions"] == [{"permission": "ADMINISTRATOR", "granted": True}]
    assert body["bot_top_role"] == "봇"
    assert body["role_checks"] == [
        {"role_name": "HC 8기", "exists": True, "below_bot": True},
        {"role_name": "캠프원", "exists": True, "below_bot": False},  # 봇보다 위
        {"role_name": "별명을수정해주세요!", "exists": False, "below_bot": None},
    ]
    assert body["channel_checks"] == [{"channel_name": "봇-결과", "exists": False}]
    assert body["healthy"] is False


async def test_errors_and_permissions(
    client: AsyncClient, settings: Settings, admin: dict[str, str], discord: respx.MockRouter
) -> None:
    assert (await client.get(API)).status_code == 401
    other = await _staff(settings, {"academy.cohort.read"}, all_data=True)
    assert (await client.get(API, headers=other)).status_code == 403
    reader = await _staff(settings, {READ}, all_data=True)
    alumni = {"guild_type": "ALUMNI"}
    assert (
        await client.post(f"{API}/3/connection", json=alumni, headers=reader)
    ).status_code == 403

    discord.get("/users/@me/guilds").respond(500)
    failed = await client.get(API, headers=admin)
    assert failed.status_code == 503
    assert failed.json()["error"]["code"] == "discord_api_error"


async def test_not_configured(app: FastAPI, client: AsyncClient, admin: dict[str, str]) -> None:
    """개발 기본값(console 드라이버)에서는 Discord를 부르지 않고 503."""
    app.state.http_client = httpx.AsyncClient()
    response = await client.get(API, headers=admin)
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "discord_not_configured"
