"""디스코드 대시보드 — 수료생·취업지원 탭 API (DB-10b, decisions G9·G11·G19)."""

from datetime import datetime, timedelta
from typing import Any

import pytest
import respx
from httpx import AsyncClient

from app.contexts.academy.infrastructure.models import BootcampModel
from app.contexts.discord.domain.enums import DiscordGuildType, ExecutionStatus
from app.contexts.discord.infrastructure.models import DiscordBotExecutionModel, DiscordGuildModel
from app.core.config import Settings
from tests.api.test_discord_bot_tasks import NOW, _post, _role, fixed_clock
from tests.api.test_discord_guilds import _bot_guilds, _guild, _staff, admin, discord
from tests.factories.academy import create_cohort

pytestmark = pytest.mark.api

__all__ = ["admin", "discord", "fixed_clock"]

ALUMNI = "/api/v1/admin/discord/dashboard/alumni"


async def _alumni_task(client: AsyncClient, admin: dict[str, str], guild_id: str) -> Any:
    body = _role(name="수료생 역할부여", target_type="ALUMNI", guild_target={"guild_id": guild_id})
    created = await _post(client, admin, body)
    assert created.status_code == 201, created.text
    return created.json()


async def _run(
    task: dict[str, Any], at: datetime, status: ExecutionStatus, **result: Any
) -> DiscordBotExecutionModel:
    row = await DiscordBotExecutionModel.create(
        bot_task_id=task["id"], status=status, result=result
    )
    await DiscordBotExecutionModel.filter(id=row.id).update(created_at=at)
    return row


async def test_alumni_dashboard(
    client: AsyncClient, settings: Settings, admin: dict[str, str], discord: respx.MockRouter
) -> None:
    cohort = await create_cohort(code="AH")
    await DiscordGuildModel.create(discord_guild_id="3", guild_type=DiscordGuildType.ALUMNI)
    await DiscordGuildModel.create(discord_guild_id="5", guild_type=DiscordGuildType.ALUMNI)
    await DiscordGuildModel.create(discord_guild_id="4", guild_type=DiscordGuildType.INTERNSHIP)
    _bot_guilds(discord, _guild("3", "수료생"), _guild("4", "취업지원"))  # 봇은 5에 없다
    task = await _alumni_task(client, admin, "3")
    counted = await _run(
        task,
        NOW - timedelta(hours=2),
        ExecutionStatus.COMPLETED,
        granted_count=4,
        unmatched_count=2,
        role_counts={"graduate": 10, "in_progress": 3, "finished": 2, "waiting": 1},
        course_counts=[
            {"course_code": "ZZ", "graduate": 1, "in_progress": 0, "finished": 0},
            {"course_code": "AH", "graduate": 9, "in_progress": 3, "finished": 2},
        ],
    )
    failed = await _run(task, NOW - timedelta(hours=1), ExecutionStatus.FAILED)
    dry = await _run(task, NOW, ExecutionStatus.COMPLETED, granted_count=99, role_counts={})
    await DiscordBotExecutionModel.filter(id=dry.id).update(dry_run=True)

    summary = (await client.get(f"{ALUMNI}/summary", headers=admin)).json()
    alumni = summary["alumni"]
    first, second = alumni["guilds"]
    assert (first["guild_id"], first["name"], first["bot_in_guild"]) == ("3", "수료생", True)
    assert first["task"]["next_run_at"] == "2026-11-05T01:00:00Z"  # 오늘 10시(서울)
    assert (second["guild_id"], second["bot_in_guild"], second["task"]) == ("5", False, None)
    assert alumni["inactive"] == [{"guild_id": "5", "reason": "BOT_MISSING"}]
    assert alumni["next_run"]["guild_id"] == "3"
    assert alumni["today_executions"]["total"] == 3
    assert alumni["failed_executions"]["count"] == 1
    recent = alumni["failed_executions"]["recent"][0]
    assert (recent["id"], recent["guild_id"]) == (str(failed.id), "3")
    [issue] = alumni["member_issues"]
    assert (issue["guild_id"], issue["unmatched_count"], issue["grant_failed_count"]) == ("3", 2, 0)
    assert summary["internship"] == {
        "guilds": [
            {
                "guild_id": "4",
                "name": "취업지원",
                "member_count": 30,
                "presence_count": 5,
                "bot_in_guild": True,
            }
        ]
    }

    status = (await client.get(f"{ALUMNI}/status", headers=admin)).json()["guilds"]
    reported, empty = status
    assert reported["execution_id"] == str(counted.id)  # dry run은 건너뛴다
    assert reported["role_counts"] == {
        "graduate": 10,
        "in_progress": 3,
        "finished": 2,
        "waiting": 1,
    }
    assert [(c["course_code"], c["course_name"]) for c in reported["course_counts"]] == [
        ("AH", (await BootcampModel.get(id=cohort.bootcamp_id)).name),
        ("ZZ", None),
    ]
    assert (empty["guild_id"], empty["role_counts"], empty["course_counts"]) == ("5", None, None)

    stats = (
        await client.get(f"{ALUMNI}/role-change-stats", params={"days": 7}, headers=admin)
    ).json()
    assert stats["period"] == {"start": "2026-10-30", "end": "2026-11-05"}
    assert stats["totals"] == {"runs": 2, "changed": 4, "failed_runs": 1, "unmatched_latest": 2}
    assert len(stats["daily"]) == 7
    assert stats["daily"][-1] == {
        "date": "2026-11-05",
        "runs": 2,
        "changed": 4,
        "failed": True,
        "unmatched": 2,
    }

    # 수료생 서버는 데이터 범위 전체만: 담당 기수만 있으면 섹션이 null
    scoped = await _staff(settings, {"discord.guild.read"}, cohort_ids=(cohort.id,))
    hidden = (await client.get(f"{ALUMNI}/summary", headers=scoped)).json()
    assert (hidden["alumni"], hidden["internship"]) == (None, None)
    assert (await client.get(f"{ALUMNI}/status", headers=scoped)).json() == {"guilds": None}
    no_stats = (await client.get(f"{ALUMNI}/role-change-stats", headers=scoped)).json()
    assert (no_stats["totals"], no_stats["daily"]) == (None, None)
    nobody = await _staff(settings, {"member.user.read"}, all_data=True)
    assert (await client.get(f"{ALUMNI}/summary", headers=nobody)).status_code == 403


async def test_alumni_summary_without_discord(
    client: AsyncClient, admin: dict[str, str], discord: respx.MockRouter
) -> None:
    """Discord 조회가 실패해도 나머지는 돌려준다 (이름·인원·봇 참여만 null)."""
    await DiscordGuildModel.create(discord_guild_id="3", guild_type=DiscordGuildType.ALUMNI)
    discord.get("/users/@me/guilds").respond(status_code=500)
    summary = (await client.get(f"{ALUMNI}/summary", headers=admin)).json()
    [guild] = summary["alumni"]["guilds"]
    assert (guild["name"], guild["bot_in_guild"]) == (None, None)
    assert summary["alumni"]["inactive"] == [{"guild_id": "3", "reason": "NO_TASK"}]
    assert summary["internship"] == {"guilds": []}
