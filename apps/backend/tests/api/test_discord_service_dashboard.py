"""디스코드 대시보드 — 서비스 운영 탭 API (DB-10c, decisions G19·G20)."""

from collections.abc import Iterator
from datetime import datetime, timedelta
from typing import Any

import pytest
import respx
from fastapi import FastAPI
from httpx import AsyncClient

from app.contexts.discord.domain.enums import DiscordGuildType, ExecutionStatus
from app.contexts.discord.infrastructure.models import (
    DiscordBotExecutionModel,
    DiscordGuildModel,
    DiscordTaskTargetModel,
)
from app.contexts.discord.presentation.dashboard_router import get_task_queue_probe
from app.core.config import Settings
from tests.api.test_discord_bot_tasks import NOW, _post, _role, fixed_clock
from tests.api.test_discord_guilds import _staff, admin, discord
from tests.factories.academy import create_cohort

pytestmark = pytest.mark.api

__all__ = ["admin", "discord", "fixed_clock"]

SERVICE = "/api/v1/admin/discord/dashboard/service"


class FakeQueue:
    def __init__(self) -> None:
        self.size = 3
        self.broken = False

    async def length(self) -> int:
        if self.broken:
            raise ConnectionError("redis down")
        return self.size


@pytest.fixture
def queue(app: FastAPI) -> Iterator[FakeQueue]:
    fake = FakeQueue()
    app.dependency_overrides[get_task_queue_probe] = lambda: fake
    yield fake
    app.dependency_overrides.pop(get_task_queue_probe)


async def _created(body: dict[str, Any], client: AsyncClient, admin: dict[str, str]) -> Any:
    response = await _post(client, admin, body)
    assert response.status_code == 201, response.text
    return response.json()


async def _execution(at: datetime, **fields: Any) -> DiscordBotExecutionModel:
    row = await DiscordBotExecutionModel.create(**fields)
    await DiscordBotExecutionModel.filter(id=row.id).update(created_at=at)
    return row


async def test_service_status(
    client: AsyncClient, settings: Settings, admin: dict[str, str], queue: FakeQueue
) -> None:
    body = (await client.get(f"{SERVICE}/status", headers=admin)).json()
    assert body["queue"] == {"status": "OK", "length": 3, "oldest_waiting_at": None}
    database = body["database"]
    assert database["status"] == "OK"
    assert isinstance(database["latency_ms"], int)
    assert "migration_version" in database  # 테스트 DB는 aerich 이력을 남기지 않는다

    cohort = await create_cohort()
    task = await _created(_role(targets=[{"cohort_id": str(cohort.id)}]), client, admin)
    target = await DiscordTaskTargetModel.get(id=task["targets"][0]["id"])
    await _execution(
        NOW - timedelta(minutes=11), bot_task_id=task["id"], target=target, cohort_id=cohort.id
    )
    late = (await client.get(f"{SERVICE}/status", headers=admin)).json()["queue"]
    assert late["status"] == "WARN"  # 10분 넘게 기다린 실행
    assert late["oldest_waiting_at"] == "2026-11-04T23:49:00Z"

    queue.broken = True  # 대기열을 확인하지 못해도 DB는 돌려준다
    broken = (await client.get(f"{SERVICE}/status", headers=admin)).json()
    assert broken["queue"] == {"status": "ERROR", "length": None, "oldest_waiting_at": None}
    assert broken["database"]["status"] == "OK"

    staff = await _staff(settings, {"discord.task.read", "discord.guild.read"}, all_data=True)
    denied = await client.get(f"{SERVICE}/status", headers=staff)
    assert denied.json()["error"]["code"] == "super_admin_only"


async def test_execution_stats_and_errors(
    client: AsyncClient,
    settings: Settings,
    admin: dict[str, str],
    discord: respx.MockRouter,
    queue: FakeQueue,
) -> None:
    cohort = await create_cohort()
    cohort_task = await _created(_role(targets=[{"cohort_id": str(cohort.id)}]), client, admin)
    target = await DiscordTaskTargetModel.get(id=cohort_task["targets"][0]["id"])
    await DiscordGuildModel.create(discord_guild_id="3", guild_type=DiscordGuildType.ALUMNI)
    guild_task = await _created(
        _role(name="수료생", target_type="ALUMNI", guild_target={"guild_id": "3"}), client, admin
    )
    started = NOW - timedelta(hours=1)
    await _execution(
        started,
        bot_task_id=cohort_task["id"],
        target=target,
        cohort_id=cohort.id,
        status=ExecutionStatus.COMPLETED,
        started_at=started,
        finished_at=started + timedelta(seconds=30),
        attempt=2,
    )
    timeout = await _execution(
        started + timedelta(minutes=5),
        bot_task_id=cohort_task["id"],
        target=target,
        cohort_id=cohort.id,
        status=ExecutionStatus.FAILED,
        failure_reason="TIMEOUT_NO_REPORT",
        started_at=started,
        finished_at=started + timedelta(seconds=90),
    )
    unknown = await _execution(
        started + timedelta(minutes=10), bot_task_id=guild_task["id"], status=ExecutionStatus.FAILED
    )
    await _execution(
        NOW - timedelta(days=10),  # 기간 밖
        bot_task_id=guild_task["id"],
        status=ExecutionStatus.FAILED,
        failure_reason="EXPIRED_UNCLAIMED",
    )

    stats = (
        await client.get(f"{SERVICE}/execution-stats", params={"days": 7}, headers=admin)
    ).json()
    assert stats["period"] == {"start": "2026-10-30", "end": "2026-11-05"}
    totals = stats["totals"]
    assert (totals["total"], totals["completed"], totals["failed"], totals["timed_out"]) == (
        3,
        1,
        2,
        1,
    )
    assert (totals["retried"], totals["avg_seconds"], totals["max_seconds"]) == (1, 60, 90)
    assert totals["by_reason"] == {"TIMEOUT_NO_REPORT": 1, "UNKNOWN": 1}
    assert totals["by_category"] == {"TIMEOUT": 1, "UNKNOWN": 1}
    assert len(stats["daily"]) == 7
    assert stats["daily"][-1]["total"] == 3
    cohort_row, guild_row = stats["rows"]
    assert (cohort_row["target"], cohort_row["task_count"], cohort_row["total"]) == (
        "COHORT",
        1,
        2,
    )
    assert (guild_row["target"], guild_row["task_count"], guild_row["failed"]) == ("GUILD", 1, 1)

    errors = (await client.get(f"{SERVICE}/errors", headers=admin)).json()
    assert errors["count"] == 2
    assert errors["by_category"] == {"TIMEOUT": 1, "UNKNOWN": 1}
    assert [i["id"] for i in errors["items"]] == [str(unknown.id), str(timeout.id)]
    assert errors["items"][0]["guild_id"] == "3"
    wide = await client.get(f"{SERVICE}/errors", params={"days": 30, "limit": 1}, headers=admin)
    assert (wide.json()["count"], len(wide.json()["items"])) == (3, 1)
    too_many = await client.get(f"{SERVICE}/errors", params={"limit": 51}, headers=admin)
    assert too_many.status_code == 422
    staff = await _staff(settings, {"discord.task.read"}, all_data=True)
    assert (await client.get(f"{SERVICE}/errors", headers=staff)).status_code == 403
