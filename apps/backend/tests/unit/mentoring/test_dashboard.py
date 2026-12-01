"""멘토링 대시보드 집계 (A122, 기존 툴 진행 현황)."""

import uuid
from datetime import UTC, date, datetime, timedelta

import pytest

from app.contexts.mentoring.domain.balance import BalanceAccount
from app.contexts.mentoring.domain.dashboard import StatusCounts, build_dashboard
from app.contexts.mentoring.domain.enums import MentoringSessionStatus
from app.contexts.mentoring.domain.session import MentoringSession
from app.shared.ids import new_id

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
