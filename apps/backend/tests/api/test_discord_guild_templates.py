"""기수 서버 템플릿 API (DB-9a, decisions G9·G18)."""

from typing import Any

import pytest
import respx
from httpx import AsyncClient

from app.contexts.academy.infrastructure.models import CohortModel
from app.contexts.audit.infrastructure.models import AuditLogModel
from app.contexts.discord.infrastructure.models import DiscordGuildTemplateApplicationModel
from app.core.config import Settings
from tests.api.test_discord_guilds import _staff, admin, discord
from tests.factories.academy import create_cohort
from tests.factories.discord_templates import example

pytestmark = pytest.mark.api

__all__ = ["admin", "discord"]

API = "/api/v1/admin/discord"
READ, MANAGE = "discord.guild_template.read", "discord.guild_template.manage"


def _body(name: str = "기본 구성", **extra: Any) -> dict[str, Any]:
    return {"name": name, "description": "새 기수 서버", "content": example(), **extra}


async def _create(client: AsyncClient, headers: dict[str, str], **body: Any) -> dict[str, Any]:
    response = await client.post(f"{API}/guild-templates", json=_body(**body), headers=headers)
    assert response.status_code == 201, response.text
    return dict(response.json())


async def test_crud_counts_and_rules(client: AsyncClient, admin: dict[str, str]) -> None:
    cohort = await create_cohort()
    common = await _create(client, admin, bootcamp_id=None)
    assert common["counts"] == {"roles": 2, "categories": 3, "channels": 4, "repeat_sets": 2}
    assert common["content"]["roles"][0]["name"] == "{과정 코드} {기수}"
    course = await _create(client, admin, bootcamp_id=str(cohort.bootcamp_id))

    listed = (await client.get(f"{API}/guild-templates", headers=admin)).json()
    assert [t["id"] for t in listed["items"]] == [common["id"], course["id"]]  # 공통 → 과정
    only_common = await client.get(
        f"{API}/guild-templates", params={"common": "true"}, headers=admin
    )
    assert [t["id"] for t in only_common.json()["items"]] == [common["id"]]

    # 같은 범위 같은 이름 409, 구성 검사 422
    dup = await client.post(f"{API}/guild-templates", json=_body(bootcamp_id=None), headers=admin)
    assert dup.json()["error"]["code"] == "guild_template_name_taken"
    bad = await client.post(
        f"{API}/guild-templates",
        json=_body(
            "잘못", bootcamp_id=None, content=example(roles=[{"key": "a", "name": "{없음}"}])
        ),
        headers=admin,
    )
    assert bad.status_code == 422
    assert bad.json()["error"]["code"] == "invalid_guild_template"

    # 적용한 기수 수, 수정, 삭제해도 적용 이력은 남는다
    await DiscordGuildTemplateApplicationModel.create(
        template_id=course["id"],
        template_name="기본 구성",
        cohort_id=cohort.id,
        guild_id="1",
        inputs={},
        plan={},
    )
    path = f"{API}/guild-templates/{course['id']}"
    assert (await client.get(path, headers=admin)).json()["applied_cohort_count"] == 1
    updated = await client.put(
        path,
        json={"name": "새 이름", "content": example(channels=[{"name": "잡담"}])},
        headers=admin,
    )
    assert updated.status_code == 200, updated.text
    assert (updated.json()["name"], updated.json()["counts"]["channels"]) == ("새 이름", 5)
    options = (await client.get(f"{API}/cohorts/{cohort.id}/guild-templates", headers=admin)).json()
    assert [t["id"] for t in options["items"]] == [course["id"], common["id"]]  # 과정 → 공통
    assert (await client.delete(path, headers=admin)).status_code == 204
    application = await DiscordGuildTemplateApplicationModel.get(cohort_id=cohort.id)
    assert application.template_id is None  # type: ignore[attr-defined]
    actions = sorted(
        log.action for log in await AuditLogModel.filter(target_type="discord_guild_template")
    )
    assert actions == [
        "discord.guild_template.create",
        "discord.guild_template.create",
        "discord.guild_template.delete",
        "discord.guild_template.update",
    ]


async def test_list_names_search_and_counts(
    client: AsyncClient, settings: Settings, admin: dict[str, str]
) -> None:
    """목록 보완 (DB-9d, G30): 과정 이름, 이름 검색, 범위 탭 건수."""
    mine, other = await create_cohort(), await create_cohort()
    common = await _create(client, admin, name="공통 기본", bootcamp_id=None)
    await _create(client, admin, name="공통 실습", bootcamp_id=None)
    course = await _create(client, admin, name="과정 기본", bootcamp_id=str(mine.bootcamp_id))
    await _create(client, admin, name="다른 과정 기본", bootcamp_id=str(other.bootcamp_id))
    assert common["bootcamp_name"] is None
    assert course["bootcamp_name"].startswith("운영과정 ")

    listed = (await client.get(f"{API}/guild-templates", headers=admin)).json()
    assert listed["counts"] == {"ALL": 4, "BOOTCAMP": 2, "COMMON": 2}
    names = {t["name"]: t["bootcamp_name"] for t in listed["items"]}
    assert names["과정 기본"] == course["bootcamp_name"]

    # 범위·과정 필터는 건수에 영향이 없고, 검색은 목록과 건수 모두에 반영
    found = (
        await client.get(
            f"{API}/guild-templates", params={"q": " 기본 ", "common": "false"}, headers=admin
        )
    ).json()
    assert [t["name"] for t in found["items"]] == ["과정 기본", "다른 과정 기본"]
    assert (found["total"], found["counts"]) == (2, {"ALL": 3, "BOOTCAMP": 2, "COMMON": 1})

    # 담당 범위 밖 과정은 건수에서도 빠진다
    staff = await _staff(settings, {READ}, cohort_ids=(mine.id,))
    scoped = (await client.get(f"{API}/guild-templates", headers=staff)).json()
    assert scoped["counts"] == {"ALL": 3, "BOOTCAMP": 1, "COMMON": 2}


async def test_scope_permissions(
    client: AsyncClient, settings: Settings, admin: dict[str, str]
) -> None:
    mine, other = await create_cohort(), await create_cohort()
    common = await _create(client, admin, bootcamp_id=None)
    my_course = await _create(client, admin, bootcamp_id=str(mine.bootcamp_id))
    other_course = await _create(client, admin, bootcamp_id=str(other.bootcamp_id))

    # 기수 담당 직원: 공통 + 그 기수 과정 템플릿을 보고, 쓰기는 과정 범위가 있어야
    staff = await _staff(settings, {READ, MANAGE}, cohort_ids=(mine.id,))
    listed = (await client.get(f"{API}/guild-templates", headers=staff)).json()
    assert {t["id"] for t in listed["items"]} == {common["id"], my_course["id"]}
    assert (
        await client.get(f"{API}/guild-templates/{other_course['id']}", headers=staff)
    ).status_code == 404
    assert (
        await client.put(f"{API}/guild-templates/{my_course['id']}", json=_body(), headers=staff)
    ).status_code == 403  # 기수 범위로는 과정 템플릿을 고칠 수 없다
    course_staff = await _staff(settings, {READ, MANAGE}, bootcamp_ids=(mine.bootcamp_id,))
    assert (
        await client.put(
            f"{API}/guild-templates/{my_course['id']}", json=_body("바꿈"), headers=course_staff
        )
    ).status_code == 200
    common_body = _body("공통 2", bootcamp_id=None)
    assert (
        await client.post(f"{API}/guild-templates", json=common_body, headers=course_staff)
    ).status_code == 403  # 공통은 데이터 범위 전체만
    assert (
        await client.get(f"{API}/cohorts/{other.id}/guild-templates", headers=staff)
    ).status_code == 403
    nobody = await _staff(settings, {"discord.guild.read"}, all_data=True)
    assert (await client.get(f"{API}/guild-templates", headers=nobody)).status_code == 403


async def test_dangerous_permissions_super_admin_only(
    client: AsyncClient, settings: Settings, admin: dict[str, str]
) -> None:
    staff = await _staff(settings, {READ, MANAGE}, all_data=True)
    risky = example()
    risky["roles"][0]["permissions"] = ["ADMINISTRATOR"]
    added = await client.post(
        f"{API}/guild-templates", json=_body(bootcamp_id=None, content=risky), headers=staff
    )
    assert added.status_code == 403
    assert added.json()["error"]["code"] == "dangerous_permission_super_admin_only"
    template = await _create(client, admin, bootcamp_id=None, content=risky)
    path = f"{API}/guild-templates/{template['id']}"
    # 위험 권한을 그대로 두고 다른 것만 고치는 것은 된다, 빼는 것은 최고 관리자만
    same = await client.put(path, json=_body("이름만", content=risky), headers=staff)
    assert same.status_code == 200, same.text
    removed = await client.put(path, json=_body("뺌", content=example()), headers=staff)
    assert removed.status_code == 403


# ------------------------------------------------------------------ 적용 미리보기 (DB-9b)
def _server(mock: respx.MockRouter, roles: list[dict[str, Any]] | None = None) -> None:
    mock.get("/users/@me").respond(json={"id": "900", "username": "oz-bot"})
    mock.get("/guilds/1/members/900").respond(json={"roles": ["50"]})
    bot = {"id": "50", "name": "오즈봇", "position": 10, "permissions": "8", "managed": True}
    everyone = {"id": "1", "name": "@everyone", "position": 0, "permissions": "0"}
    mock.get("/guilds/1/roles").respond(json=[everyone, bot, *(roles or [])])
    mock.get("/guilds/1/channels").respond(
        json=[{"id": "10", "name": "공지", "type": 4, "position": 0, "permission_overwrites": []}]
    )


def _apply(template_id: str, **extra: Any) -> dict[str, Any]:
    return {
        "template_id": template_id,
        "variables": {"프로젝트명": "헬스 앱"},
        "repeats": {"project": {"count": 1}, "study": {"rows": [{"주제": "알고리즘"}]}},
        **extra,
    }


async def test_preview_plan(
    client: AsyncClient, settings: Settings, admin: dict[str, str], discord: respx.MockRouter
) -> None:
    cohort = await create_cohort()
    template = await _create(client, admin, bootcamp_id=None)
    path = f"{API}/cohorts/{cohort.id}/guild-template-plans"

    # 서버가 연결되지 않은 기수
    unlinked = await client.post(path, json=_apply(template["id"]), headers=admin)
    assert unlinked.json()["error"]["code"] == "cohort_guild_not_linked"

    await CohortModel.filter(id=cohort.id).update(discord_guild_id="1")
    _server(discord)
    response = await client.post(path, json=_apply(template["id"]), headers=admin)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["guild_id"] == "1"
    items = {i["id"]: i for i in body["items"]}
    assert items["category:notice"]["action"] == "UPDATE"  # 같은 이름 카테고리를 맞춘다
    assert items["role:team:1"]["action"] == "CREATE"
    assert "spec" not in items["role:team:1"]
    assert body["summary"]["create"] > 0

    # 입력값 오류
    missing = await client.post(path, json=_apply(template["id"], variables={}), headers=admin)
    assert missing.status_code == 422
    assert missing.json()["error"]["code"] == "invalid_template_input"

    # 다른 과정 템플릿
    other = await create_cohort()
    foreign = await _create(client, admin, name="다른 과정", bootcamp_id=str(other.bootcamp_id))
    mismatch = await client.post(path, json=_apply(foreign["id"]), headers=admin)
    assert mismatch.json()["error"]["code"] == "guild_template_bootcamp_mismatch"

    # 권한: 그 기수의 관리 권한이 있어야
    reader = await _staff(settings, {READ}, cohort_ids=(cohort.id,))
    assert (await client.post(path, json=_apply(template["id"]), headers=reader)).status_code == 403
    elsewhere = await _staff(settings, {READ, MANAGE}, cohort_ids=(other.id,))
    assert (
        await client.post(path, json=_apply(template["id"]), headers=elsewhere)
    ).status_code == 403
    manager = await _staff(settings, {READ, MANAGE}, cohort_ids=(cohort.id,))
    assert (
        await client.post(path, json=_apply(template["id"]), headers=manager)
    ).status_code == 200


async def test_preview_dangerous_change_super_admin_only(
    client: AsyncClient, settings: Settings, admin: dict[str, str], discord: respx.MockRouter
) -> None:
    cohort = await create_cohort()
    await CohortModel.filter(id=cohort.id).update(discord_guild_id="1")
    risky = example()
    risky["roles"][0]["permissions"] = ["ADMINISTRATOR"]
    template = await _create(client, admin, bootcamp_id=None, content=risky)
    _server(discord)
    path = f"{API}/cohorts/{cohort.id}/guild-template-plans"
    staff = await _staff(settings, {READ, MANAGE}, all_data=True)
    denied = await client.post(path, json=_apply(template["id"]), headers=staff)
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "dangerous_permission_super_admin_only"
    assert (await client.post(path, json=_apply(template["id"]), headers=admin)).status_code == 200
