"""디스코드 대시보드 — 과정 운영 집계 (decisions G5·G19, 계획 DB-10a, 원본 services/dashboard).

- 역할부여 집계는 끝난(완료·실패) 기수 대상 실행만 쓰고 dry run은 뺀다. 수치는 원본 실행 결과
  형식(`granted_count`·`target_count`·`matched_count`·`unmatched_count`)을 읽는다.
  기간 합계(실행·부여·실패)와 기수별 마지막 완료 실행 값의 합(대상·매칭·명단에 없음)으로 나눈다.
- 기수 일정: 모집 시작·개강·종강, 역할부여 기간 시작·전환·마지막 날.
"""

import uuid
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from enum import StrEnum
from typing import Any

from app.contexts.discord.domain.enums import (
    BotTaskType,
    CohortStage,
    ExecutionFailureReason,
    ExecutionStatus,
)
from app.contexts.discord.domain.schedule import (
    COURSE_PHASE_DAYS,
    CohortSchedule,
    RolePhase,
    cohort_stage,
    role_phase,
)
from app.shared.time import KST

RECENT_FAILED_HOURS = 24  # 요약: 최근 실패 실행
RECENT_FAILED_LIMIT = 5
UNMATCHED_LOOKBACK_HOURS = 48  # 명단에 없는 멤버: 이 시간 안의 마지막 완료 실행 (매시간 실행)
COHORT_VIEW_FALLBACK_DAYS = 60  # 기수별 보기: 모집 시작일이 없으면 개강 전 이 일수부터 읽는다
ROLE_STATS_DAYS = 30  # 전체·과정별 보기 기본 기간 (1~90일)
UPCOMING_DAYS = 7  # 일정 기본 범위 (1~14일)
BOOTCAMP_DASHBOARD_DAYS = 14  # 과정 대시보드: 추이·확인할 문제를 보는 기간 (G42)
READINESS_DAYS = 7  # 과정 대시보드: 이 일수 안에 실행할 작업만 서버 준비를 확인한다 (G42)
STALE_AFTER = timedelta(minutes=10)  # 대기·진행 갱신이 이만큼 없으면 멈춘 실행 (G17·G42)

_COMPLETED, _FAILED = ExecutionStatus.COMPLETED, ExecutionStatus.FAILED


def day_start(day: date) -> datetime:
    """서울 기준 그날 0시."""
    return datetime.combine(day, time(), KST)


def days_between(start: date, end: date) -> list[date]:
    return [start + timedelta(days=offset) for offset in range((end - start).days + 1)]


def role_period_end(schedule: CohortSchedule) -> date:
    """역할부여 기간 마지막 날 (개강 후 14일째)."""
    return schedule.start_date + timedelta(days=COURSE_PHASE_DAYS - 1)


# ------------------------------------------------------------------ 역할부여 집계
@dataclass(frozen=True, slots=True)
class RoleRun:
    """끝난 역할부여 실행 하나 (집계에 필요한 칸만)."""

    id: uuid.UUID
    cohort_id: uuid.UUID
    status: ExecutionStatus
    result: dict[str, Any]
    created_at: datetime

    @property
    def day(self) -> date:
        return self.created_at.astimezone(KST).date()

    def count(self, key: str) -> int:
        value = self.result.get(key)
        return value if isinstance(value, int) and not isinstance(value, bool) else 0


@dataclass(frozen=True, slots=True)
class RoleNumbers:
    executions: int
    granted: int
    failed_executions: int
    target_count: int | None  # 기수별 마지막 완료 실행 값의 합 (완료 실행이 없으면 None)
    matched_count: int | None
    unmatched_count: int | None
    last_executed_at: datetime | None
    last_status: ExecutionStatus | None


@dataclass(frozen=True, slots=True)
class RoleDay:
    date: date
    executions: int
    granted: int
    failed_executions: int
    unmatched_count: int | None


def latest_completed(runs: Iterable[RoleRun]) -> dict[uuid.UUID, RoleRun]:
    """기수별 마지막 완료 실행 (runs는 오래된 순)."""
    latest: dict[uuid.UUID, RoleRun] = {}
    for run in runs:
        if run.status is _COMPLETED:
            latest[run.cohort_id] = run
    return latest


def _latest_sum(latest: dict[uuid.UUID, RoleRun], key: str) -> int | None:
    return sum(run.count(key) for run in latest.values()) if latest else None


def role_numbers(runs: Sequence[RoleRun]) -> RoleNumbers:
    """runs는 오래된 순."""
    latest = latest_completed(runs)
    last = runs[-1] if runs else None
    return RoleNumbers(
        executions=len(runs),
        granted=sum(run.count("granted_count") for run in runs if run.status is _COMPLETED),
        failed_executions=sum(1 for run in runs if run.status is _FAILED),
        target_count=_latest_sum(latest, "target_count"),
        matched_count=_latest_sum(latest, "matched_count"),
        unmatched_count=_latest_sum(latest, "unmatched_count"),
        last_executed_at=last.created_at if last else None,
        last_status=last.status if last else None,
    )


def role_daily(runs: Sequence[RoleRun], days: Sequence[date]) -> list[RoleDay]:
    by_day: dict[date, list[RoleRun]] = defaultdict(list)
    for run in runs:
        by_day[run.day].append(run)
    result: list[RoleDay] = []
    for day in days:
        day_runs = by_day.get(day, [])
        result.append(
            RoleDay(
                date=day,
                executions=len(day_runs),
                granted=sum(r.count("granted_count") for r in day_runs if r.status is _COMPLETED),
                failed_executions=sum(1 for r in day_runs if r.status is _FAILED),
                unmatched_count=_latest_sum(latest_completed(day_runs), "unmatched_count"),
            )
        )
    return result


class PeriodState(StrEnum):
    UPCOMING = "UPCOMING"
    ACTIVE = "ACTIVE"
    ENDED = "ENDED"


@dataclass(frozen=True, slots=True)
class PhaseRow:
    phase: RolePhase
    start_date: date
    end_date: date
    state: PeriodState
    numbers: RoleNumbers


def cohort_view_from(schedule: CohortSchedule) -> date:
    """기수별 보기에서 실행을 읽기 시작할 날."""
    if schedule.recruitment_start_date is not None:
        return schedule.recruitment_start_date
    return schedule.start_date - timedelta(days=COHORT_VIEW_FALLBACK_DAYS)


def cohort_view_start(schedule: CohortSchedule, runs: Sequence[RoleRun], today: date) -> date:
    """기수별 보기의 시작일: 모집 시작일, 없으면 첫 실행일(없으면 오늘)과 개강일 중 이른 날."""
    if schedule.recruitment_start_date is not None:
        return schedule.recruitment_start_date
    first = runs[0].day if runs else today
    return min(first, schedule.start_date)


def phase_rows(
    schedule: CohortSchedule, start: date, runs: Sequence[RoleRun], today: date
) -> list[PhaseRow]:
    rows: list[PhaseRow] = []
    for phase, phase_start, phase_end in (
        (RolePhase.BASECAMP, start, schedule.start_date - timedelta(days=1)),
        (RolePhase.COURSE, schedule.start_date, role_period_end(schedule)),
    ):
        if today < phase_start:
            state = PeriodState.UPCOMING
        elif today > phase_end:
            state = PeriodState.ENDED
        else:
            state = PeriodState.ACTIVE
        in_phase = [run for run in runs if phase_start <= run.day <= phase_end]
        rows.append(PhaseRow(phase, phase_start, phase_end, state, role_numbers(in_phase)))
    return rows


# ------------------------------------------------------------------ 기수 단계·일정
@dataclass(frozen=True, slots=True)
class StageCounts:
    """종료되지 않은 기수 수 (G5: 준비·모집/베이스캠프·진행 중)."""

    total: int
    preparing: int
    recruiting: int
    in_progress: int


def stage_counts(schedules: Iterable[CohortSchedule], today: date) -> StageCounts:
    counts: dict[CohortStage, int] = defaultdict(int)
    for schedule in schedules:
        counts[cohort_stage(schedule, today)] += 1
    return StageCounts(
        total=sum(n for stage, n in counts.items() if stage is not CohortStage.FINISHED),
        preparing=counts[CohortStage.PREPARING],
        recruiting=counts[CohortStage.RECRUITING],
        in_progress=counts[CohortStage.IN_PROGRESS],
    )


class CohortEventKind(StrEnum):
    RECRUITMENT_START = "RECRUITMENT_START"
    START = "START"  # 개강
    END = "END"  # 종강


@dataclass(frozen=True, slots=True)
class CohortEvent:
    kind: CohortEventKind
    date: date
    cohort_id: uuid.UUID


def cohort_events(
    cohorts: Iterable[tuple[uuid.UUID, CohortSchedule]], today: date, until: date
) -> list[CohortEvent]:
    """today~until 사이의 기수 일정 (날짜 → 종류 순은 호출한 쪽에서 과정 코드로 마저 정렬)."""
    events: list[CohortEvent] = []
    for cohort_id, schedule in cohorts:
        for kind, day in (
            (CohortEventKind.RECRUITMENT_START, schedule.recruitment_start_date),
            (CohortEventKind.START, schedule.start_date),
            (CohortEventKind.END, schedule.end_date),
        ):
            if day is not None and today <= day <= until:
                events.append(CohortEvent(kind, day, cohort_id))
    return events


class AutomationKind(StrEnum):
    MESSAGE = "MESSAGE"  # 메시지 발송 예정 (at = 발송 시각)
    ROLE_AUTOMATION = "ROLE_AUTOMATION"  # 오늘 역할부여 실행 중 (at = 오늘 다음 실행 또는 None)
    ROLE_PERIOD_START = "ROLE_PERIOD_START"  # 역할부여 기간 시작 (베이스캠프 역할)
    ROLE_PHASE_SWITCH = "ROLE_PHASE_SWITCH"  # 개강일: 과정-기수 역할로 전환
    ROLE_PERIOD_END = "ROLE_PERIOD_END"  # 역할부여 기간 마지막 날


@dataclass(frozen=True, slots=True)
class RoleEvent:
    kind: AutomationKind
    date: date
    phase: RolePhase | None


def role_events(schedule: CohortSchedule, today: date, until: date) -> list[RoleEvent]:
    """today~until의 역할부여 기간 시작·전환·마지막 날 (오늘 실행 중 줄은 서비스가 더한다)."""
    events: list[RoleEvent] = []
    for day in days_between(today, until):
        before = role_phase(schedule, day - timedelta(days=1))
        current = role_phase(schedule, day)
        after = role_phase(schedule, day + timedelta(days=1))
        if current is not None and before is None and day > today:
            events.append(RoleEvent(AutomationKind.ROLE_PERIOD_START, day, current))
        if current is RolePhase.COURSE and before is RolePhase.BASECAMP and day > today:
            events.append(RoleEvent(AutomationKind.ROLE_PHASE_SWITCH, day, current))
        if current is not None and after is None:
            events.append(RoleEvent(AutomationKind.ROLE_PERIOD_END, day, current))
    return events


# ------------------------------------------------------------------ 과정 대시보드 (G42)
_RUNNING = (ExecutionStatus.PENDING, ExecutionStatus.IN_PROGRESS)
_FINISHED = (_COMPLETED, _FAILED)


@dataclass(frozen=True, slots=True)
class CohortRun:
    """기수 대상 실행 하나 (상태 무관, dry run 제외, 과정 대시보드에 필요한 칸만)."""

    id: uuid.UUID
    bot_task_id: int
    task_type: BotTaskType
    cohort_id: uuid.UUID
    status: ExecutionStatus
    failure_reason: ExecutionFailureReason | None
    scheduled_at: datetime | None
    created_at: datetime
    started_at: datetime | None = None
    progress_at: datetime | None = None  # 마지막 진행 갱신 (`progress.updated_at`)

    @property
    def at(self) -> datetime:
        """실행 시각: 예정 시각(정기) 또는 요청 시각(수동)."""
        return self.scheduled_at or self.created_at

    @property
    def day(self) -> date:
        return self.at.astimezone(KST).date()

    @property
    def key(self) -> tuple[int, uuid.UUID]:
        return self.bot_task_id, self.cohort_id

    def is_stale(self, now: datetime) -> bool:
        """멈춘 실행: 대기가 10분 넘었거나, 진행 중인데 진행 갱신이 10분 없다 (G17)."""
        if self.status is ExecutionStatus.PENDING:
            return now - self.created_at >= STALE_AFTER
        if self.status is ExecutionStatus.IN_PROGRESS:
            seen = self.progress_at or self.started_at or self.created_at
            return now - seen >= STALE_AFTER
        return False


def last_finished(runs: Iterable[CohortRun]) -> dict[tuple[int, uuid.UUID], CohortRun]:
    """(작업, 기수)별 마지막 끝난(완료·실패) 실행. runs는 오래된 순."""
    latest: dict[tuple[int, uuid.UUID], CohortRun] = {}
    for run in runs:
        if run.status in _FINISHED:
            latest[run.key] = run
    return latest


@dataclass(frozen=True, slots=True)
class OutcomeDay:
    date: date
    completed: int
    failed: int


def outcome_daily(runs: Iterable[CohortRun], days: Sequence[date]) -> list[OutcomeDay]:
    counts: dict[date, list[int]] = {day: [0, 0] for day in days}
    for run in runs:
        bucket = counts.get(run.day)
        if bucket is None:
            continue
        if run.status is _COMPLETED:
            bucket[0] += 1
        elif run.status is _FAILED:
            bucket[1] += 1
    return [OutcomeDay(day, done, failed) for day, (done, failed) in counts.items()]


@dataclass(frozen=True, slots=True)
class TodayNumbers:
    completed: int
    failed: int
    running: int  # 대기·진행 중
    scheduled: int  # 아직 실행하지 않은 남은 예정


def today_numbers(runs: Iterable[CohortRun], scheduled: int) -> TodayNumbers:
    completed = failed = running = 0
    for run in runs:
        if run.status is _COMPLETED:
            completed += 1
        elif run.status is _FAILED:
            failed += 1
        elif run.status in _RUNNING:
            running += 1
    return TodayNumbers(completed, failed, running, scheduled)
