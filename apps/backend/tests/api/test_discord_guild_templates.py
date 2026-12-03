"""기수 서버 템플릿 API (DB-9a, decisions G9·G18)."""

from typing import Any

import pytest
from httpx import AsyncClient

from app.contexts.audit.infrastructure.models import AuditLogModel
from app.contexts.discord.infrastructure.models import DiscordGuildTemplateApplicationModel
from app.core.config import Settings
from tests.api.test_discord_guilds import _staff, admin
from tests.factories.academy import create_cohort
from tests.factories.discord_templates import example

pytestmark = pytest.mark.api

__all__ = ["admin"]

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
