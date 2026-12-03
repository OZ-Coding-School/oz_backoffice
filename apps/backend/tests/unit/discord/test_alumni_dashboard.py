"""수료생·취업지원 대시보드 집계 (DB-10b, 원본 alumni_dashboard 규칙)."""

import uuid
from datetime import UTC, date, datetime

import pytest

from app.contexts.discord.domain.alumni_dashboard import (
    GuildRun,
    InactiveReason,
    course_counts,
    inactive_reason,
    issue_counts,
    role_change_daily,
    role_change_totals,
    role_counts,
    task_by_guild,
)
from app.contexts.discord.domain.enums import (
    BotTaskScheduleType,
    BotTaskType,
    DiscordGuildType,
    ExecutionStatus,
)
from app.contexts.discord.domain.tasks import BotTask

pytestmark = pytest.mark.unit

G1, G2 = uuid.uuid4(), uuid.uuid4()
DONE, FAILED = ExecutionStatus.COMPLETED, ExecutionStatus.FAILED


def _task(task_id: int, guild: uuid.UUID, *, active: bool = True, target: bool = True) -> BotTask:
    return BotTask(
        id=task_id,
        name=f"작업 {task_id}",
        task_type=BotTaskType.ROLE_AUTOMATION,
        target_type=DiscordGuildType.ALUMNI,
        schedule_type=BotTaskScheduleType.CRON,
        cron_expression="0 10 * * *",
        guild_id=guild,
        is_active=active,
        guild_target_active=target,
    )


def _run(guild: uuid.UUID, status: ExecutionStatus, day: int, **result: object) -> GuildRun:
    at = datetime(2026, 11, day, 3, tzinfo=UTC)
    return GuildRun(id=uuid.uuid4(), guild_id=guild, status=status, result=result, created_at=at)


def test_task_by_guild_prefers_active_then_oldest() -> None:
    off, on_later, on_first = _task(1, G1, active=False), _task(3, G1), _task(2, G1)
    target_off = _task(4, G2, target=False)
    chosen = task_by_guild([off, on_later, on_first, target_off])
    assert chosen[G1] is on_first
    assert chosen[G2] is target_off


def test_inactive_reason_order() -> None:
    assert inactive_reason(False, _task(1, G1)) is InactiveReason.BOT_MISSING
    assert inactive_reason(None, None) is InactiveReason.NO_TASK  # Discord 조회 실패면 봇은 건너뜀
    assert inactive_reason(True, _task(1, G1, active=False)) is InactiveReason.TASK_OFF
    assert inactive_reason(True, _task(1, G1, target=False)) is InactiveReason.TARGET_OFF
    assert inactive_reason(True, _task(1, G1)) is None


def test_counts_from_result() -> None:
    result = {
        "role_counts": {"graduate": 3, "waiting": "x"},
        "course_counts": [
            {"course_code": "OZ", "graduate": 1},
            {"course_code": 7},
            "bad",
            {"course_code": "AH", "in_progress": 2, "finished": True},
        ],
    }
    assert role_counts(result) == {
        "graduate": 3,
        "in_progress": None,
        "finished": None,
        "waiting": None,
    }
    courses = course_counts(result)
    assert [(c.course_code, c.graduate, c.in_progress, c.finished) for c in courses] == [
        ("AH", None, 2, None),
        ("OZ", 1, None, None),
    ]
    assert course_counts({}) == []
    assert issue_counts(_run(G1, DONE, 1)) is None
    assert issue_counts(_run(G1, DONE, 1, grant_failed_count=2)) == {
        "unmatched_count": 0,
        "invalid_nickname_count": 0,
        "grant_failed_count": 2,
    }


def test_role_change_totals_and_daily() -> None:
    runs = [
        _run(G1, DONE, 1, granted_count=2, unmatched_count=5),
        _run(G2, DONE, 1, granted_count=1, unmatched_count=1),
        _run(G1, DONE, 2, granted_count=3, unmatched_count=4),
        _run(G1, FAILED, 3, granted_count=9),
    ]
    totals = role_change_totals(runs)
    assert (totals.runs, totals.changed, totals.failed_runs) == (4, 6, 1)
    assert totals.unmatched_latest == 5  # G1 마지막(4) + G2(1)
    days = role_change_daily(runs, [date(2026, 11, d) for d in (1, 2, 3, 4)])
    assert [(d.runs, d.changed, d.failed, d.unmatched) for d in days] == [
        (2, 3, False, 6),
        (1, 3, False, 4),
        (1, 0, True, None),
        (0, 0, False, None),
    ]
    assert role_change_totals([]).unmatched_latest is None
