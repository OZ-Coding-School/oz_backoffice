"""봇 작업 실행 이력·수동 실행·취소 API (DB-7a, decisions G3·G9·G15)."""

import uuid
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from app.contexts.discord.domain.enums import (
    BotTaskExecutionBy,
    BotTaskType,
    DiscordGuildType,
    ExecutionFailureReason,
    ExecutionStatus,
)
from app.contexts.discord.infrastructure.models import (
    DiscordBotExecutionModel,
    DiscordGuildModel,
    DiscordTaskTargetModel,
)
from app.core.config import Settings
from tests.api.test_discord_bot_tasks import _message, _post, _role, fixed_clock
from tests.api.test_discord_guilds import _staff, admin
from tests.factories.academy import create_cohort

pytestmark = pytest.mark.api

__all__ = ["admin", "fixed_clock"]

API = "/api/v1/admin/discord"
READ, MANAGE = "discord.task.read", "discord.task.manage"


class FakeDispatcher:
    def __init__(self) -> None:
        self.sent: list[uuid.UUID] = []
        self.fail = False

    async def dispatch(self, execution_id: uuid.UUID) -> None:
        if self.fail:
            raise ConnectionError("redis down")
        self.sent.append(execution_id)


@pytest.fixture
def dispatcher(app: FastAPI) -> FakeDispatcher:
    fake = FakeDispatcher()
    app.state.discord_execution_dispatcher = fake
    app.state.discord_runnable = frozenset(
        {
            (BotTaskType.RESERVATION_MESSAGE, DiscordGuildType.COHORT),
            (BotTaskType.ROLE_AUTOMATION, DiscordGuildType.COHORT),
            (BotTaskType.ROLE_AUTOMATION, DiscordGuildType.ALUMNI),
        }
    )
    return fake


async def _task(client: AsyncClient, headers: dict[str, str], body: dict[str, Any]) -> Any:
    response = await _post(client, headers, body)
    assert response.status_code == 201, response.text
    return response.json()


async def test_manual_message_run_and_cancel(
    client: AsyncClient, admin: dict[str, str], dispatcher: FakeDispatcher
) -> None:
    cohort = await create_cohort(code="AH", cohort_number=3)
    task = await _task(client, admin, _message(targets=[{"cohort_id": str(cohort.id)}]))
    path = f"{API}/bot-tasks/{task['id']}/cohorts/{cohort.id}/executions"

    option = await client.post(path, json={"dry_run": True}, headers=admin)
    assert option.json()["error"]["code"] == "option_not_supported"
    run = await client.post(path, json={}, headers=admin)
    assert run.status_code == 202, run.text
    body = run.json()
    assert (body["status"], body["execution_by"], body["message_body"]) == (
        "PENDING",
        "USER",
        "3기 만족도 조사입니다.",  # 요청 시각에 치환해 저장
    )
    assert body["executed_by"]["name"]
    assert body["cohort"]["cohort_number"] == 3
    assert dispatcher.sent == [uuid.UUID(body["id"])]
    again = await client.post(path, json={}, headers=admin)
    assert again.json()["error"]["code"] == "execution_in_progress"

    cancel = await client.post(f"{API}/executions/{body['id']}/cancel", headers=admin)
    assert cancel.json()["status"] == "CANCELED"
    twice = await client.post(f"{API}/executions/{body['id']}/cancel", headers=admin)
    assert twice.json()["error"]["code"] == "execution_not_cancelable"
    assert (await client.post(path, json={}, headers=admin)).status_code == 202  # 취소 뒤 다시


async def test_unsupported_too_long_and_queue_failure(
    client: AsyncClient, app: FastAPI, admin: dict[str, str], dispatcher: FakeDispatcher
) -> None:
    cohort = await create_cohort()
    long_body = "가" * 1995 + "{과정명}"  # 저장은 되지만 치환하면 2000자를 넘는다
    task = await _task(
        client, admin, _message(message_body=long_body, targets=[{"cohort_id": str(cohort.id)}])
    )
    path = f"{API}/bot-tasks/{task['id']}/cohorts/{cohort.id}/executions"
    too_long = await client.post(path, json={}, headers=admin)
    assert too_long.json()["error"]["code"] == "message_too_long"
    assert await DiscordBotExecutionModel.all().count() == 0  # 이력을 만들지 않는다

    role = await _task(client, admin, _role(targets=[{"cohort_id": str(cohort.id)}]))
    role_path = f"{API}/bot-tasks/{role['id']}/cohorts/{cohort.id}/executions"
    dispatcher.fail = True
    failed = await client.post(role_path, json={"dry_run": True}, headers=admin)
    assert failed.json()["error"]["code"] == "execution_queue_unavailable"
    row = await DiscordBotExecutionModel.get(bot_task_id=role["id"])
    assert (row.status, row.failure_reason, row.dry_run) == (
        ExecutionStatus.FAILED,
        "QUEUE_PUBLISH_FAILED",
        True,
    )
    app.state.discord_runnable = frozenset()  # 실행기가 없는 작업 종류
    dispatcher.fail = False
    unsupported = await client.post(role_path, json={}, headers=admin)
    assert unsupported.json()["error"]["code"] == "task_type_not_supported"
    other = await create_cohort()
    missing = await client.post(
        f"{API}/bot-tasks/{role['id']}/cohorts/{other.id}/executions", json={}, headers=admin
    )
    assert missing.status_code == 404


async def test_guild_run_is_global_only(
    client: AsyncClient, settings: Settings, admin: dict[str, str], dispatcher: FakeDispatcher
) -> None:
    await DiscordGuildModel.create(discord_guild_id="3", guild_type=DiscordGuildType.ALUMNI)
    task = await _task(client, admin, _role(target_type="ALUMNI", guild_target={"guild_id": "3"}))
    path = f"{API}/bot-tasks/{task['id']}/executions"
    cohort = await create_cohort()
    staff = await _staff(settings, {READ, MANAGE}, cohort_ids=(cohort.id,))
    assert (await client.post(path, json={}, headers=staff)).status_code == 403
    run = await client.post(path, json={"notify_nickname": True}, headers=admin)
    assert run.status_code == 202, run.text
    assert (run.json()["guild_id"], run.json()["cohort"], run.json()["notify_nickname"]) == (
        "3",
        None,
        True,
    )
    detail = await client.get(f"{API}/executions/{run.json()['id']}", headers=staff)
    assert detail.status_code == 403
    cohort_task = await _task(client, admin, _role(targets=[{"cohort_id": str(cohort.id)}]))
    wrong = await client.post(
        f"{API}/bot-tasks/{cohort_task['id']}/executions", json={}, headers=admin
    )
    assert wrong.json()["error"]["code"] == "invalid_bot_task"


async def test_list_filters_counts_and_scope(
    client: AsyncClient, settings: Settings, admin: dict[str, str]
) -> None:
    mine, other = await create_cohort(), await create_cohort()
    task = await _task(
        client,
        admin,
        _role(targets=[{"cohort_id": str(mine.id)}, {"cohort_id": str(other.id)}]),
    )
    targets = {t["cohort"]["id"]: t["id"] for t in task["targets"]}

    async def execution(cohort_id: uuid.UUID, **fields: Any) -> DiscordBotExecutionModel:
        return await DiscordBotExecutionModel.create(
            bot_task_id=task["id"],
            target=await DiscordTaskTargetModel.get(id=targets[str(cohort_id)]),
            cohort_id=cohort_id,
            **fields,
        )

    await execution(
        mine.id, status=ExecutionStatus.COMPLETED, result={"granted": 3, "members": ["a"]}
    )
    await execution(
        mine.id,
        status=ExecutionStatus.FAILED,
        failure_reason=ExecutionFailureReason.BOT_NOT_IN_GUILD.value,
    )
    await execution(other.id, execution_by=BotTaskExecutionBy.USER)

    listed = (await client.get(f"{API}/executions", headers=admin)).json()
    assert listed["total"] == 3
    completed = next(i for i in listed["items"] if i["status"] == "COMPLETED")
    assert completed["result"] == {"granted": 3}  # 목록은 실패 멤버 목록을 뺀다
    detail = (await client.get(f"{API}/executions/{completed['id']}", headers=admin)).json()
    assert detail["result"]["members"] == ["a"]
    guild_failures = await client.get(
        f"{API}/executions", params={"failure_category": "GUILD"}, headers=admin
    )
    assert [i["failure_reason"] for i in guild_failures.json()["items"]] == ["BOT_NOT_IN_GUILD"]
    assert guild_failures.json()["items"][0]["failure_category"] == "GUILD"
    manual = await client.get(f"{API}/executions", params={"execution_by": "USER"}, headers=admin)
    assert manual.json()["total"] == 1
    counts = (await client.get(f"{API}/executions/status-counts", headers=admin)).json()
    assert counts == {
        "total": 3,
        "pending": 1,
        "in_progress": 0,
        "completed": 1,
        "failed": 1,
        "canceled": 0,
    }
    today = await client.get(
        f"{API}/executions",
        params={"created_from": "2000-01-01", "created_to": "2000-01-02"},
        headers=admin,
    )
    assert today.json()["total"] == 0

    # 기수 담당 직원은 자기 기수 실행만 (건수도)
    staff = await _staff(settings, {READ}, cohort_ids=(mine.id,))
    mine_only = (await client.get(f"{API}/executions", headers=staff)).json()
    assert {i["cohort"]["id"] for i in mine_only["items"]} == {str(mine.id)}
    staff_counts = (await client.get(f"{API}/executions/status-counts", headers=staff)).json()
    assert staff_counts["total"] == 2
    nobody = await _staff(settings, {"discord.guild.read"}, all_data=True)
    assert (await client.get(f"{API}/executions", headers=nobody)).status_code == 403
    assert (await client.get(f"{API}/executions/{uuid.uuid4()}", headers=admin)).status_code == 404


async def test_send_immediately(
    client: AsyncClient, admin: dict[str, str], dispatcher: FakeDispatcher
) -> None:
    """G14: 1회 예약 메시지는 등록과 함께 켜진 대상 기수마다 실행을 만들어 보낸다."""
    a, b, c = await create_cohort(), await create_cohort(), await create_cohort()
    once = _message(
        schedule_type="ONCE",
        cron_expression=None,
        send_stages=None,
        send_immediately=True,
        targets=[
            {"cohort_id": str(a.id)},
            {"cohort_id": str(b.id)},
            {"cohort_id": str(c.id), "is_active": False},
        ],
    )
    created = await _post(client, admin, once)
    assert created.status_code == 201, created.text
    task = created.json()
    assert task["once_scheduled_at"] == "2026-11-05T00:00:00Z"  # 등록 시각
    assert {e["cohort_id"] for e in task["executions"]} == {str(a.id), str(b.id)}  # 꺼진 기수 제외
    assert {e["status"] for e in task["executions"]} == {"PENDING"}
    assert len(dispatcher.sent) == 2
    rows = await DiscordBotExecutionModel.filter(bot_task_id=task["id"])
    assert {r.execution_by for r in rows} == {BotTaskExecutionBy.USER}
    assert {r.scheduled_at.isoformat() for r in rows if r.scheduled_at} == {
        "2026-11-05T00:00:00+00:00"
    }

    # 반복 작업·대상 없음은 422, 보낼 수 없는 본문이면 등록하지 않는다
    cron = await _post(
        client, admin, _message(send_immediately=True, targets=[{"cohort_id": str(a.id)}])
    )
    assert cron.json()["error"]["code"] == "invalid_bot_task"
    empty = await _post(client, admin, {**once, "targets": []})
    assert empty.json()["error"]["code"] == "invalid_bot_task"
    too_long = await _post(
        client,
        admin,
        {**once, "message_body": "가" * 1995 + "{과정명}", "targets": [{"cohort_id": str(a.id)}]},
    )
    assert too_long.json()["error"]["code"] == "message_not_sendable"
