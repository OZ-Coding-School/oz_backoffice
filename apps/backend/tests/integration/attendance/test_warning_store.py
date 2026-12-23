"""1회 초과 경고 결정 저장소 (재설계 R-3b, decisions T88)."""

import uuid
from datetime import UTC, date, datetime, timedelta

import pytest

from app.contexts.academy.infrastructure.repositories import TortoiseStudentRepository
from app.contexts.attendance.domain.enums import (
    BreakEndReason,
    BreakKind,
    HistoryType,
    WarningDecision,
)
from app.contexts.attendance.domain.warning import AUTO_NO_SANCTION_REASON
from app.contexts.attendance.infrastructure.models import (
    AttendanceBreakModel,
    AttendanceHistoryModel,
)
from app.contexts.attendance.infrastructure.repositories import (
    TortoiseHistoryStore,
    TortoiseWarningStore,
)
from tests.factories.academy import create_cohort, make_student
from tests.factories.educator import create_user

pytestmark = pytest.mark.integration

DAY = date(2026, 12, 10)
NOW = datetime(2026, 12, 10, 5, 0, tzinfo=UTC)  # 14:00 KST
STORE = TortoiseWarningStore()


async def _owner() -> tuple[uuid.UUID, uuid.UUID]:
    cohort_id = (await create_cohort()).id
    student = make_student(cohort_id=cohort_id)
    await TortoiseStudentRepository().add(student)
    return cohort_id, student.id


async def _over_limit(
    owner: tuple[uuid.UUID, uuid.UUID],
    *,
    day: date = DAY,
    decision: WarningDecision = WarningDecision.PENDING,
    hours: int = 0,
) -> tuple[uuid.UUID, uuid.UUID]:
    """(휴식 id, 1회 초과 히스토리 id)"""
    start = datetime.combine(day, NOW.timetz()) - timedelta(hours=hours + 1)
    row = await AttendanceBreakModel.create(
        cohort_id=owner[0],
        student_id=owner[1],
        attend_date=day,
        kind=BreakKind.CAMERA_OFF,
        started_at=start,
        ended_at=start + timedelta(minutes=30),
        end_reason=BreakEndReason.RETURNED,
        minutes=30,
        over_limit_at=start + timedelta(minutes=15),
        warning_decision=decision,
    )
    history = await AttendanceHistoryModel.create(
        cohort_id=owner[0],
        student_id=owner[1],
        attend_date=day,
        type=HistoryType.BREAK_OVER_LIMIT,
        occurred_at=start + timedelta(minutes=15),
        attendance_break_id=row.id,
    )
    return row.id, history.id


async def test_target_of_over_limit_break_only_in_cohort() -> None:
    owner = await _owner()
    break_id, history_id = await _over_limit(owner)
    target = await STORE.lock_target(owner[0], break_id)
    assert target is not None
    assert (target.cohort_id, target.student_id, target.attend_date) == (owner[0], owner[1], DAY)
    assert target.history_id == history_id
    assert target.interval.warning_decision is WarningDecision.PENDING
    assert await STORE.get_target(owner[0], break_id) == target
    assert await STORE.get_target(uuid.uuid4(), break_id) is None
    assert await STORE.lock_target(owner[0], uuid.uuid4()) is None


async def test_decide_only_once_and_counts_warning() -> None:
    owner = await _owner()
    actor = await create_user()
    break_id, _ = await _over_limit(owner)
    await STORE.decide(break_id, WarningDecision.WARNED, "사유", actor_id=actor.id, at=NOW)
    await STORE.decide(break_id, WarningDecision.NO_SANCTION, "다시", actor_id=None, at=NOW)
    row = await AttendanceBreakModel.get(id=break_id)
    assert (row.warning_decision, row.warning_reason, row.decided_at) == (
        WarningDecision.WARNED,
        "사유",
        NOW,
    )
    assert row.decided_by_id == actor.id  # type: ignore[attr-defined]
    target = await STORE.get_target(owner[0], break_id)
    assert target is not None
    assert target.interval.decided_by_id == actor.id
    count = await TortoiseHistoryStore().warning_count(owner[1], date(2026, 12, 1), DAY)
    assert count == 1


async def test_outing_target_once_a_day() -> None:
    owner = await _owner()
    first, _ = await _over_limit(owner)
    second, _ = await _over_limit(owner, hours=2)
    for break_id in (first, second):
        target = await STORE.get_target(owner[0], break_id)
        assert target is not None
        assert await STORE.add_outing_target(target, NOW) is (break_id == first)
    rows = await AttendanceHistoryModel.filter(type=HistoryType.OUTING_TARGET)
    assert [(r.attendance_break_id, r.attend_date) for r in rows] == [(first, DAY)]  # type: ignore[attr-defined]


async def test_expire_pending_of_past_days() -> None:
    owner = await _owner()
    old, old_history = await _over_limit(owner, day=DAY - timedelta(days=1))
    today, _ = await _over_limit(owner)
    decided, _ = await _over_limit(
        owner, day=DAY - timedelta(days=1), decision=WarningDecision.WARNED, hours=2
    )
    at = NOW + timedelta(hours=1)
    assert await STORE.expire_pending(DAY, AUTO_NO_SANCTION_REASON, at) == [old_history]
    row = await AttendanceBreakModel.get(id=old)
    assert (row.warning_decision, row.warning_reason, row.decided_at) == (
        WarningDecision.NO_SANCTION,
        AUTO_NO_SANCTION_REASON,
        at,
    )
    assert row.decided_by_id is None  # type: ignore[attr-defined]
    assert (await AttendanceBreakModel.get(id=today)).warning_decision is WarningDecision.PENDING
    assert (await AttendanceBreakModel.get(id=decided)).warning_decision is WarningDecision.WARNED
    assert await STORE.expire_pending(DAY, AUTO_NO_SANCTION_REASON, at) == []
