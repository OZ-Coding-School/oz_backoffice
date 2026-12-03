"""디스코드 대시보드 — 수료생·취업지원 집계 (decisions G11·G19, 계획 DB-10b).

원본 alumni_dashboard 규칙을 옮겼다.

- 역할 변경 집계는 끝난(완료·실패) 서버 대상 역할부여 실행만 쓰고 dry run은 뺀다
  (과정 운영과 같은 규칙).
- 수치는 원본 수료생 역할부여 결과 형식을 읽는다: `granted_count`(역할 변경)·`unmatched_count`
  (시트에 없음)·`invalid_nickname_count`·`grant_failed_count`, 인원 `role_counts`
  {graduate·in_progress·finished·waiting}·`course_counts` [{course_code, graduate, in_progress,
  finished}]. '대기'(waiting)는 상태 역할이 없는 멤버 수다(G11).
"""

import uuid
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from typing import Any

from app.contexts.discord.domain.enums import ExecutionStatus
from app.contexts.discord.domain.tasks import BotTask
from app.shared.time import KST

ROLE_KEYS = ("graduate", "in_progress", "finished", "waiting")
COURSE_ROLE_KEYS = ("graduate", "in_progress", "finished")
ISSUE_KEYS = ("unmatched_count", "invalid_nickname_count", "grant_failed_count")
_COMPLETED, _FAILED = ExecutionStatus.COMPLETED, ExecutionStatus.FAILED


def int_or_none(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


@dataclass(frozen=True, slots=True)
class GuildRun:
    """끝난 서버 대상 역할부여 실행 하나. guild_id는 연결 서버(`discord_guilds.id`)."""

    id: uuid.UUID
    guild_id: uuid.UUID
    status: ExecutionStatus
    result: dict[str, Any]
    created_at: datetime

    @property
    def day(self) -> date:
        return self.created_at.astimezone(KST).date()

    def count(self, key: str) -> int:
        return int_or_none(self.result.get(key)) or 0


# ------------------------------------------------------------------ 요약
class InactiveReason(StrEnum):
    BOT_MISSING = "BOT_MISSING"  # 봇이 서버에 없음
    NO_TASK = "NO_TASK"  # 서버 대상 작업이 없음
    TASK_OFF = "TASK_OFF"  # 작업이 꺼짐
    TARGET_OFF = "TARGET_OFF"  # 대상 서버가 꺼짐


def task_by_guild(tasks: Iterable[BotTask]) -> dict[uuid.UUID, BotTask]:
    """서버별 작업 하나: 작업·대상이 모두 켜진 것 먼저, 그다음 먼저 만든 것(원본)."""
    chosen: dict[uuid.UUID, BotTask] = {}
    for task in sorted(tasks, key=lambda t: (not (t.is_active and t.guild_target_active), t.id)):
        if task.guild_id is not None:
            chosen.setdefault(task.guild_id, task)
    return chosen


def inactive_reason(bot_in_guild: bool | None, task: BotTask | None) -> InactiveReason | None:
    """서버마다 하나 (봇 없음 → 작업 없음 → 작업 꺼짐 → 대상 꺼짐 순).

    Discord 조회가 실패했으면(None) 봇 확인은 건너뛴다."""
    if bot_in_guild is False:
        return InactiveReason.BOT_MISSING
    if task is None:
        return InactiveReason.NO_TASK
    if not task.is_active:
        return InactiveReason.TASK_OFF
    if not task.guild_target_active:
        return InactiveReason.TARGET_OFF
    return None


def latest_completed(runs: Iterable[GuildRun]) -> dict[uuid.UUID, GuildRun]:
    """서버별 마지막 완료 실행 (runs는 오래된 순)."""
    latest: dict[uuid.UUID, GuildRun] = {}
    for run in runs:
        if run.status is _COMPLETED:
            latest[run.guild_id] = run
    return latest


def issue_counts(run: GuildRun) -> dict[str, int] | None:
    """확인이 필요한 멤버 수. 셋 다 0이면 None."""
    counts = {key: run.count(key) for key in ISSUE_KEYS}
    return counts if any(counts.values()) else None


# ------------------------------------------------------------------ 수료생 현황
@dataclass(frozen=True, slots=True)
class CourseCounts:
    course_code: str
    graduate: int | None
    in_progress: int | None
    finished: int | None


def role_counts(result: Mapping[str, Any]) -> dict[str, int | None]:
    raw = result.get("role_counts")
    counts = raw if isinstance(raw, dict) else {}
    return {key: int_or_none(counts.get(key)) for key in ROLE_KEYS}


def course_counts(result: Mapping[str, Any]) -> list[CourseCounts]:
    """과정 코드순."""
    items = result.get("course_counts")
    rows = [i for i in items if isinstance(i, dict)] if isinstance(items, list) else []
    return sorted(
        (
            CourseCounts(
                course_code=row["course_code"],
                graduate=int_or_none(row.get("graduate")),
                in_progress=int_or_none(row.get("in_progress")),
                finished=int_or_none(row.get("finished")),
            )
            for row in rows
            if isinstance(row.get("course_code"), str)
        ),
        key=lambda c: c.course_code,
    )


# ------------------------------------------------------------------ 역할 변경 추이
@dataclass(frozen=True, slots=True)
class RoleChangeTotals:
    runs: int  # 끝난 실행 수
    changed: int  # 완료 실행의 역할 변경 합
    failed_runs: int
    unmatched_latest: int | None  # 서버별 마지막 완료 실행의 시트에 없는 멤버 합


@dataclass(frozen=True, slots=True)
class RoleChangeDay:
    date: date
    runs: int
    changed: int
    failed: bool  # 그날 실패한 실행이 있는지
    unmatched: int | None


def _changed(runs: Iterable[GuildRun]) -> int:
    return sum(run.count("granted_count") for run in runs if run.status is _COMPLETED)


def _latest_unmatched(runs: Iterable[GuildRun]) -> int | None:
    latest = latest_completed(runs)
    return sum(run.count("unmatched_count") for run in latest.values()) if latest else None


def role_change_totals(runs: Sequence[GuildRun]) -> RoleChangeTotals:
    return RoleChangeTotals(
        runs=len(runs),
        changed=_changed(runs),
        failed_runs=sum(1 for run in runs if run.status is _FAILED),
        unmatched_latest=_latest_unmatched(runs),
    )


def role_change_daily(runs: Sequence[GuildRun], days: Sequence[date]) -> list[RoleChangeDay]:
    by_day: dict[date, list[GuildRun]] = defaultdict(list)
    for run in runs:
        by_day[run.day].append(run)
    result: list[RoleChangeDay] = []
    for day in days:
        day_runs = by_day.get(day, [])
        result.append(
            RoleChangeDay(
                date=day,
                runs=len(day_runs),
                changed=_changed(day_runs),
                failed=any(run.status is _FAILED for run in day_runs),
                unmatched=_latest_unmatched(day_runs),
            )
        )
    return result
