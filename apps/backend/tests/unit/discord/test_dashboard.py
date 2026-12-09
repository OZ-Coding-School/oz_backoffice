"""디스코드 대시보드 집계 (DB-10a, 원본 dashboard 서비스 규칙)."""

import uuid
from datetime import UTC, date, datetime, timedelta

import pytest

from app.contexts.discord.domain.dashboard import (
    AutomationKind,
    CohortEventKind,
    CohortRun,
    PeriodState,
    RoleRun,
    cohort_events,
    cohort_view_from,
    cohort_view_start,
    last_finished,
    outcome_daily,
    phase_rows,
    role_daily,
    role_events,
    role_numbers,
    role_period_end,
    stage_counts,
    today_numbers,
)
from app.contexts.discord.domain.enums import (
    BotTaskScheduleType,
    BotTaskType,
    CohortStage,
    ExecutionStatus,
)
from app.contexts.discord.domain.schedule import CohortSchedule, RolePhase
from app.contexts.discord.domain.tasks import BotTask, run_times_between, send_times_between

pytestmark = pytest.mark.unit

A, B = uuid.uuid4(), uuid.uuid4()
DONE, FAILED = ExecutionStatus.COMPLETED, ExecutionStatus.FAILED


def _run(cohort: uuid.UUID, status: ExecutionStatus, at: datetime, **result: int) -> RoleRun:
    return RoleRun(id=uuid.uuid4(), cohort_id=cohort, status=status, result=result, created_at=at)


def _at(day: int, hour: int = 3) -> datetime:
    return datetime(2026, 12, day, hour, tzinfo=UTC)  # 서울 같은 날 12시


SCHEDULE = CohortSchedule(
    start_date=date(2026, 12, 10),
    end_date=date(2027, 5, 31),
    recruitment_start_date=date(2026, 12, 1),
)


def test_role_numbers_sum_period_and_latest_completed_per_cohort() -> None:
    runs = [
        _run(A, DONE, _at(1), granted_count=3, target_count=10, matched_count=8, unmatched_count=2),
        _run(B, DONE, _at(1), granted_count=1, target_count=5, matched_count=5, unmatched_count=0),
        _run(
            A, DONE, _at(2), granted_count=2, target_count=12, matched_count=11, unmatched_count=1
        ),
        _run(A, FAILED, _at(3), granted_count=99),
    ]
    numbers = role_numbers(runs)
    assert (numbers.executions, numbers.granted, numbers.failed_executions) == (4, 6, 1)
    # 기수별 마지막 완료 실행(A는 2일, B는 1일)의 합
    assert (numbers.target_count, numbers.matched_count, numbers.unmatched_count) == (17, 16, 1)
    assert numbers.last_executed_at == _at(3)
    assert numbers.last_status is FAILED


def test_role_numbers_without_completed_runs() -> None:
    empty = role_numbers([])
    assert (empty.executions, empty.target_count, empty.last_status) == (0, None, None)
    only_failed = role_numbers([_run(A, FAILED, _at(1))])
    assert only_failed.unmatched_count is None
    # 숫자가 아닌 값(bool 포함)은 0으로 본다
    assert role_numbers([_run(A, DONE, _at(1), granted_count=True)]).granted == 0


def test_role_daily_fills_every_day() -> None:
    runs = [
        _run(A, DONE, _at(1), granted_count=2, unmatched_count=3),
        _run(A, DONE, _at(1, 5), granted_count=1, unmatched_count=1),
        _run(A, FAILED, _at(3)),
    ]
    days = role_daily(runs, [date(2026, 12, d) for d in (1, 2, 3)])
    assert [(d.executions, d.granted, d.failed_executions, d.unmatched_count) for d in days] == [
        (2, 3, 0, 1),
        (0, 0, 0, None),
        (1, 0, 1, None),
    ]


def test_run_day_is_seoul_date() -> None:
    assert _run(A, DONE, datetime(2026, 12, 1, 15, 30, tzinfo=UTC)).day == date(2026, 12, 2)


def test_phase_rows_states_and_runs() -> None:
    runs = [_run(A, DONE, _at(5), granted_count=1), _run(A, DONE, _at(11), granted_count=4)]
    rows = phase_rows(SCHEDULE, date(2026, 12, 1), runs, today=date(2026, 12, 12))
    basecamp, course = rows
    assert (basecamp.phase, basecamp.start_date, basecamp.end_date) == (
        RolePhase.BASECAMP,
        date(2026, 12, 1),
        date(2026, 12, 9),
    )
    assert basecamp.state is PeriodState.ENDED
    assert basecamp.numbers.granted == 1
    assert (course.phase, course.end_date, course.state) == (
        RolePhase.COURSE,
        date(2026, 12, 23),
        PeriodState.ACTIVE,
    )
    assert course.numbers.granted == 4
    upcoming = phase_rows(SCHEDULE, date(2026, 12, 1), [], today=date(2026, 11, 30))
    assert [r.state for r in upcoming] == [PeriodState.UPCOMING, PeriodState.UPCOMING]
    assert role_period_end(SCHEDULE) == date(2026, 12, 23)


def test_cohort_view_start_without_recruitment_date() -> None:
    schedule = CohortSchedule(start_date=date(2026, 12, 10), end_date=date(2027, 5, 31))
    assert cohort_view_from(schedule) == date(2026, 10, 11)  # 개강 60일 전부터 읽는다
    runs = [_run(A, DONE, _at(1))]
    assert cohort_view_start(schedule, runs, date(2026, 12, 5)) == date(2026, 12, 1)
    assert cohort_view_start(schedule, [], date(2026, 12, 5)) == date(2026, 12, 5)
    assert cohort_view_start(schedule, [], date(2026, 12, 20)) == date(2026, 12, 10)
    assert cohort_view_start(SCHEDULE, runs, date(2026, 12, 5)) == date(2026, 12, 1)


def test_stage_counts_ignore_finished() -> None:
    today = date(2026, 12, 5)
    schedules = [
        SCHEDULE,  # 모집/베이스캠프
        CohortSchedule(start_date=date(2027, 1, 1), end_date=date(2027, 6, 1),
                       recruitment_start_date=date(2026, 12, 20)),  # 준비
        CohortSchedule(start_date=date(2026, 11, 1), end_date=date(2027, 3, 1)),  # 진행 중
        CohortSchedule(start_date=date(2026, 6, 1), end_date=date(2026, 12, 1)),  # 종료
    ]  # fmt: skip
    counts = stage_counts(schedules, today)
    assert (counts.total, counts.preparing, counts.recruiting, counts.in_progress) == (3, 1, 1, 1)
    assert CohortStage.FINISHED.value == "FINISHED"


def test_cohort_events_between_today_and_until() -> None:
    events = cohort_events([(A, SCHEDULE)], date(2026, 12, 1), date(2026, 12, 10))
    assert [(e.kind, e.date) for e in events] == [
        (CohortEventKind.RECRUITMENT_START, date(2026, 12, 1)),
        (CohortEventKind.START, date(2026, 12, 10)),
    ]
    assert cohort_events([(A, SCHEDULE)], date(2026, 12, 2), date(2026, 12, 9)) == []


def test_role_events() -> None:
    before = role_events(SCHEDULE, date(2026, 11, 28), date(2026, 12, 1))
    assert [(e.kind, e.date, e.phase) for e in before] == [
        (AutomationKind.ROLE_PERIOD_START, date(2026, 12, 1), RolePhase.BASECAMP)
    ]
    switch = role_events(SCHEDULE, date(2026, 12, 9), date(2026, 12, 10))
    assert [(e.kind, e.date) for e in switch] == [
        (AutomationKind.ROLE_PHASE_SWITCH, date(2026, 12, 10))
    ]
    end = role_events(SCHEDULE, date(2026, 12, 23), date(2026, 12, 30))
    assert [(e.kind, e.date) for e in end] == [(AutomationKind.ROLE_PERIOD_END, date(2026, 12, 23))]
    # 오늘 시작한 기간은 시작 일정으로 다시 보이지 않는다
    assert role_events(SCHEDULE, date(2026, 12, 1), date(2026, 12, 2)) == []


def _message(**fields: object) -> BotTask:
    base: dict[str, object] = {
        "name": "공지",
        "task_type": BotTaskType.RESERVATION_MESSAGE,
        "schedule_type": BotTaskScheduleType.CRON,
        "cron_expression": "0 9 * * *",
        "message_body": "안녕",
        "target_channel_name": "공지",
        "send_stages": [CohortStage.RECRUITING],
    }
    return BotTask(**(base | fields))  # type: ignore[arg-type]  # 테스트용 조합


def test_send_times_between_follows_stages() -> None:
    start = datetime(2026, 12, 7, 0, tzinfo=UTC)  # 서울 12/7 9시
    end = start + timedelta(days=5)
    times = send_times_between(_message(), SCHEDULE, start=start, end=end)
    # 서울 9시 발송: 12/8·12/9는 모집 단계, 12/10부터 진행 중이라 빠진다
    # (12/7 9시는 start와 같아 제외)
    assert times == [datetime(2026, 12, d, 0, tzinfo=UTC) for d in (8, 9)]
    once = _message(
        schedule_type=BotTaskScheduleType.ONCE,
        cron_expression=None,
        send_stages=None,
        once_scheduled_at=start + timedelta(hours=1),
    )
    assert send_times_between(once, SCHEDULE, start=start, end=end) == [start + timedelta(hours=1)]
    assert send_times_between(once, SCHEDULE, start=end, end=end + timedelta(days=1)) == []


# ------------------------------------------------------------------ 과정 대시보드 (G42)
def _cohort_run(
    task_id: int,
    status: ExecutionStatus,
    at: datetime,
    *,
    cohort: uuid.UUID = A,
    created: datetime | None = None,
    progress: datetime | None = None,
) -> CohortRun:
    return CohortRun(
        id=uuid.uuid4(),
        bot_task_id=task_id,
        task_type=BotTaskType.ROLE_AUTOMATION,
        cohort_id=cohort,
        status=status,
        failure_reason=None,
        scheduled_at=at,
        created_at=created or at,
        started_at=created or at,
        progress_at=progress,
    )


def test_last_finished_and_outcomes() -> None:
    runs = [
        _cohort_run(1, FAILED, _at(3)),
        _cohort_run(1, DONE, _at(4)),  # 실패 뒤 성공 → 마지막은 성공
        _cohort_run(2, DONE, _at(3)),
        _cohort_run(2, FAILED, _at(4)),
        _cohort_run(2, ExecutionStatus.PENDING, _at(5)),  # 끝나지 않은 실행은 빼고 본다
    ]
    latest = last_finished(runs)
    assert latest[(1, A)].status is DONE
    assert latest[(2, A)].status is FAILED
    days = [date(2026, 12, d) for d in (3, 4, 5)]
    assert [(d.completed, d.failed) for d in outcome_daily(runs, days)] == [(1, 1), (1, 1), (0, 0)]
    numbers = today_numbers(runs, scheduled=3)
    assert (numbers.completed, numbers.failed, numbers.running, numbers.scheduled) == (2, 2, 1, 3)


def test_stale_runs() -> None:
    now = _at(5, 3)
    pending = _cohort_run(1, ExecutionStatus.PENDING, now, created=now - timedelta(minutes=10))
    fresh = _cohort_run(1, ExecutionStatus.PENDING, now, created=now - timedelta(minutes=9))
    assert pending.is_stale(now)
    assert not fresh.is_stale(now)
    started = now - timedelta(minutes=30)
    running = _cohort_run(1, ExecutionStatus.IN_PROGRESS, started, created=started)
    assert running.is_stale(now)  # 진행 갱신이 없으면 시작 시각 기준
    reported = _cohort_run(
        1,
        ExecutionStatus.IN_PROGRESS,
        started,
        created=started,
        progress=now - timedelta(minutes=2),
    )
    assert not reported.is_stale(now)
    assert not _cohort_run(1, FAILED, started, created=started).is_stale(now)


def test_run_times_between_role_period() -> None:
    task = _message(
        task_type=BotTaskType.ROLE_AUTOMATION,
        cron_expression="0 * * * *",
        message_body=None,
        target_channel_name=None,
        send_stages=None,
    )
    # 역할부여 기간: 모집 시작일(12/1)부터 개강 후 14일째(12/23)까지
    start = datetime(2026, 12, 23, 13, 30, tzinfo=UTC)  # 서울 12/23 22시 30분
    times = run_times_between(task, SCHEDULE, start=start, end=start + timedelta(hours=3))
    assert times == [datetime(2026, 12, 23, 14, tzinfo=UTC)]  # 서울 23시만, 24일부터는 기간 밖
    message = _message()
    assert run_times_between(
        message,
        SCHEDULE,
        start=datetime(2026, 12, 7, tzinfo=UTC),
        end=datetime(2026, 12, 8, tzinfo=UTC),
    ) == [datetime(2026, 12, 8, tzinfo=UTC)]
