"""디스코드 대시보드 — 과정 운영 탭 API (DB-10a, decisions G19)."""

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
import respx
from httpx import AsyncClient

from app.contexts.academy.domain.entities import Cohort
from app.contexts.academy.domain.enums import EnrollmentStatus
from app.contexts.academy.infrastructure.models import CohortModel
from app.contexts.academy.infrastructure.repositories import TortoiseStudentRepository
from app.contexts.discord.domain.enums import ExecutionStatus, GuildTemplateApplicationStatus
from app.contexts.discord.infrastructure.models import (
    DiscordBotExecutionModel,
    DiscordGuildTemplateApplicationModel,
    DiscordTaskTargetModel,
)
from app.core.config import Settings
from tests.api.test_discord_bot_tasks import NOW, _message, _post, _role, fixed_clock
from tests.api.test_discord_guilds import _bot_guilds, _guild, _staff, admin, discord
from tests.factories.academy import create_cohort, make_student

pytestmark = pytest.mark.api

__all__ = ["admin", "discord", "fixed_clock"]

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


# ------------------------------------------------------------------ 과정 대시보드 (DB-10e, G42)
async def _same_bootcamp(cohort: Cohort, number: int, **fields: Any) -> Cohort:
    other = await create_cohort()
    await _schedule(other, bootcamp_id=cohort.bootcamp_id, cohort_number=number, **fields)
    return other


async def test_bootcamp_dashboard(
    client: AsyncClient, admin: dict[str, str], discord: respx.MockRouter
) -> None:
    # NOW = 서울 11/5(목) 9시
    # 1기 진행 중(봇 있음) · 2기 모집(봇 없음) · 3기 준비(미연결) · 4기 종료
    first = await create_cohort()
    await _schedule(first, discord_guild_id="900")
    second = await _same_bootcamp(
        first,
        2,
        discord_guild_id="901",
        recruitment_start_date=date(2026, 11, 1),
        start_date=date(2026, 11, 20),
        end_date=date(2027, 6, 30),
    )
    third = await _same_bootcamp(
        first,
        3,
        recruitment_start_date=date(2026, 12, 1),
        start_date=date(2026, 12, 20),
        end_date=date(2027, 7, 30),
    )
    await _same_bootcamp(first, 4, start_date=date(2026, 3, 1), end_date=date(2026, 9, 30))
    elsewhere = await create_cohort()
    _bot_guilds(discord, _guild("900", "1기 서버"))
    students = TortoiseStudentRepository()
    for _ in range(3):
        await students.add(make_student(cohort_id=first.id))
    await students.add(make_student(cohort_id=first.id, status=EnrollmentStatus.DROPPED))

    targets = [{"cohort_id": str(c.id)} for c in (first, second, elsewhere)]
    role = await _task(client, admin, _role(targets=targets))
    message = await _task(client, admin, _message(targets=targets[:1]))
    await _run(role, first, NOW - timedelta(days=2), ExecutionStatus.COMPLETED, target_count=3)
    last = await _run(
        role,
        first,
        NOW - timedelta(hours=1),
        ExecutionStatus.COMPLETED,
        target_count=10,
        matched_count=8,
        granted_count=7,
        grant_failed_count=1,
        unmatched_count=2,
        invalid_nickname_count=1,
    )
    stuck = await _run(role, first, NOW - timedelta(minutes=30), ExecutionStatus.PENDING)
    bot_missing = await _run(role, second, NOW - timedelta(hours=2), ExecutionStatus.FAILED)
    await DiscordBotExecutionModel.filter(id=bot_missing.id).update(
        failure_reason="BOT_NOT_IN_GUILD"
    )
    await _run(role, elsewhere, NOW - timedelta(hours=2), ExecutionStatus.FAILED)
    dry = await _run(role, first, NOW - timedelta(minutes=5), ExecutionStatus.FAILED)
    await DiscordBotExecutionModel.filter(id=dry.id).update(dry_run=True)
    no_channel = await _run(message, first, NOW - timedelta(days=1), ExecutionStatus.FAILED)
    await DiscordBotExecutionModel.filter(id=no_channel.id).update(
        failure_reason="CHANNEL_NOT_FOUND"
    )
    for status in (GuildTemplateApplicationStatus.FAILED, GuildTemplateApplicationStatus.SUCCEEDED):
        await DiscordGuildTemplateApplicationModel.create(
            template_name="기본",
            cohort_id=first.id,
            guild_id="900",
            status=status,
            inputs={},
            plan={},
        )

    response = await client.get(f"{DASH}/bootcamps/{first.bootcamp_id}", headers=admin)
    assert response.status_code == 200, response.text
    body = response.json()
    summary = body["summary"]
    assert summary["bot"] == {
        "cohorts": {"total": 3, "preparing": 1, "recruiting": 1, "in_progress": 1},
        "registered": 1,
        "unlinked": 1,
        "missing": 1,
        "unknown": 0,
    }
    # 오늘(서울): 1기 완료·대기, 2기 실패, 남은 예정은 1기·2기 역할부여 10시
    assert summary["today"] == {"completed": 1, "failed": 1, "running": 1, "scheduled": 2}
    assert summary["issue_count"] == 4

    issues = [(i["kind"], i["cohort"]["cohort_number"], i["execution_id"]) for i in body["issues"]]
    assert issues == [
        ("FAILED", 1, str(no_channel.id)),  # 실패 → 멈춤 → 준비 안 됨, 같은 종류는 시각순
        ("FAILED", 2, str(bot_missing.id)),
        ("STALE", 1, str(stuck.id)),
        ("NOT_READY", 2, None),
    ]
    assert body["issues"][0]["failure_category"] == "SETTING"
    assert body["issues"][3]["bot_state"] == "MISSING"
    assert body["issues"][3]["at"] == "2026-11-05T01:00:00Z"

    rows = [(r["cohort"]["cohort_number"], len(r["runs"]), r["scheduled"]) for r in body["today"]]
    assert rows == [(2, 1, ["2026-11-05T01:00:00Z"]), (1, 2, ["2026-11-05T01:00:00Z"])]

    trend = body["trend"]
    assert (trend["start"], trend["end"], len(trend["daily"])) == ("2026-10-23", "2026-11-05", 14)
    assert trend["daily"][-1] == {"date": "2026-11-05", "completed": 1, "failed": 1}
    assert trend["failures"] == [
        {"category": "GUILD", "count": 1},
        {"category": "SETTING", "count": 1},
    ]

    by_number = {r["cohort"]["cohort_number"]: r for r in body["cohorts"]}
    assert [r["cohort"]["cohort_number"] for r in body["cohorts"]] == [1, 2, 3]
    one = by_number[1]
    assert one["guild"] == {
        "guild_id": "900",
        "name": "1기 서버",
        "member_count": 30,
        "bot_state": "REGISTERED",
    }
    assert one["roster_count"] == 3  # 중도포기 제외
    assert one["last_role_run"]["execution_id"] == str(last.id)
    assert (one["last_role_run"]["matched_count"], one["last_role_run"]["unmatched_count"]) == (
        8,
        2,
    )
    assert one["last_application"]["status"] == "SUCCEEDED"
    assert by_number[2]["guild"]["bot_state"] == "MISSING"
    assert by_number[2]["roster_count"] is None  # 진행 중 기수만
    assert by_number[2]["last_role_run"] is None
    assert by_number[3]["guild"]["bot_state"] == "UNLINKED"
    assert third.id


async def test_bootcamp_dashboard_permissions(
    client: AsyncClient, settings: Settings, admin: dict[str, str]
) -> None:
    mine, other = await create_cohort(), await create_cohort()
    await _schedule(mine, discord_guild_id="900")
    url = f"{DASH}/bootcamps/{mine.bootcamp_id}"

    # Discord 드라이버가 없으면 봇 상태는 확인할 수 없음 (준비 안 됨 문제로 세지 않는다)
    body = (await client.get(url, headers=admin)).json()
    assert body["summary"]["bot"]["unknown"] == 1
    assert body["cohorts"][0]["guild"]["bot_state"] == "UNKNOWN"

    guild_only = await _staff(settings, {GUILD_READ}, cohort_ids=(mine.id,))
    body = (await client.get(url, headers=guild_only)).json()
    assert body["summary"]["bot"]["cohorts"]["total"] == 1
    assert (body["summary"]["today"], body["issues"], body["trend"]) == (None, None, None)
    [row] = body["cohorts"]
    assert (row["role_readable"], row["application_readable"]) == (False, False)
    assert row["roster_count"] is None

    task_only = await _staff(settings, {TASK_READ}, bootcamp_ids=(mine.bootcamp_id,))
    body = (await client.get(url, headers=task_only)).json()
    assert body["summary"]["bot"] is None
    assert body["issues"] == []
    assert body["cohorts"][0]["guild"] is None
    assert body["cohorts"][0]["roster_count"] == 0

    templates = await _staff(settings, {"discord.guild_template.read"}, all_data=True)
    body = (await client.get(url, headers=templates)).json()
    assert body["cohorts"][0]["application_readable"] is True
    assert body["issues"] is None

    outsider = await _staff(settings, {TASK_READ}, cohort_ids=(other.id,))
    assert (await client.get(url, headers=outsider)).status_code == 403
    nobody = await _staff(settings, {"member.user.read"}, all_data=True)
    assert (await client.get(url, headers=nobody)).status_code == 403
    missing = await client.get(f"{DASH}/bootcamps/{uuid.uuid4()}", headers=admin)
    assert missing.json()["error"]["code"] == "bootcamp_not_found"


async def test_upcoming_filters(client: AsyncClient, admin: dict[str, str]) -> None:
    first, second, elsewhere = await create_cohort(), await create_cohort(), await create_cohort()
    await _schedule(
        second,
        bootcamp_id=first.bootcamp_id,
        cohort_number=2,
        start_date=date(2026, 11, 10),
        end_date=date(2027, 5, 31),
    )
    targets = [{"cohort_id": str(c.id)} for c in (first, second, elsewhere)]
    await _task(client, admin, _role(targets=targets))

    by_bootcamp = (
        await client.get(
            f"{DASH}/upcoming", params={"bootcamp_id": str(first.bootcamp_id)}, headers=admin
        )
    ).json()
    cohorts = {a["cohort"]["id"] for a in by_bootcamp["automations"]}
    assert cohorts == {str(first.id), str(second.id)}
    assert {e["cohort"]["id"] for e in by_bootcamp["cohort_events"]} == {str(second.id)}

    by_cohort = (
        await client.get(f"{DASH}/upcoming", params={"cohort_id": str(first.id)}, headers=admin)
    ).json()
    assert {a["cohort"]["id"] for a in by_cohort["automations"]} == {str(first.id)}
    assert by_cohort["cohort_events"] == []
