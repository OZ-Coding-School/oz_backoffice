"""디스코드 대시보드 — 과정 운영 탭 API (DB-10a, decisions G19)."""

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient

from app.contexts.academy.domain.entities import Cohort
from app.contexts.academy.infrastructure.models import CohortModel
from app.contexts.discord.domain.enums import ExecutionStatus
from app.contexts.discord.infrastructure.models import (
    DiscordBotExecutionModel,
    DiscordTaskTargetModel,
)
from app.core.config import Settings
from tests.api.test_discord_bot_tasks import NOW, _message, _post, _role, fixed_clock
from tests.api.test_discord_guilds import _staff, admin
from tests.factories.academy import create_cohort

pytestmark = pytest.mark.api

__all__ = ["admin", "fixed_clock"]

API = "/api/v1/admin/discord"
DASH = f"{API}/dashboard"
GUILD_READ, TASK_READ = "discord.guild.read", "discord.task.read"


async def _task(client: AsyncClient, headers: dict[str, str], body: dict[str, Any]) -> Any:
    created = await _post(client, headers, body)
    assert created.status_code == 201, created.text
    return created.json()


async def _run(
    task: dict[str, Any], cohort: Cohort, at: datetime, status: ExecutionStatus, **result: int
) -> DiscordBotExecutionModel:
    target = next(t for t in task["targets"] if t["cohort"]["id"] == str(cohort.id))
    row = await DiscordBotExecutionModel.create(
        bot_task_id=task["id"],
        target=await DiscordTaskTargetModel.get(id=target["id"]),
        cohort_id=cohort.id,
        status=status,
        result=result,
    )
    await DiscordBotExecutionModel.filter(id=row.id).update(created_at=at)
    return row


async def _schedule(cohort: Cohort, **fields: Any) -> None:
    await CohortModel.filter(id=cohort.id).update(**fields)


async def test_summary_sections_by_permission(
    client: AsyncClient, settings: Settings, admin: dict[str, str]
) -> None:
    # NOW = 서울 11/5 9시. 기본 기수는 11/1 개강(역할부여 과정-기수 기간)
    mine, other, ended = await create_cohort(), await create_cohort(), await create_cohort()
    await _schedule(other, discord_guild_id="900")
    await _schedule(ended, start_date=date(2026, 5, 1), end_date=date(2026, 10, 31))
    role = await _task(
        client, admin, _role(targets=[{"cohort_id": str(mine.id)}, {"cohort_id": str(other.id)}])
    )
    await _task(client, admin, _message(targets=[{"cohort_id": str(mine.id)}]))
    await _run(role, mine, NOW - timedelta(hours=3), ExecutionStatus.COMPLETED, unmatched_count=1)
    await _run(role, mine, NOW - timedelta(hours=1), ExecutionStatus.COMPLETED, unmatched_count=3)
    failed = await _run(role, other, NOW - timedelta(hours=2), ExecutionStatus.FAILED)

    body = (await client.get(f"{DASH}/summary", headers=admin)).json()
    assert body["cohorts"] == {"total": 2, "preparing": 0, "recruiting": 0, "in_progress": 2}
    assert [c["id"] for c in body["unlinked_cohorts"]] == [str(mine.id)]
    assert body["unlinked_cohorts"][0]["stage"] == "IN_PROGRESS"
    assert body["today_executions"]["total"] == 3
    assert body["failed_executions"]["count"] == 1
    assert body["failed_executions"]["recent"][0]["id"] == str(failed.id)
    [unmatched] = body["unmatched"]
    assert (unmatched["cohort"]["id"], unmatched["unmatched_count"]) == (str(mine.id), 3)
    assert unmatched["phase"] == "COURSE"
    nxt = body["messages"]["next"]
    assert nxt["send_at"] == "2026-11-06T01:00:00Z"  # 금요일 10시(서울)
    assert nxt["cohort"]["id"] == str(mine.id)

    # 서버 조회만, 담당 기수만: 실행·메시지 섹션은 null
    guild_only = await _staff(settings, {GUILD_READ}, cohort_ids=(mine.id,))
    scoped = (await client.get(f"{DASH}/summary", headers=guild_only)).json()
    assert scoped["cohorts"]["total"] == 1
    assert scoped["today_executions"] is None
    assert scoped["messages"] is None
    # 작업 조회만, 다른 기수 담당: 그 기수 실행만 센다
    task_other = await _staff(settings, {TASK_READ}, cohort_ids=(other.id,))
    other_view = (await client.get(f"{DASH}/summary", headers=task_other)).json()
    assert other_view["cohorts"] is None
    assert other_view["today_executions"]["total"] == 1
    assert other_view["unmatched"] == []
    assert other_view["messages"] == {"next": None}
    # 디스코드 조회 권한 하나만 있어도 열린다 (섹션은 모두 null)
    templates = await _staff(settings, {"discord.message_template.read"}, all_data=True)
    empty = (await client.get(f"{DASH}/summary", headers=templates)).json()
    assert empty["cohorts"] is None
    assert empty["failed_executions"] is None
    nobody = await _staff(settings, {"member.user.read"}, all_data=True)
    assert (await client.get(f"{DASH}/summary", headers=nobody)).status_code == 403
    assert (await client.get(f"{DASH}/summary")).status_code == 401


async def test_role_automation_stats_views(
    client: AsyncClient, settings: Settings, admin: dict[str, str]
) -> None:
    mine, other = await create_cohort(), await create_cohort()
    await _schedule(mine, recruitment_start_date=date(2026, 10, 20))
    role = await _task(
        client, admin, _role(targets=[{"cohort_id": str(mine.id)}, {"cohort_id": str(other.id)}])
    )
    seoul_noon = datetime(2026, 10, 25, 3, tzinfo=UTC)
    await _run(role, mine, seoul_noon, ExecutionStatus.COMPLETED, granted_count=5)
    await _run(
        role,
        mine,
        seoul_noon + timedelta(days=8),  # 11/2
        ExecutionStatus.COMPLETED,
        granted_count=2,
        target_count=10,
        matched_count=9,
        unmatched_count=1,
    )
    await _run(role, mine, NOW - timedelta(hours=1), ExecutionStatus.FAILED)
    await _run(role, other, NOW - timedelta(hours=1), ExecutionStatus.COMPLETED, granted_count=4)
    dry = await _run(role, other, NOW, ExecutionStatus.COMPLETED, granted_count=100)
    await DiscordBotExecutionModel.filter(id=dry.id).update(dry_run=True)

    everything = (await client.get(f"{DASH}/role-automation-stats", headers=admin)).json()
    assert everything["view"] == "ALL"
    assert (everything["period_start"], everything["period_end"]) == ("2026-10-07", "2026-11-05")
    assert len(everything["daily"]) == 30
    totals = everything["totals"]
    assert (totals["executions"], totals["granted"], totals["failed_executions"]) == (4, 11, 1)
    assert (totals["cohort_count"], totals["active_cohort_count"]) == (2, 2)
    assert len(everything["bootcamp_rows"]) == 2
    assert {c["cohort"]["id"] for c in everything["active_cohorts"]} == {
        str(mine.id),
        str(other.id),
    }

    bootcamp = (
        await client.get(
            f"{DASH}/role-automation-stats/bootcamps/{mine.bootcamp_id}",
            params={"days": 7},
            headers=admin,
        )
    ).json()
    assert bootcamp["bootcamp"]["id"] == str(mine.bootcamp_id)
    [row] = bootcamp["cohort_rows"]
    assert (row["phase"], row["period_end"], row["executions"]) == ("COURSE", "2026-11-14", 2)
    assert (row["target_count"], row["unmatched_count"]) == (10, 1)

    cohort = (
        await client.get(f"{DASH}/role-automation-stats/cohorts/{mine.id}", headers=admin)
    ).json()
    assert (cohort["period_start"], cohort["period_end"]) == ("2026-10-20", "2026-11-14")
    basecamp, course = cohort["phase_rows"]
    assert (basecamp["phase"], basecamp["state"], basecamp["granted"]) == ("BASECAMP", "ENDED", 5)
    assert (course["phase"], course["state"], course["executions"]) == ("COURSE", "ACTIVE", 2)
    assert len(cohort["daily"]) == 17  # 10/20 ~ 오늘(11/5)

    staff = await _staff(settings, {TASK_READ}, cohort_ids=(other.id,))
    scoped = (await client.get(f"{DASH}/role-automation-stats", headers=staff)).json()
    assert scoped["totals"]["executions"] == 1
    assert [c["cohort"]["id"] for c in scoped["active_cohorts"]] == [str(other.id)]
    denied = await client.get(f"{DASH}/role-automation-stats/cohorts/{mine.id}", headers=staff)
    assert denied.status_code == 403
    guild_only = await _staff(settings, {GUILD_READ}, all_data=True)
    assert (
        await client.get(f"{DASH}/role-automation-stats", headers=guild_only)
    ).status_code == 403
    missing = await client.get(
        f"{DASH}/role-automation-stats/bootcamps/{uuid.uuid4()}", headers=admin
    )
    assert missing.json()["error"]["code"] == "bootcamp_not_found"
    missing = await client.get(
        f"{DASH}/role-automation-stats/cohorts/{uuid.uuid4()}", headers=admin
    )
    assert missing.json()["error"]["code"] == "cohort_not_found"
    too_long = await client.get(f"{DASH}/role-automation-stats", params={"days": 91}, headers=admin)
    assert too_long.status_code == 422


async def test_upcoming(client: AsyncClient, settings: Settings, admin: dict[str, str]) -> None:
    running, soon = await create_cohort(), await create_cohort()
    # 11/3부터 모집(베이스캠프), 11/10 개강
    await _schedule(
        soon,
        recruitment_start_date=date(2026, 11, 3),
        start_date=date(2026, 11, 10),
        end_date=date(2027, 5, 31),
    )
    await _task(
        client,
        admin,
        _role(targets=[{"cohort_id": str(running.id)}, {"cohort_id": str(soon.id)}]),
    )
    await _task(client, admin, _message(targets=[{"cohort_id": str(running.id)}]))

    body = (await client.get(f"{DASH}/upcoming", headers=admin)).json()
    assert (body["today"], body["until"]) == ("2026-11-05", "2026-11-12")
    rows = [(a["kind"], a["date"], a["cohort"]["id"], a["phase"]) for a in body["automations"]]
    assert rows == [
        ("ROLE_AUTOMATION", "2026-11-05", str(running.id), "COURSE"),
        ("ROLE_AUTOMATION", "2026-11-05", str(soon.id), "BASECAMP"),
        ("MESSAGE", "2026-11-06", str(running.id), None),
        ("ROLE_PHASE_SWITCH", "2026-11-10", str(soon.id), "COURSE"),
    ]
    assert body["automations"][0]["at"] == "2026-11-05T01:00:00Z"  # 오늘 10시(서울)
    assert body["automations"][2]["task"]["task_type"] == "RESERVATION_MESSAGE"
    assert [(e["kind"], e["date"]) for e in body["cohort_events"]] == [("START", "2026-11-10")]

    task_only = await _staff(settings, {TASK_READ}, cohort_ids=(soon.id,))
    scoped = (await client.get(f"{DASH}/upcoming", params={"days": 3}, headers=task_only)).json()
    assert body["until"] != scoped["until"]
    assert {a["cohort"]["id"] for a in scoped["automations"]} == {str(soon.id)}
    assert scoped["cohort_events"] is None
