"""서버 템플릿 적용·이력 API (DB-9c, decisions G9·G18). 원본 적용 테스트를 옮겨서."""

import json
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
import respx
from fastapi import FastAPI
from httpx import AsyncClient

from app.contexts.academy.infrastructure.models import CohortModel
from app.contexts.audit.infrastructure.models import AuditLogModel
from app.contexts.discord.application.guild_template_apply import TemplateApplicationWorker
from app.contexts.discord.domain.enums import GuildTemplateApplicationStatus
from app.contexts.discord.domain.permissions import VIEW_CHANNEL
from app.contexts.discord.infrastructure.discord_gateway import RestGuildGateway
from app.contexts.discord.infrastructure.guild_template_applications import (
    TortoiseTemplateApplicationRepository,
)
from app.contexts.discord.infrastructure.models import DiscordGuildTemplateApplicationModel
from app.core.config import Settings
from app.core.dependencies import get_app_settings
from app.core.messaging import build_discord
from tests.api.test_discord_guilds import _staff, admin, discord
from tests.factories.academy import create_cohort
from tests.factories.discord_templates import example

pytestmark = pytest.mark.api

__all__ = ["admin", "discord"]

API = "/api/v1/admin/discord"
READ, MANAGE = "discord.guild_template.read", "discord.guild_template.manage"
Status = GuildTemplateApplicationStatus
EMPTY_PLAN = {
    "summary": {"create": 0, "update": 0, "unchanged": 0, "conflict": 0, "skip": 0},
    "items": [],
}


class InlineDispatcher:
    """워커로 보내는 대신 그 자리에서 적용한다 (respx로 고정한 Discord에)."""

    def __init__(self, app: FastAPI) -> None:
        self._app = app
        self.reasons: list[str] = []
        self.fail = False

    async def dispatch(self, application_id: uuid.UUID, *, reason: str) -> None:
        if self.fail:
            raise ConnectionError("redis down")
        self.reasons.append(reason)
        settings = self._app.dependency_overrides[get_app_settings]()
        setup = build_discord(settings, self._app.state.http_client)
        assert setup.client is not None
        worker = TemplateApplicationWorker(
            applications=TortoiseTemplateApplicationRepository(),
            discord=RestGuildGateway(setup.client),
            cache=None,
            now=lambda: datetime.now(UTC),
        )
        await worker.run(application_id, reason=reason)


@pytest.fixture
def inline(app: FastAPI, discord: respx.MockRouter) -> InlineDispatcher:
    dispatcher = InlineDispatcher(app)
    app.state.discord_template_application_dispatcher = dispatcher
    return dispatcher


def _server(mock: respx.MockRouter) -> list[dict[str, Any]]:
    """기수 서버: @everyone(1)·봇 역할(50, 관리자 아님)·운영진(60)·카테고리 '공지'(10)."""
    mock.get("/users/@me").respond(json={"id": "900", "username": "oz-bot"})
    mock.get("/guilds/1/members/900").respond(json={"roles": ["50"]})
    roles: list[dict[str, Any]] = [
        {"id": "1", "name": "@everyone", "position": 0, "permissions": "0"},
        {"id": "50", "name": "오즈봇", "position": 2, "permissions": "0", "managed": True},
        {"id": "60", "name": "캠프원", "position": 1, "permissions": "0"},
    ]
    mock.get("/guilds/1/roles").mock(side_effect=lambda _: httpx.Response(200, json=roles))
    mock.get("/guilds/1/channels").respond(
        json=[{"id": "10", "name": "공지", "type": 4, "position": 0, "permission_overwrites": []}]
    )
    return roles


def _created_roles(roles: list[dict[str, Any]]) -> Callable[[httpx.Request], httpx.Response]:
    ids = iter(range(701, 799))

    def create(request: httpx.Request) -> httpx.Response:
        # Discord는 새 역할을 맨 아래(1)에 두고 나머지를 한 칸씩 올린다
        for role in roles:
            if role["position"]:
                role["position"] += 1
        role = {**json.loads(request.content), "id": str(next(ids)), "position": 1}
        roles.append(role)
        return httpx.Response(200, json=role)

    return create


def _created_channels() -> Callable[[httpx.Request], httpx.Response]:
    ids = iter(range(30, 99))

    def create(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        return httpx.Response(200, json={"id": str(next(ids)), "position": 0, **body})

    return create


def _apply_body(template_id: str) -> dict[str, Any]:
    return {
        "template_id": template_id,
        "variables": {"프로젝트명": "헬스 앱"},
        "repeats": {"project": {"start": 1, "end": 1}, "study": {"values": []}},
    }


async def _template(client: AsyncClient, headers: dict[str, str]) -> str:
    response = await client.post(
        f"{API}/guild-templates",
        json={"name": "기본 구성", "content": example(), "bootcamp_id": None},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


async def _linked_cohort() -> uuid.UUID:
    cohort = await create_cohort(code="AH", cohort_number=3)
    await CohortModel.filter(id=cohort.id).update(discord_guild_id="1")
    return cohort.id


def _sent(route: respx.Route, index: int = -1) -> Any:
    return json.loads(route.calls[index].request.content)


async def test_apply_runs_and_records_result(
    client: AsyncClient,
    admin: dict[str, str],
    discord: respx.MockRouter,
    inline: InlineDispatcher,
) -> None:
    cohort_id = await _linked_cohort()
    template_id = await _template(client, admin)
    roles = _server(discord)
    create_role = discord.post("/guilds/1/roles").mock(side_effect=_created_roles(roles))
    reorder = discord.patch("/guilds/1/roles").mock(
        side_effect=lambda _: httpx.Response(200, json=roles)
    )
    modify_category = discord.patch("/channels/10").mock(
        side_effect=lambda r: httpx.Response(
            200,
            json={"id": "10", "name": "공지", "type": 4, "position": 0, **json.loads(r.content)},
        )
    )
    create_channel = discord.post("/guilds/1/channels").mock(side_effect=_created_channels())

    response = await client.post(
        f"{API}/cohorts/{cohort_id}/guild-template-applications",
        json=_apply_body(template_id),
        headers=admin,
    )
    assert response.status_code == 202, response.text
    body = response.json()
    assert body["status"] == "PENDING"  # 요청 응답은 저장 직후
    assert body["progress"]["done"] == 0
    application = await DiscordGuildTemplateApplicationModel.get(id=body["id"])
    assert application.status == Status.SUCCEEDED
    assert application.result is not None
    assert application.result["done"] == application.result["total"]

    assert [_sent(create_role, i)["name"] for i in range(2)] == ["AH 3기", "AH 3기 프로젝트 1팀"]
    reason = create_role.calls[0].request.headers["X-Audit-Log-Reason"]
    assert "%5Badmin%5D" in reason or reason.startswith("[admin]")
    # 템플릿 역할(기수 → 팀)을 봇 역할 바로 아래로
    assert _sent(reorder) == [
        {"id": "701", "position": 3},
        {"id": "702", "position": 2},
        {"id": "60", "position": 1},
    ]
    bot_view = {"id": "50", "type": 0, "allow": str(VIEW_CHANNEL), "deny": "0"}
    assert _sent(modify_category)["permission_overwrites"] == [
        {"id": "1", "type": 0, "allow": "0", "deny": str(VIEW_CHANNEL)},
        {"id": "701", "type": 0, "allow": str(VIEW_CHANNEL), "deny": "0"},
        bot_view,  # 비공개라 봇 역할에 보기 허용
    ]
    payloads = [json.loads(call.request.content) for call in create_channel.calls]
    project = next(p for p in payloads if p["name"] == "프로젝트 1팀")
    assert project["permission_overwrites"] == [
        {"id": "1", "type": 0, "allow": "0", "deny": str(VIEW_CHANNEL)},
        {"id": "702", "type": 0, "allow": str(VIEW_CHANNEL), "deny": "0"},
        bot_view,
    ]
    meeting = next(p for p in payloads if p["name"] == "회의")
    assert meeting["topic"] == "헬스 앱 · 1팀"
    assert meeting["permission_overwrites"] == project["permission_overwrites"]  # 카테고리 동기화

    history = await client.get(
        f"{API}/cohorts/{cohort_id}/guild-template-applications", headers=admin
    )
    assert [(i["id"], i["status"], i["adjusted"]) for i in history.json()["items"]] == [
        (body["id"], "SUCCEEDED", False)
    ]
    detail = (
        await client.get(f"{API}/guild-template-applications/{body['id']}", headers=admin)
    ).json()
    assert detail["inputs"]["repeats"]["project"] == {"start": 1, "end": 1, "values": None}
    assert detail["inputs"]["variables"] == {"프로젝트명": "헬스 앱"}
    assert {i["status"] for i in detail["items"]} == {"SUCCEEDED"}
    assert detail["requested_by"]["name"]
    assert "spec" not in detail["items"][0]
    # 조정하지 않아도 쓴 구성을 남긴다 (G33)
    assert detail["adjusted"] is False
    assert [c["key"] for c in detail["content"]["categories"]] == ["notice", "study", "project"]
    assert "content" not in detail["inputs"]
    audit = await AuditLogModel.get(target_type="discord_guild_template_application")
    assert audit.action == "discord.guild_template.apply"


async def test_item_failure_continues_and_marks_failed(
    client: AsyncClient,
    admin: dict[str, str],
    discord: respx.MockRouter,
    inline: InlineDispatcher,
) -> None:
    cohort_id = await _linked_cohort()
    template_id = await _template(client, admin)
    roles = _server(discord)
    discord.post("/guilds/1/roles").respond(403, json={"message": "Missing Permissions"})
    discord.patch("/guilds/1/roles").mock(side_effect=lambda _: httpx.Response(200, json=roles))
    discord.patch("/channels/10").respond(
        json={"id": "10", "name": "공지", "type": 4, "position": 0}
    )
    discord.post("/guilds/1/channels").mock(side_effect=_created_channels())

    response = await client.post(
        f"{API}/cohorts/{cohort_id}/guild-template-applications",
        json=_apply_body(template_id),
        headers=admin,
    )
    detail = (
        await client.get(
            f"{API}/guild-template-applications/{response.json()['id']}", headers=admin
        )
    ).json()
    assert detail["status"] == "FAILED"
    assert detail["failed"] == 2  # 기수·팀 역할
    team = next(i for i in detail["items"] if i["id"] == "role:team:1")
    assert (team["status"], team["error"]) == (
        "FAILED",
        "봇 권한이 없거나 대상이 봇 역할보다 위에 있습니다.",
    )
    assert detail["progress"]["done"] == detail["progress"]["total"]


async def test_in_progress_409_dispatch_failure_and_permissions(
    client: AsyncClient,
    settings: Settings,
    admin: dict[str, str],
    discord: respx.MockRouter,
    inline: InlineDispatcher,
) -> None:
    cohort_id = await _linked_cohort()
    template_id = await _template(client, admin)
    _server(discord)
    path = f"{API}/cohorts/{cohort_id}/guild-template-applications"

    running = await DiscordGuildTemplateApplicationModel.create(
        template_id=template_id,
        template_name="기본 구성",
        cohort_id=cohort_id,
        guild_id="1",
        status=Status.IN_PROGRESS,
        inputs={},
        plan=EMPTY_PLAN,
    )
    busy = await client.post(path, json=_apply_body(template_id), headers=admin)
    assert busy.status_code == 409
    assert busy.json()["error"]["code"] == "guild_template_application_in_progress"
    await DiscordGuildTemplateApplicationModel.filter(id=running.id).update(status=Status.SUCCEEDED)

    # 워커로 보내지 못하면 FAILED로 남기고 503
    inline.fail = True
    down = await client.post(path, json=_apply_body(template_id), headers=admin)
    assert down.status_code == 503
    failed = await DiscordGuildTemplateApplicationModel.filter(status=Status.FAILED).first()
    assert failed is not None
    assert failed.error_message == "적용 요청을 워커로 보내지 못했습니다."

    # 이력: 그 기수의 조회 권한 / 적용: 관리 권한
    other = await create_cohort()
    outsider = await _staff(settings, {READ, MANAGE}, cohort_ids=(other.id,))
    assert (await client.get(path, headers=outsider)).status_code == 403
    detail = f"{API}/guild-template-applications/{running.id}"
    assert (await client.get(detail, headers=outsider)).status_code == 403
    assert (
        await client.post(path, json=_apply_body(template_id), headers=outsider)
    ).status_code == 403
    reader = await _staff(settings, {READ}, cohort_ids=(cohort_id,))
    listed = await client.get(path, headers=reader)
    assert listed.status_code == 200
    assert listed.json()["total"] == 2
    assert (await client.get(detail, headers=reader)).status_code == 200
    assert (
        await client.get(f"{API}/guild-template-applications/{uuid.uuid4()}", headers=admin)
    ).status_code == 404


async def test_adjusted_content_applies_only_this_time(
    client: AsyncClient,
    settings: Settings,
    admin: dict[str, str],
    discord: respx.MockRouter,
    inline: InlineDispatcher,
) -> None:
    """구성 조정 (G32·G33): 이번 적용에만 조정한 구성을 쓰고 이력에 남긴다. 템플릿은 그대로."""
    cohort_id = await _linked_cohort()
    template_id = await _template(client, admin)
    roles = _server(discord)
    create_role = discord.post("/guilds/1/roles").mock(side_effect=_created_roles(roles))
    discord.patch("/guilds/1/roles").mock(side_effect=lambda _: httpx.Response(200, json=roles))
    discord.patch("/channels/10").mock(
        side_effect=lambda r: httpx.Response(
            200,
            json={"id": "10", "name": "공지", "type": 4, "position": 0, **json.loads(r.content)},
        )
    )
    create_channel = discord.post("/guilds/1/channels").mock(side_effect=_created_channels())

    # 스터디·프로젝트 카테고리를 빼고 역할 이름을 바꾼다
    adjusted = example()
    adjusted["categories"] = adjusted["categories"][:1]
    adjusted["roles"][0]["name"] = "{과정 코드} {기수} 캠프원"
    body = {**_apply_body(template_id), "content": adjusted}
    plans = f"{API}/cohorts/{cohort_id}/guild-template-plans"
    preview = await client.post(plans, json=body, headers=admin)
    assert preview.status_code == 200, preview.text
    names = {i["name"] for i in preview.json()["items"]}
    assert "AH 3기 캠프원" in names
    assert not {"스터디", "프로젝트 1팀"} & names

    response = await client.post(
        f"{API}/cohorts/{cohort_id}/guild-template-applications", json=body, headers=admin
    )
    assert response.status_code == 202, response.text
    assert response.json()["adjusted"] is True
    assert _sent(create_role, 0)["name"] == "AH 3기 캠프원"
    assert {_sent(create_channel, i)["name"] for i in range(len(create_channel.calls))} == {
        "공지사항"
    }
    detail = (
        await client.get(
            f"{API}/guild-template-applications/{response.json()['id']}", headers=admin
        )
    ).json()
    assert detail["adjusted"] is True
    assert [c["key"] for c in detail["content"]["categories"]] == ["notice"]
    assert detail["content"]["roles"][0]["name"] == "{과정 코드} {기수} 캠프원"
    template = (await client.get(f"{API}/guild-templates/{template_id}", headers=admin)).json()
    assert len(template["content"]["categories"]) == 3  # 템플릿은 그대로
    audit = await AuditLogModel.get(target_type="discord_guild_template_application")
    assert audit.after is not None
    assert audit.after["adjusted"] is True

    # 템플릿과 같은 구성을 보내면 조정이 아니다
    same = {**_apply_body(template_id), "content": template["content"]}
    plain = await client.post(plans, json=same, headers=admin)
    assert plain.status_code == 200

    # 구성 검증은 템플릿 저장과 같다
    broken = example()
    broken["roles"].append({"key": "cohort", "name": "중복"})
    invalid = await client.post(
        plans, json={**_apply_body(template_id), "content": broken}, headers=admin
    )
    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "invalid_guild_template"
    assert "조정한 구성" in invalid.json()["error"]["message"]

    # 위험 권한을 넣는 조정은 최고 관리자만
    risky = example()
    risky["roles"][0]["permissions"] = ["ADMINISTRATOR"]
    staff = await _staff(settings, {READ, MANAGE}, cohort_ids=(cohort_id,))
    denied = await client.post(
        plans, json={**_apply_body(template_id), "content": risky}, headers=staff
    )
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "dangerous_permission_super_admin_only"


async def test_fail_stale_applications() -> None:
    cohort_id = await _linked_cohort()
    now = datetime.now(UTC)

    async def application(status: Status, started_at: datetime | None = None) -> uuid.UUID:
        row = await DiscordGuildTemplateApplicationModel.create(
            template_name="기본 구성",
            cohort_id=cohort_id,
            guild_id="1",
            status=status,
            inputs={},
            plan=EMPTY_PLAN,
            started_at=started_at,
        )
        return row.id

    stale = await application(Status.IN_PROGRESS, started_at=now - timedelta(minutes=20))
    running = await application(Status.IN_PROGRESS, started_at=now)
    waiting = await application(Status.PENDING)  # 방금 요청

    count = await TortoiseTemplateApplicationRepository().fail_stale(
        now - timedelta(minutes=10), now=now
    )
    assert count == 1
    rows = {
        r.id: r
        for r in await DiscordGuildTemplateApplicationModel.filter(id__in=[stale, running, waiting])
    }
    assert rows[stale].status == Status.FAILED
    assert "멈췄습니다" in (rows[stale].error_message or "")
    assert rows[running].status == Status.IN_PROGRESS
    assert rows[waiting].status == Status.PENDING
    # 끝난 뒤 늦게 도착한 결과는 덮어쓰지 않는다
    assert not await TortoiseTemplateApplicationRepository().finish(
        stale, status=Status.SUCCEEDED, now=now, result={}
    )
