"""기수 대상 봇 작업 정의·대상 기수 API (DB-6a, decisions G9·G12·G14)."""

from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
import respx
from fastapi import FastAPI
from httpx import AsyncClient

from app.contexts.academy.infrastructure.models import CohortModel
from app.contexts.discord.domain.enums import DiscordGuildType, ExecutionStatus
from app.contexts.discord.infrastructure.models import (
    DiscordBotExecutionModel,
    DiscordGuildModel,
    DiscordTaskTargetModel,
)
from app.core.clock import FixedClock
from app.core.config import Settings
from tests.api.test_discord_guilds import _staff, admin, discord
from tests.factories.academy import create_cohort

pytestmark = pytest.mark.api

__all__ = ["admin", "discord"]

API = "/api/v1/admin/discord"
READ, MANAGE = "discord.task.read", "discord.task.manage"
NOW = datetime(2026, 11, 5, 0, 0, tzinfo=UTC)  # 서울 11/5(목) 9시: 개강(11/1) 뒤 역할부여 기간


@pytest.fixture(autouse=True)
def fixed_clock(app: FastAPI) -> None:
    """시각을 고정하고, lifespan을 돌리지 않으므로 공유 HTTP 클라이언트를 둔다."""
    app.state.clock = FixedClock(NOW)
    if not hasattr(app.state, "http_client"):
        app.state.http_client = httpx.AsyncClient()


def _role(**extra: Any) -> dict[str, Any]:
    return {
        "name": "역할부여",
        "task_type": "ROLE_AUTOMATION",
        "schedule_type": "CRON",
        "cron_expression": "0 10 * * *",
        "result_channel_name": "봇-결과",
        **extra,
    }


def _message(**extra: Any) -> dict[str, Any]:
    return {
        "name": "주간 만족도",
        "task_type": "RESERVATION_MESSAGE",
        "schedule_type": "CRON",
        "cron_expression": "0 10 * * FRI",
        "message_body": "{기수} 만족도 조사입니다.",
        "target_channel_name": "공지",
        "send_stages": ["IN_PROGRESS"],
        **extra,
    }


async def _post(client: AsyncClient, headers: dict[str, str], body: dict[str, Any]) -> Any:
    return await client.post(f"{API}/bot-tasks", json=body, headers=headers)


async def test_role_task_crud_and_targets(client: AsyncClient, admin: dict[str, str]) -> None:
    a, b = await create_cohort(), await create_cohort()
    created = await _post(client, admin, _role(targets=[{"cohort_id": str(a.id)}]))
    assert created.status_code == 201, created.text
    task = created.json()
    assert isinstance(task["id"], int)
    target = task["targets"][0]
    assert (target["status"], target["cohort"]["id"]) == ("IN_PROGRESS", str(a.id))
    assert target["next_send_at"] == "2026-11-05T01:00:00Z"  # 오늘 10시(서울)
    path = f"{API}/bot-tasks/{task['id']}"

    runs = (await client.get(f"{path}/next-runs", headers=admin)).json()["items"]
    assert len(runs) == 5

    # 대상 추가·끄기·결과 채널 설정, 해제
    put = await client.put(
        f"{path}/cohorts/{b.id}", json={"is_active": False, "result_disabled": True}, headers=admin
    )
    assert put.status_code == 200, put.text
    assert (put.json()["is_active"], put.json()["result_disabled"]) == (False, True)
    listed = (await client.get(f"{API}/bot-tasks", headers=admin)).json()
    assert (listed["items"][0]["target_count"], listed["items"][0]["active_target_count"]) == (2, 1)
    cohort_tasks = (await client.get(f"{API}/cohorts/{b.id}/bot-tasks", headers=admin)).json()
    assert cohort_tasks["items"][0]["task"]["id"] == task["id"]
    assert (await client.delete(f"{path}/cohorts/{b.id}", headers=admin)).status_code == 204
    assert (await client.delete(f"{path}/cohorts/{b.id}", headers=admin)).status_code == 404

    # 수정: 보낸 칸만, 잘못된 cron 422, 메시지 칸은 역할부여에 못 넣음
    patched = await client.patch(path, json={"cron_expression": "0 9 * * MON"}, headers=admin)
    assert patched.json()["cron_expression"] == "0 9 * * MON"
    bad = await client.patch(path, json={"cron_expression": "매일"}, headers=admin)
    assert bad.json()["error"]["code"] == "invalid_bot_task"
    msg = await client.patch(path, json={"message_body": "안녕"}, headers=admin)
    assert msg.status_code == 422

    # 대기·진행 중 실행이 있으면 삭제 409, 없으면 대상·이력과 함께 삭제
    target_row = await DiscordTaskTargetModel.get(bot_task_id=task["id"])
    execution = await DiscordBotExecutionModel.create(
        bot_task_id=task["id"], target=target_row, cohort_id=a.id
    )
    assert (await client.delete(path, headers=admin)).json()["error"][
        "code"
    ] == "bot_task_execution_running"
    await DiscordBotExecutionModel.filter(id=execution.id).update(status=ExecutionStatus.CANCELED)
    assert (await client.delete(path, headers=admin)).status_code == 204
    assert await DiscordBotExecutionModel.all().count() == 0


async def test_message_task_with_template_values_and_scope(
    client: AsyncClient, admin: dict[str, str]
) -> None:
    mine, other = await create_cohort(), await create_cohort()
    template = await client.post(
        f"{API}/message-templates",
        json={
            "name": "만족도",
            "body": "{기수} {설문 링크} {제목}",
            "bootcamp_id": str(mine.bootcamp_id),
            "variables": [
                {"name": "설문 링크", "type": "URL", "input": "COHORT"},
                {"name": "제목", "input": "TASK"},
            ],
        },
        headers=admin,
    )
    template_id = template.json()["id"]
    body = _message(template_id=template_id, message_body=None)

    # 작업 공통 값이 없으면 422
    missing = await _post(client, admin, {**body, "targets": []})
    assert missing.json()["error"]["code"] == "message_value_required"
    body["message_values"] = {"제목": "11월"}
    # 대상 기수별 값이 없거나 유형이 틀리면 422
    no_value = await _post(client, admin, {**body, "targets": [{"cohort_id": str(mine.id)}]})
    assert no_value.json()["error"]["code"] == "message_value_required"
    wrong = await _post(
        client,
        admin,
        {**body, "targets": [{"cohort_id": str(mine.id), "values": {"설문 링크": "forms"}}]},
    )
    assert wrong.json()["error"]["code"] == "invalid_bot_task"
    # 템플릿 범위 밖 기수 409
    outside = await _post(
        client,
        admin,
        {**body, "targets": [{"cohort_id": str(other.id), "values": {"설문 링크": "https://a"}}]},
    )
    assert outside.json()["error"]["code"] == "target_out_of_template_scope"

    created = await _post(
        client,
        admin,
        {**body, "targets": [{"cohort_id": str(mine.id), "values": {"설문 링크": "https://a"}}]},
    )
    assert created.status_code == 201, created.text
    task = created.json()
    assert task["message_body"] == "{기수} {설문 링크} {제목}"  # 템플릿 본문 복사
    assert (task["template_bootcamp_id"], task["message_variables"][0]["type"]) == (
        str(mine.bootcamp_id),
        "URL",
    )
    assert task["targets"][0]["status"] == "IN_PROGRESS"
    assert task["targets"][0]["next_send_at"] == "2026-11-06T01:00:00Z"  # 금요일 10시

    # 템플릿을 지워도 작업은 그대로 (template_id만 null)
    await client.delete(f"{API}/message-templates/{template_id}", headers=admin)
    detail = (await client.get(f"{API}/bot-tasks/{task['id']}", headers=admin)).json()
    assert (detail["template_id"], detail["message_body"]) == (None, "{기수} {설문 링크} {제목}")


async def test_permissions_by_type_and_scope(
    client: AsyncClient, settings: Settings, admin: dict[str, str]
) -> None:
    mine, other = await create_cohort(), await create_cohort()
    staff = await _staff(settings, {READ, MANAGE}, cohort_ids=(mine.id,))
    # 역할부여 작업 정의는 전체만
    assert (await _post(client, staff, _role())).status_code == 403
    role = (await _post(client, admin, _role(targets=[{"cohort_id": str(other.id)}]))).json()
    # 메시지 작업: 대상 기수 전부가 범위 안이어야
    ok = await _post(client, staff, _message(targets=[{"cohort_id": str(mine.id)}]))
    assert ok.status_code == 201, ok.text
    both = _message(targets=[{"cohort_id": str(mine.id)}, {"cohort_id": str(other.id)}])
    assert (await _post(client, staff, both)).status_code == 403
    assert (await _post(client, staff, _message())).status_code == 403  # 대상 없으면 전체만
    theirs = (await _post(client, admin, _message(targets=[{"cohort_id": str(other.id)}]))).json()

    # 목록: 역할부여 작업 전부 + 범위 안 대상 기수가 있는 메시지 작업
    listed = (await client.get(f"{API}/bot-tasks", headers=staff)).json()
    assert {t["id"] for t in listed["items"]} == {role["id"], ok.json()["id"]}
    assert (await client.get(f"{API}/bot-tasks/{theirs['id']}", headers=staff)).status_code == 403
    # 역할부여 작업에 자기 기수를 대상으로 넣는 것은 된다 (그 기수의 manage)
    assert (
        await client.put(f"{API}/bot-tasks/{role['id']}/cohorts/{mine.id}", json={}, headers=staff)
    ).status_code == 200
    assert (
        await client.put(f"{API}/bot-tasks/{role['id']}/cohorts/{other.id}", json={}, headers=staff)
    ).status_code == 403
    reader = await _staff(settings, {READ}, cohort_ids=(mine.id,))
    assert (await _post(client, reader, _message())).status_code == 403
    nobody = await _staff(settings, {"discord.guild.read"}, all_data=True)
    assert (await client.get(f"{API}/bot-tasks", headers=nobody)).status_code == 403


async def test_once_in_past_and_stage_waiting(client: AsyncClient, admin: dict[str, str]) -> None:
    cohort = await create_cohort()
    once = _message(
        schedule_type="ONCE",
        cron_expression=None,
        send_stages=None,
        once_scheduled_at="2026-11-04T00:00:00Z",
        targets=[{"cohort_id": str(cohort.id)}],
    )
    past = await _post(client, admin, once)
    assert past.json()["error"]["code"] == "once_scheduled_in_past"
    # 모집/베이스캠프 단계에만 보내는 스케줄링 메시지는 진행 중 기수에서 종료
    later = await _post(
        client,
        admin,
        _message(send_stages=["RECRUITING"], targets=[{"cohort_id": str(cohort.id)}]),
    )
    assert later.json()["targets"][0]["status"] == "ENDED"
    await CohortModel.filter(id=cohort.id).update(
        start_date=datetime(2027, 1, 1).date(), end_date=datetime(2027, 6, 30).date()
    )
    detail = (await client.get(f"{API}/bot-tasks/{later.json()['id']}", headers=admin)).json()
    assert detail["targets"][0]["status"] == "IN_PROGRESS"  # 모집 시작일이 없으면 개강 전 = 모집


async def test_target_channel_must_be_text_channel(
    client: AsyncClient, admin: dict[str, str], discord: respx.MockRouter
) -> None:
    cohort = await create_cohort()
    no_guild = await _post(
        client, admin, _role(targets=[{"cohort_id": str(cohort.id), "channel_id": "70"}])
    )
    assert no_guild.json()["error"]["code"] == "invalid_target_channel"
    await CohortModel.filter(id=cohort.id).update(discord_guild_id="1")
    discord.get("/guilds/1/channels").respond(
        json=[{"id": "70", "name": "공지", "type": 0}, {"id": "71", "name": "음성", "type": 2}]
    )
    voice = await _post(
        client, admin, _role(targets=[{"cohort_id": str(cohort.id), "channel_id": "71"}])
    )
    assert voice.json()["error"]["code"] == "invalid_target_channel"
    ok = await _post(
        client, admin, _role(targets=[{"cohort_id": str(cohort.id), "channel_id": "70"}])
    )
    assert ok.status_code == 201, ok.text
    assert ok.json()["targets"][0]["target_channel_id"] == "70"


# ------------------------------------------------------------------ 서버 대상 작업 (DB-6b)
def _guild_task(**extra: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "name": "수료생 역할부여",
        "target_type": "ALUMNI",
        "guild_target": {"guild_id": "3"},
        **extra,
    }
    return _role(**values)


async def test_guild_task_create_update_delete(
    client: AsyncClient, settings: Settings, admin: dict[str, str], discord: respx.MockRouter
) -> None:
    await DiscordGuildModel.create(discord_guild_id="3", guild_type=DiscordGuildType.ALUMNI)
    discord.get("/guilds/3/channels").respond(json=[{"id": "70", "name": "결과", "type": 0}])

    # 연결 안 된 서버 404, 예전 취업지원 종류 422(G25), 메시지·대상 기수 422
    missing = await _post(client, admin, _guild_task(guild_target={"guild_id": "9"}))
    assert missing.json()["error"]["code"] == "guild_not_connected"
    internship = await _post(client, admin, _guild_task(target_type="INTERNSHIP"))
    assert internship.status_code == 422
    message = await _post(
        client, admin, {**_message(), "target_type": "ALUMNI", "guild_target": {"guild_id": "3"}}
    )
    assert message.json()["error"]["code"] == "invalid_bot_task"
    no_guild = await _post(client, admin, _role(target_type="ALUMNI"))
    assert no_guild.json()["error"]["code"] == "invalid_bot_task"
    cohort = await create_cohort()
    with_target = await _post(client, admin, _guild_task(targets=[{"cohort_id": str(cohort.id)}]))
    assert with_target.json()["error"]["code"] == "invalid_bot_task"

    created = await _post(
        client, admin, _guild_task(guild_target={"guild_id": "3", "channel_id": "70"})
    )
    assert created.status_code == 201, created.text
    task = created.json()
    assert (task["target_type"], task["targets"]) == ("ALUMNI", [])
    guild_target = task["guild_target"]
    assert (guild_target["guild_id"], guild_target["guild_type"]) == ("3", "ALUMNI")
    assert guild_target["target_channel_id"] == "70"
    assert guild_target["next_send_at"] == "2026-11-05T01:00:00Z"
    listed = (await client.get(f"{API}/bot-tasks", headers=admin)).json()["items"]
    assert listed[0]["guild_target"] == {"guild_id": "3", "guild_type": "ALUMNI", "is_active": True}
    assert listed[0]["next_run_at"] == "2026-11-05T01:00:00Z"

    path = f"{API}/bot-tasks/{task['id']}"
    off = await client.patch(
        f"{path}/guild-target", json={"is_active": False, "result_disabled": True}, headers=admin
    )
    assert off.status_code == 200, off.text
    target = off.json()["guild_target"]
    assert (target["is_active"], target["result_disabled"], target["target_channel_id"]) == (
        False,
        True,
        None,
    )
    assert target["next_send_at"] is None  # 꺼지면 다음 실행 없음
    listed = (await client.get(f"{API}/bot-tasks", headers=admin)).json()["items"]
    assert listed[0]["next_run_at"] is None  # 대상 서버가 꺼지면 목록의 다음 실행도 없음 (G28)
    bad_channel = await client.patch(
        f"{path}/guild-target", json={"result_disabled": False, "channel_id": "71"}, headers=admin
    )
    assert bad_channel.json()["error"]["code"] == "invalid_target_channel"
    # 기수 대상 지정·기수 작업에 대상 서버 수정은 422
    assert (
        await client.put(f"{path}/cohorts/{cohort.id}", json={}, headers=admin)
    ).status_code == 422
    role = (await _post(client, admin, _role())).json()
    assert (
        await client.patch(
            f"{API}/bot-tasks/{role['id']}/guild-target", json={"is_active": False}, headers=admin
        )
    ).status_code == 422

    # 서버 대상 작업은 데이터 범위 전체만 (목록에서도 빠진다)
    staff = await _staff(settings, {READ, MANAGE}, cohort_ids=(cohort.id,))
    assert (await client.get(path, headers=staff)).status_code == 403
    assert (await _post(client, staff, _guild_task())).status_code == 403
    staff_list = (await client.get(f"{API}/bot-tasks", headers=staff)).json()["items"]
    assert task["id"] not in {t["id"] for t in staff_list}
    # 작업이 있는 서버는 연결 해제 409 (DB-3), 작업을 지우면 해제된다
    unlink = await client.delete(f"{API}/guilds/3/connection", headers=admin)
    assert unlink.json()["error"]["code"] == "guild_in_use"
    assert (await client.delete(path, headers=admin)).status_code == 204
    assert (await client.delete(f"{API}/guilds/3/connection", headers=admin)).status_code == 204


async def test_list_next_run_search_and_kind_counts(
    app: FastAPI, client: AsyncClient, admin: dict[str, str]
) -> None:
    """목록 보완 (G28): 다음 실행·이름 검색·탭별 건수(종류·대상 필터만 뺌)."""
    cohort = await create_cohort()
    on = (
        await _post(
            client, admin, _role(name="개강 역할부여", targets=[{"cohort_id": str(cohort.id)}])
        )
    ).json()
    no_target = (await _post(client, admin, _role(name="빈 역할부여"))).json()
    off = (
        await _post(
            client,
            admin,
            _role(name="꺼진 역할부여", is_active=False, targets=[{"cohort_id": str(cohort.id)}]),
        )
    ).json()
    once = (
        await _post(
            client,
            admin,
            _role(
                name="지난 1회",
                schedule_type="ONCE",
                cron_expression=None,
                once_scheduled_at="2026-11-06T00:00:00Z",
                targets=[{"cohort_id": str(cohort.id)}],
            ),
        )
    ).json()
    await _post(client, admin, _message(name="주간 만족도"))

    page = (await client.get(f"{API}/bot-tasks", headers=admin)).json()
    runs = {i["id"]: i["next_run_at"] for i in page["items"]}
    assert runs[on["id"]] == "2026-11-05T01:00:00Z"  # 오늘 10시(서울)
    assert runs[no_target["id"]] is None  # 켜진 대상 없음
    assert runs[off["id"]] is None  # 꺼진 작업
    assert runs[once["id"]] == "2026-11-06T00:00:00Z"
    assert page["counts"] == {"ROLE_AUTOMATION": 4, "RESERVATION_MESSAGE": 1, "ALUMNI": 0}

    # 1회 시각이 지나면 없음
    app.state.clock = FixedClock(datetime(2026, 11, 7, 0, 0, tzinfo=UTC))
    later = (await client.get(f"{API}/bot-tasks", headers=admin)).json()["items"]
    assert {i["id"]: i["next_run_at"] for i in later}[once["id"]] is None

    # 종류 필터는 건수에 영향 없음, 검색·켜짐 필터는 건수에도 적용
    roles = (
        await client.get(
            f"{API}/bot-tasks", params={"task_type": "RESERVATION_MESSAGE"}, headers=admin
        )
    ).json()
    assert [i["name"] for i in roles["items"]] == ["주간 만족도"]
    assert roles["counts"] == page["counts"]
    found = (
        await client.get(
            f"{API}/bot-tasks", params={"q": "역할부여", "is_active": True}, headers=admin
        )
    ).json()
    assert sorted(i["name"] for i in found["items"]) == ["개강 역할부여", "빈 역할부여"]
    assert found["counts"] == {"ROLE_AUTOMATION": 2, "RESERVATION_MESSAGE": 0, "ALUMNI": 0}
