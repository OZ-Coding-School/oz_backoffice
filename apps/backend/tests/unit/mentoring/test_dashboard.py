"""멘토링 대시보드 집계 (A122, 기존 툴 진행 현황)."""

import uuid
from datetime import UTC, date, datetime, timedelta

import pytest

from app.contexts.academy.domain.entities import Student
from app.contexts.mentoring.application.dashboard_queries import DashboardQueries
from app.contexts.mentoring.domain.balance import BalanceAccount
from app.contexts.mentoring.domain.dashboard import StatusCounts, build_dashboard
from app.contexts.mentoring.domain.enums import MentoringSessionStatus
from app.contexts.mentoring.domain.request import MentoringRequest
from app.contexts.mentoring.domain.session import MentoringSession
from app.contexts.mentoring.domain.settings import CohortMentoringSettings
from app.contexts.mentoring.domain.team import MentoringTeam
from app.core.clock import FixedClock
from app.shared.ids import new_id
from tests.factories.academy import make_student
from tests.fakes.mentoring import (
    InMemoryBalanceAccountRepository,
    InMemoryCohortMentorRepository,
    InMemoryRequestRepository,
    InMemorySessionRepository,
    InMemorySettingsRepository,
    InMemoryTeamRepository,
)

pytestmark = pytest.mark.unit

NOW = datetime(2026, 11, 20, 3, tzinfo=UTC)


def _session(
    mentor_id: uuid.UUID, starts_at: datetime, status: MentoringSessionStatus
) -> MentoringSession:
    s = MentoringSession(
        mentor_id=mentor_id,
        request_id=new_id(),
        starts_at=starts_at,
        ends_at=starts_at + timedelta(hours=1),
        title="제목",
        topic="주제",
    )
    s.status = status
    return s


def test_status_counts_total_and_rate() -> None:
    c = StatusCounts()
    assert (c.total, c.completion_rate) == (0, 0)
    for st in (
        MentoringSessionStatus.SCHEDULED,
        MentoringSessionStatus.IN_PROGRESS,
        MentoringSessionStatus.COMPLETED,
        MentoringSessionStatus.NO_SHOW,
        MentoringSessionStatus.CANCELED,
    ):
        c.add(st)
    # 예정은 진행 중 포함, 합계는 취소 제외, 완료율 = 1/4 = 25%
    assert (c.scheduled, c.completed, c.no_show, c.canceled, c.total) == (2, 1, 1, 1, 4)
    assert c.completion_rate == 25


def test_build_dashboard_mentors_days_unrecorded_and_balances() -> None:
    a, b, idle = new_id(), new_id(), new_id()
    sessions = [
        _session(a, datetime(2026, 11, 3, 5, tzinfo=UTC), MentoringSessionStatus.COMPLETED),
        _session(
            a, datetime(2026, 11, 3, 15, 30, tzinfo=UTC), MentoringSessionStatus.NO_SHOW
        ),  # 11/4 KST
        _session(
            a, datetime(2026, 11, 19, 5, tzinfo=UTC), MentoringSessionStatus.SCHEDULED
        ),  # 지남 → 미제출
        _session(
            b, datetime(2026, 11, 25, 5, tzinfo=UTC), MentoringSessionStatus.SCHEDULED
        ),  # 앞으로
        _session(b, datetime(2026, 11, 10, 5, tzinfo=UTC), MentoringSessionStatus.CANCELED),
    ]
    start, until = date(2026, 9, 1), date(2027, 2, 28)
    student_account = BalanceAccount(
        student_id=new_id(),
        valid_from=start,
        valid_until=until,
        total_minutes=240,
        held_minutes=60,
        used_minutes=60,
    )
    team_account = BalanceAccount(
        team_id=new_id(), valid_from=start, valid_until=until, total_minutes=480, used_minutes=180
    )
    d = build_dashboard(
        sessions=sessions,
        cohort_totals={a: 10, b: 4},
        assigned_mentor_ids=[a, idle],
        pending_requests=2,
        accounts=[student_account, team_account],
        now=NOW,
    )
    assert (
        d.summary.total,
        d.summary.completed,
        d.summary.canceled,
        d.summary.completion_rate,
    ) == (4, 1, 1, 25)
    assert (d.pending_requests, d.unrecorded) == (2, 1)
    # 누적 많은 순, 배정됐지만 세션 없는 멘토도 0으로
    assert [(m.mentor_id, m.month.total, m.cohort_total) for m in d.mentors] == [
        (a, 3, 10),
        (b, 1, 4),
        (idle, 0, 0),
    ]
    # 날짜는 KST 기준 (15:30 UTC는 다음 날)
    assert {k: v.total for k, v in d.days.items()} == {
        date(2026, 11, 3): 1,
        date(2026, 11, 4): 1,
        date(2026, 11, 10): 0,
        date(2026, 11, 19): 1,
        date(2026, 11, 25): 1,
    }
    assert d.days[date(2026, 11, 10)].canceled == 1
    assert (d.one_on_one.account_count, d.one_on_one.remaining_minutes) == (1, 120)
    assert (d.team.account_count, d.team.total_minutes, d.team.remaining_minutes) == (1, 480, 300)


def test_days_filter_by_mentor() -> None:
    a, b = new_id(), new_id()
    sessions = [
        _session(a, datetime(2026, 11, 3, 5, tzinfo=UTC), MentoringSessionStatus.COMPLETED),
        _session(b, datetime(2026, 11, 4, 5, tzinfo=UTC), MentoringSessionStatus.COMPLETED),
    ]
    d = build_dashboard(
        sessions=sessions,
        cohort_totals={},
        assigned_mentor_ids=[],
        pending_requests=0,
        accounts=[],
        now=NOW,
        day_mentor_id=b,
    )
    # 달력만 거르고 요약·멘토별은 그대로 (A123)
    assert list(d.days) == [date(2026, 11, 4)]
    assert (d.summary.total, len(d.mentors)) == (2, 2)


class _Roster:
    def __init__(self, students: list[Student]) -> None:
        self.students = students

    async def enrolled_in_cohort(self, cohort_id: uuid.UUID) -> list[Student]:
        return [s for s in self.students if s.cohort_id == cohort_id]


async def test_todos_groups() -> None:
    """할 일 (A123): 기록 미제출·남은 시간 부족·시간 미지급·팀 미배정·녹화 정리 실패."""
    cohort_id, mentor_id = new_id(), new_id()
    low, none_yet, member = (
        make_student(cohort_id=cohort_id, name="가수강"),
        make_student(cohort_id=cohort_id, name="나수강"),
        make_student(cohort_id=cohort_id, name="다수강"),
    )
    requests = InMemoryRequestRepository()
    sessions = InMemorySessionRepository(requests)
    sessions.cohort_of_student = {s.id: cohort_id for s in (low, none_yet, member)}
    teams = InMemoryTeamRepository()
    alpha = MentoringTeam(
        cohort_id=cohort_id, team_number=1, mentor_id=mentor_id, member_ids=[member.id]
    )
    beta = MentoringTeam(cohort_id=cohort_id, team_number=2, mentor_id=mentor_id)
    for t in (alpha, beta):
        await teams.add(t)
    accounts = InMemoryBalanceAccountRepository()
    start, until = date(2026, 9, 1), date(2027, 2, 28)
    await accounts.add(
        BalanceAccount(
            student_id=low.id,
            total_minutes=60,
            used_minutes=30,
            valid_from=start,
            valid_until=until,
        )
    )
    await accounts.add(
        BalanceAccount(student_id=member.id, total_minutes=240, valid_from=start, valid_until=until)
    )
    await accounts.add(
        BalanceAccount(
            team_id=beta.id,
            total_minutes=60,
            used_minutes=50,
            valid_from=date(2026, 1, 1),
            valid_until=date(2026, 3, 1),
        )
    )  # 만료된 계좌는 부족으로 보지 않는다
    settings = InMemorySettingsRepository(
        CohortMentoringSettings(
            cohort_id=cohort_id, allow_1_on_1=True, allow_team_mentoring=True, allowed_duration=60
        )
    )

    async def add_session(student: Student, starts_at: datetime) -> MentoringSession:
        request = MentoringRequest(
            requester_id=student.id,
            mentor_id=mentor_id,
            topic="주제",
            detail="내용",
            desired_times=[starts_at],
            duration=60,
        )
        await requests.add(request)
        session = MentoringSession(
            mentor_id=mentor_id,
            request_id=request.id,
            starts_at=starts_at,
            ends_at=starts_at + timedelta(hours=1),
            title="제목",
            topic="주제",
        )
        await sessions.add(session)
        return session

    unrecorded = await add_session(low, NOW - timedelta(days=1))
    await add_session(low, NOW + timedelta(days=1))  # 앞으로 → 미제출 아님
    failed = await add_session(member, NOW - timedelta(days=3))
    failed.submit_completed(duration=60, topic="주제", summary="요약", now=NOW)
    await sessions.save(failed)
    sessions.failed_artifact_sessions = {failed.id}

    queries = DashboardQueries(
        sessions=sessions,
        requests=requests,
        assignments=InMemoryCohortMentorRepository(),
        accounts=accounts,
        teams=teams,
        settings=settings,
        roster=_Roster([low, none_yet, member]),
        clock=FixedClock(NOW),
    )
    todos = await queries.todos(cohort_id)
    assert [s.id for s in todos.unrecorded.items] == [unrecorded.id]
    assert [(o.kind, o.name, o.remaining_minutes) for o in todos.low_balance.items] == [
        ("STUDENT", "가수강", 30)
    ]
    assert sorted((o.kind, o.name) for o in todos.ungranted.items) == [
        ("STUDENT", "나수강"),
        ("TEAM", "1팀"),
    ]
    assert [s.name for s in todos.unassigned.items] == ["가수강", "나수강"]
    assert [s.id for s in todos.recording_failed.items] == [failed.id]

    # 팀 멘토링을 허용하지 않으면 팀 미지급·팀 미배정은 없다
    settings.items[cohort_id] = CohortMentoringSettings(cohort_id=cohort_id, allow_1_on_1=True)
    todos = await queries.todos(cohort_id)
    assert [(o.kind, o.name) for o in todos.ungranted.items] == [("STUDENT", "나수강")]
    assert todos.unassigned.total == 0
