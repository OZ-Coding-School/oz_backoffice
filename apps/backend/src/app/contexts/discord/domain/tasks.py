"""봇 작업 정의·기수 대상과 상태 계산 (decisions G1·G5·G9·G12·G14, 원본 bot_task·task_status).

- 작업 종류: 역할부여(ROLE_AUTOMATION)·예약 메시지(RESERVATION_MESSAGE), 대상 종류 COHORT(대상 기수)
  또는 ALUMNI(대상 서버, DB-6b·G25). 종류는 만든 뒤 바꾸지 않는다.
- 예약 메시지: 단건(ONCE, 보낼 시각)·스케줄링(CRON + 보낼 기수 단계·발송 종료일).
- 대상 기수 상태(원본 규칙):
  - 역할부여: 역할부여 기간(베이스캠프·개강 후 14일) = 진행 중, 그 전 = 대기,
    개강 후 기간이 끝나면 종료
  - 단건 메시지: 실행 대기·진행 중 = 진행 중, 실행이 끝남 = 종료,
    아직 보낼 시각 전 = 대기, 시각이 지남 = 종료
  - 스케줄링 메시지: 발송 종료일 지남 = 종료, 그 단계 = 진행 중,
    뒤에 올 단계가 있으면 대기, 아니면 종료
"""

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum
from typing import Protocol

from app.contexts.discord.domain.enums import (
    BotTaskScheduleType,
    BotTaskType,
    CohortStage,
    DiscordGuildType,
    ExecutionStatus,
)
from app.contexts.discord.domain.message_variables import (
    UserVariable,
    VariableInput,
    body_errors,
    value_error,
)
from app.contexts.discord.domain.schedule import (
    STAGE_ORDER,
    CohortSchedule,
    cohort_stage,
    cron_is_valid,
    cron_times,
    role_phase,
)
from app.shared.time import business_date

NEXT_RUN_COUNT = 5
_NEXT_SEARCH_LIMIT = 400  # 다음 발송을 찾을 때 살펴볼 cron 회차 수 (매시간 작업도 며칠 앞까지)
RUNNING = (ExecutionStatus.PENDING, ExecutionStatus.IN_PROGRESS)


class TargetStatus(StrEnum):
    WAITING = "WAITING"  # 대기
    IN_PROGRESS = "IN_PROGRESS"  # 진행 중
    ENDED = "ENDED"  # 종료


@dataclass(kw_only=True, eq=False)
class BotTask:
    id: int | None = None  # 저장할 때 정해진다 (원본과 같은 정수 ID)
    name: str
    description: str | None = None
    task_type: BotTaskType
    target_type: DiscordGuildType = DiscordGuildType.COHORT
    schedule_type: BotTaskScheduleType
    cron_expression: str | None = None
    once_scheduled_at: datetime | None = None
    result_channel_name: str | None = None
    message_body: str | None = None
    target_channel_name: str | None = None
    template_id: uuid.UUID | None = None
    template_bootcamp_id: uuid.UUID | None = None
    template_cohort_id: uuid.UUID | None = None
    message_variables: list[UserVariable] = field(default_factory=list)
    message_values: dict[str, str] | None = None
    send_stages: list[CohortStage] | None = None
    send_until: date | None = None
    send_immediately: bool = False
    is_active: bool = True
    # 서버 대상 작업의 대상 서버 (작업 1 : 서버 1, `discord_guilds`의 행)
    guild_id: uuid.UUID | None = None
    guild_target_active: bool = True
    guild_target_channel_id: str | None = None  # 결과 채널 직접 선택
    guild_result_disabled: bool = False
    created_at: datetime | None = None
    updated_at: datetime | None = None

    @property
    def is_guild_task(self) -> bool:
        return self.target_type is not DiscordGuildType.COHORT

    @property
    def is_message(self) -> bool:
        return self.task_type is BotTaskType.RESERVATION_MESSAGE


@dataclass(kw_only=True, eq=False)
class TaskTarget:
    """기수 대상·기수별 on/off (원본 cohort_bot_tasks)."""

    id: int | None = None
    bot_task_id: int
    cohort_id: uuid.UUID
    is_active: bool = True
    message_values: dict[str, str] | None = None  # 대상 기수별 변수 값
    target_channel_id: str | None = None  # 메시지: 보낼 채널 / 역할부여: 결과 채널 (직접 선택)
    result_disabled: bool = False  # 역할부여: 결과를 채널에 남기지 않음
    created_at: datetime | None = None
    updated_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class LastExecution:
    id: uuid.UUID
    status: ExecutionStatus
    scheduled_at: datetime | None
    finished_at: datetime | None
    created_at: datetime


# ------------------------------------------------------------------ 검사
def task_errors(task: BotTask) -> list[str]:
    """작업 정의 조합 검사 (만들 때와 수정해 합친 값에 함께 쓴다)."""
    return [*_schedule_errors(task), *_message_errors(task)]


def _schedule_errors(task: BotTask) -> list[str]:
    if task.schedule_type is BotTaskScheduleType.CRON:
        if not task.cron_expression or task.once_scheduled_at is not None:
            return ["반복(CRON) 작업은 cron 식만 지정해야 합니다."]
        if not cron_is_valid(task.cron_expression):
            return ["cron 식 형식이 올바르지 않습니다."]
        return []
    if task.cron_expression or task.once_scheduled_at is None:
        return ["1회(ONCE) 작업은 실행 시각만 지정해야 합니다."]
    return []


def _message_errors(task: BotTask) -> list[str]:
    if not task.is_message:
        message_fields = (
            task.message_body,
            task.target_channel_name,
            task.message_values,
            task.send_stages,
            task.send_until,
            task.template_id,
        )
        if any(message_fields):
            return ["역할부여 작업에는 메시지 설정을 지정할 수 없습니다."]
        return []
    errors: list[str] = []
    if not task.target_channel_name:
        errors.append("예약 메시지는 보낼 채널 이름이 필요합니다.")
    if not task.message_body:
        errors.append("예약 메시지는 본문 또는 템플릿이 필요합니다.")
    if task.schedule_type is BotTaskScheduleType.CRON and not task.send_stages:
        errors.append("스케줄링 메시지는 보낼 기수 단계를 하나 이상 골라야 합니다.")
    if task.schedule_type is BotTaskScheduleType.ONCE and task.send_stages:
        errors.append("단건 메시지에는 기수 단계를 지정할 수 없습니다.")
    if task.schedule_type is BotTaskScheduleType.ONCE and task.send_until:
        errors.append("발송 종료일은 스케줄링 메시지에만 지정할 수 있습니다.")
    return errors


def message_errors(task: BotTask) -> list[str]:
    """메시지 본문·작업 공통 값 검사 (G12): 문법·없는 변수·선언하지 않은 값·값 유형."""
    if not task.is_message:
        return []
    return [
        *body_errors(task.message_body or "", task.message_variables),
        *value_errors(task.message_variables, task.message_values, VariableInput.TASK),
    ]


def value_errors(
    variables: Sequence[UserVariable], values: Mapping[str, str] | None, mode: VariableInput
) -> list[str]:
    declared = {v.name: v for v in variables if v.input is mode}
    unknown = sorted(set(values or {}) - declared.keys())
    errors: list[str] = []
    if unknown:
        where = "작업 공통" if mode is VariableInput.TASK else "대상 기수별"
        errors.append(f"{where} 변수로 선언되지 않은 값이 있습니다: {', '.join(unknown)}")
    for name, value in (values or {}).items():
        if name in declared and value and (problem := value_error(declared[name], value)):
            errors.append(problem)
    return errors


def missing_values(
    variables: Sequence[UserVariable], values: Mapping[str, str] | None, mode: VariableInput
) -> list[str]:
    """입력 방식이 mode인 변수 중 값도 기본값도 없는 것."""
    return [
        v.name
        for v in variables
        if v.input is mode and not (values or {}).get(v.name) and not v.default
    ]


# ------------------------------------------------------------------ 상태
def target_status(
    task: BotTask,
    schedule: CohortSchedule,
    *,
    now: datetime,
    last_execution_status: ExecutionStatus | None,
) -> TargetStatus:
    today = business_date(now)
    if not task.is_message:
        if role_phase(schedule, today) is not None:
            return TargetStatus.IN_PROGRESS
        return TargetStatus.WAITING if today < schedule.start_date else TargetStatus.ENDED
    if task.schedule_type is BotTaskScheduleType.ONCE:
        if last_execution_status in RUNNING:
            return TargetStatus.IN_PROGRESS
        if last_execution_status is not None:
            return TargetStatus.ENDED
        if task.once_scheduled_at is not None and task.once_scheduled_at > now:
            return TargetStatus.WAITING
        return TargetStatus.ENDED
    return scheduled_status(task, schedule, today)


def scheduled_status(task: BotTask, schedule: CohortSchedule, day: date) -> TargetStatus:
    if task.send_until is not None and day > task.send_until:
        return TargetStatus.ENDED
    stages = set(task.send_stages or [])
    stage = cohort_stage(schedule, day)
    if stage in stages:
        return TargetStatus.IN_PROGRESS
    if any(STAGE_ORDER.index(s) > STAGE_ORDER.index(stage) for s in stages):
        return TargetStatus.WAITING
    return TargetStatus.ENDED


def next_runs(task: BotTask, *, now: datetime, count: int = NEXT_RUN_COUNT) -> list[datetime]:
    """기수 일정과 관계없는 다음 실행 시각 (cron 해석 확인용, 1회 작업은 하나)."""
    if task.schedule_type is BotTaskScheduleType.ONCE:
        at = task.once_scheduled_at
        return [at] if at is not None and at > now else []
    if not task.cron_expression:
        return []
    times = cron_times(task.cron_expression, now)
    return [next(times) for _ in range(count)]


def list_next_run(task: BotTask, *, active_target_count: int, now: datetime) -> datetime | None:
    """목록의 다음 실행 (G28): 일정 기준 첫 시각. 작업이 꺼졌거나 켜진 대상이 없으면 None."""
    if not task.is_active:
        return None
    if task.target_type is DiscordGuildType.COHORT:
        if active_target_count == 0:
            return None
    elif not task.guild_target_active:
        return None
    runs = next_runs(task, now=now, count=1)
    return runs[0] if runs else None


def next_send_at(task: BotTask, schedule: CohortSchedule, *, now: datetime) -> datetime | None:
    """이 기수에 다음으로 실행(발송)할 시각. 없으면 None."""
    if task.schedule_type is BotTaskScheduleType.ONCE:
        at = task.once_scheduled_at
        return at if at is not None and at > now else None
    if not task.cron_expression:
        return None
    times = cron_times(task.cron_expression, now)
    for _ in range(_NEXT_SEARCH_LIMIT):
        at = next(times)
        day = business_date(at)
        if not task.is_message:
            if role_phase(schedule, day) is not None:
                return at
            continue
        if task.send_until is not None and day > task.send_until:
            return None
        if scheduled_status(task, schedule, day) is TargetStatus.IN_PROGRESS:
            return at
    return None


def send_times_between(
    task: BotTask, schedule: CohortSchedule, *, start: datetime, end: datetime, limit: int = 500
) -> list[datetime]:
    """예약 메시지를 이 기수에 보낼 시각 중 start 초과 ~ end 이하 (발송 단계·종료일 반영)."""
    if task.schedule_type is BotTaskScheduleType.ONCE:
        at = task.once_scheduled_at
        return [at] if at is not None and start < at <= end else []
    if not task.cron_expression:
        return []
    found: list[datetime] = []
    times = cron_times(task.cron_expression, start)
    for _ in range(limit):
        at = next(times)
        if at > end:
            break
        if scheduled_status(task, schedule, business_date(at)) is TargetStatus.IN_PROGRESS:
            found.append(at)
    return found


def run_times_between(
    task: BotTask, schedule: CohortSchedule, *, start: datetime, end: datetime, limit: int = 500
) -> list[datetime]:
    """이 기수에 실행할 시각 중 start 초과 ~ end 이하 (과정 대시보드 G42).

    예약 메시지는 `send_times_between`, 역할부여는 역할부여 기간 안의 cron 시각."""
    if task.is_message:
        return send_times_between(task, schedule, start=start, end=end, limit=limit)
    if not task.cron_expression:
        return []
    found: list[datetime] = []
    times = cron_times(task.cron_expression, start)
    for _ in range(limit):
        at = next(times)
        if at > end:
            break
        if role_phase(schedule, business_date(at)) is not None:
            found.append(at)
    return found


# ------------------------------------------------------------------ 저장소
@dataclass(frozen=True, slots=True)
class TaskFilter:
    task_type: BotTaskType | None = None
    target_type: DiscordGuildType | None = None
    is_active: bool | None = None
    # 보이는 범위: None이면 제한 없음. 아니면 역할부여 작업 전체 + 이 기수(또는 이 과정의 기수)가
    # 대상인 메시지 작업
    visible_cohort_ids: frozenset[uuid.UUID] | None = None
    visible_bootcamp_ids: frozenset[uuid.UUID] = frozenset()
    include_guild_tasks: bool = True
    query: str | None = None  # 이름 부분 일치 (G28)


class BotTaskRepository(Protocol):
    async def get(self, task_id: int) -> BotTask | None: ...
    async def list_by_ids(self, task_ids: list[int]) -> list[BotTask]: ...
    async def add(self, task: BotTask) -> None: ...
    async def save(self, task: BotTask) -> None: ...
    async def delete(self, task: BotTask) -> None:
        """대상·실행 이력도 함께 지운다 (CASCADE)."""
        ...

    async def search(
        self, where: TaskFilter, *, limit: int, offset: int
    ) -> tuple[list[BotTask], int]: ...
    async def count_by_kind(self, where: TaskFilter) -> dict[str, int]:
        """종류·대상 필터만 뺀 탭별 건수 (G28): 역할부여(기수)·예약 메시지·수료생 서버."""
        ...

    async def has_running_executions(self, task_id: int) -> bool: ...
    async def list_active(self) -> list[BotTask]: ...
    async def list_guild_tasks(self, target_type: DiscordGuildType) -> list[BotTask]:
        """이 서버 종류를 대상으로 하는 작업 (꺼진 작업 포함)."""
        ...

    async def deactivate(self, task_ids: list[int]) -> None: ...
    async def latest_guild_executions(self, task_ids: list[int]) -> dict[int, LastExecution]:
        """서버 대상 작업별 마지막 실행 (대상 기수가 없는 실행)."""
        ...


class TaskTargetRepository(Protocol):
    async def list_by_task(self, task_id: int) -> list[TaskTarget]: ...
    async def list_by_tasks(self, task_ids: list[int]) -> list[TaskTarget]: ...
    async def list_by_cohort(self, cohort_id: uuid.UUID) -> list[TaskTarget]: ...
    async def get(self, task_id: int, cohort_id: uuid.UUID) -> TaskTarget | None: ...
    async def add_many(self, targets: list[TaskTarget]) -> None: ...
    async def save(self, target: TaskTarget) -> None: ...
    async def delete(self, target: TaskTarget) -> None: ...
    async def has_running_executions(self, target_id: int) -> bool: ...
    async def latest_executions(self, targets: list[TaskTarget]) -> dict[int, LastExecution]: ...
    async def deactivate(self, target_ids: list[int]) -> None: ...
