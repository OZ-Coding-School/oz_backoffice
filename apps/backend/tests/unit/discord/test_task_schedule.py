"""기수 단계·역할부여 단계·작업 상태·다음 실행 (DB-6a, decisions G5·G14). 원본 테스트를 옮겨서."""

from datetime import date, datetime

import pytest

from app.contexts.discord.domain.enums import (
    BotTaskScheduleType,
    BotTaskType,
    CohortStage,
    ExecutionStatus,
)
from app.contexts.discord.domain.schedule import (
    CohortSchedule,
    RolePhase,
    cohort_stage,
    role_phase,
)
from app.contexts.discord.domain.tasks import (
    BotTask,
    TargetStatus,
    next_runs,
    next_send_at,
    target_status,
    task_errors,
)
from app.shared.time import KST

pytestmark = pytest.mark.unit

SCHEDULE = CohortSchedule(
    start_date=date(2026, 3, 2), end_date=date(2026, 8, 28), recruitment_start_date=date(2026, 1, 5)
)


def _at(day: date, hour: int = 10) -> datetime:
    return datetime(day.year, day.month, day.day, hour, tzinfo=KST)


@pytest.mark.parametrize(
    ("day", "stage"),
    [
        (date(2026, 1, 1), CohortStage.PREPARING),
        (date(2026, 1, 5), CohortStage.RECRUITING),  # 모집 시작일
        (date(2026, 3, 1), CohortStage.RECRUITING),  # 개강 전날까지 모집/베이스캠프 (G5)
        (date(2026, 3, 2), CohortStage.IN_PROGRESS),
        (date(2026, 8, 28), CohortStage.IN_PROGRESS),
        (date(2026, 8, 29), CohortStage.FINISHED),
    ],
)
def test_cohort_stage(day: date, stage: CohortStage) -> None:
    assert cohort_stage(SCHEDULE, day) == stage


def test_no_recruitment_date_means_recruiting_before_start() -> None:
    """G14: 모집 시작일이 없으면 개강 전 전체가 모집/베이스캠프 (준비 없음)."""
    schedule = CohortSchedule(start_date=date(2026, 3, 2), end_date=date(2026, 8, 28))
    assert cohort_stage(schedule, date(2025, 1, 1)) == CohortStage.RECRUITING
    assert role_phase(schedule, date(2025, 1, 1)) == RolePhase.BASECAMP


@pytest.mark.parametrize(
    ("day", "phase"),
    [
        (date(2026, 1, 4), None),  # 모집 시작 전
        (date(2026, 1, 5), RolePhase.BASECAMP),
        (date(2026, 3, 1), RolePhase.BASECAMP),
        (date(2026, 3, 2), RolePhase.COURSE),
        (date(2026, 3, 15), RolePhase.COURSE),  # 개강일부터 14일
        (date(2026, 3, 16), None),
    ],
)
def test_role_phase(day: date, phase: RolePhase | None) -> None:
    assert role_phase(SCHEDULE, day) == phase


def _role(**overrides: object) -> BotTask:
    values: dict[str, object] = {
        "name": "역할부여",
        "task_type": BotTaskType.ROLE_AUTOMATION,
        "schedule_type": BotTaskScheduleType.CRON,
        "cron_expression": "0 10 * * *",
        **overrides,
    }
    return BotTask(**values)  # type: ignore[arg-type]


def _message(**overrides: object) -> BotTask:
    values: dict[str, object] = {
        "name": "만족도",
        "task_type": BotTaskType.RESERVATION_MESSAGE,
        "schedule_type": BotTaskScheduleType.CRON,
        "cron_expression": "0 10 * * FRI",
        "message_body": "{기수} 만족도",
        "target_channel_name": "공지",
        "send_stages": [CohortStage.IN_PROGRESS],
        **overrides,
    }
    return BotTask(**values)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("day", "status"),
    [
        (date(2026, 1, 1), TargetStatus.WAITING),
        (date(2026, 2, 1), TargetStatus.IN_PROGRESS),
        (date(2026, 3, 10), TargetStatus.IN_PROGRESS),
        (date(2026, 4, 1), TargetStatus.ENDED),
    ],
)
def test_role_status(day: date, status: TargetStatus) -> None:
    assert target_status(_role(), SCHEDULE, now=_at(day), last_execution_status=None) == status


def test_once_message_status() -> None:
    task = _message(
        schedule_type=BotTaskScheduleType.ONCE,
        cron_expression=None,
        send_stages=None,
        once_scheduled_at=_at(date(2026, 3, 10)),
    )
    now = _at(date(2026, 3, 9))
    assert (
        target_status(task, SCHEDULE, now=now, last_execution_status=None) == TargetStatus.WAITING
    )
    running = target_status(task, SCHEDULE, now=now, last_execution_status=ExecutionStatus.PENDING)
    assert running == TargetStatus.IN_PROGRESS
    done = target_status(task, SCHEDULE, now=now, last_execution_status=ExecutionStatus.COMPLETED)
    assert done == TargetStatus.ENDED
    late = target_status(task, SCHEDULE, now=_at(date(2026, 3, 11)), last_execution_status=None)
    assert late == TargetStatus.ENDED


def test_scheduled_message_status_and_until() -> None:
    task = _message(send_until=date(2026, 6, 30))
    status = target_status(task, SCHEDULE, now=_at(date(2026, 2, 1)), last_execution_status=None)
    assert status == TargetStatus.WAITING  # 진행 중 단계가 아직 오지 않음
    status = target_status(task, SCHEDULE, now=_at(date(2026, 5, 1)), last_execution_status=None)
    assert status == TargetStatus.IN_PROGRESS
    status = target_status(task, SCHEDULE, now=_at(date(2026, 7, 1)), last_execution_status=None)
    assert status == TargetStatus.ENDED  # 발송 종료일 지남


def test_next_send_at_follows_stage_and_cron() -> None:
    # 매주 금요일 10시, 진행 중 단계에만: 2월에 보면 개강(3/2) 뒤 첫 금요일 3/6
    task = _message()
    assert next_send_at(task, SCHEDULE, now=_at(date(2026, 2, 1))) == _at(date(2026, 3, 6))
    # 역할부여 매일 10시: 모집 시작 전이면 모집 시작일 10시
    assert next_send_at(_role(), SCHEDULE, now=_at(date(2026, 1, 1))) == _at(date(2026, 1, 5))


def test_next_runs_five() -> None:
    runs = next_runs(_role(cron_expression="0 9 * * MON"), now=_at(date(2026, 3, 2), 12))
    assert [r.astimezone(KST).date() for r in runs] == [
        date(2026, 3, 9),
        date(2026, 3, 16),
        date(2026, 3, 23),
        date(2026, 3, 30),
        date(2026, 4, 6),
    ]
    assert all(r.astimezone(KST).hour == 9 for r in runs)


@pytest.mark.parametrize(
    ("task", "error"),
    [
        (_role(cron_expression=None), "반복(CRON) 작업은 cron 식만 지정해야 합니다."),
        (_role(cron_expression="매일"), "cron 식 형식이 올바르지 않습니다."),
        (
            _role(schedule_type=BotTaskScheduleType.ONCE, cron_expression=None),
            "1회(ONCE) 작업은 실행 시각만 지정해야 합니다.",
        ),
        (_role(message_body="본문"), "역할부여 작업에는 메시지 설정을 지정할 수 없습니다."),
        (_message(target_channel_name=None), "예약 메시지는 보낼 채널 이름이 필요합니다."),
        (_message(send_stages=None), "스케줄링 메시지는 보낼 기수 단계를 하나 이상 골라야 합니다."),
        (
            _message(
                schedule_type=BotTaskScheduleType.ONCE,
                cron_expression=None,
                once_scheduled_at=_at(date(2026, 3, 2)),
            ),
            "단건 메시지에는 기수 단계를 지정할 수 없습니다.",
        ),
    ],
)
def test_task_errors(task: BotTask, error: str) -> None:
    assert error in task_errors(task)
