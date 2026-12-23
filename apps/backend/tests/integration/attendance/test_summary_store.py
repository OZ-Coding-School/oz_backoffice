"""종료 요약·미퇴실 공유 값 조회 (재설계 R-4, decisions T89)."""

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
from app.contexts.attendance.domain.summaries import AbsenceRow, OutingRow, PendingRow
from app.contexts.attendance.infrastructure.models import (
    AttendanceBreakModel,
    AttendanceDayModel,
    AttendanceHistoryModel,
)
from app.contexts.attendance.infrastructure.repositories import TortoiseSummaryStore
from tests.factories.academy import create_cohort, make_student

pytestmark = pytest.mark.integration

DAY = date(2026, 12, 10)
BASE = datetime(2026, 12, 10, 1, 0, tzinfo=UTC)  # 10:00 KST
STORE = TortoiseSummaryStore()


async def _student(cohort_id: uuid.UUID) -> uuid.UUID:
    student = make_student(cohort_id=cohort_id)
    await TortoiseStudentRepository().add(student)
    return student.id


async def _break(
    cohort_id: uuid.UUID,
    student_id: uuid.UUID,
    *,
    hour: int,
    day: date = DAY,
    decision: WarningDecision | None = None,
    minutes: int = 30,
) -> None:
    start = BASE + timedelta(days=(day - DAY).days, hours=hour)
    await AttendanceBreakModel.create(
        cohort_id=cohort_id,
        student_id=student_id,
        attend_date=day,
        kind=BreakKind.CAMERA_OFF,
        started_at=start,
        ended_at=start + timedelta(minutes=minutes),
        end_reason=BreakEndReason.RETURNED,
        minutes=minutes,
        over_limit_at=start + timedelta(minutes=10) if decision else None,
        warning_decision=decision,
        decided_at=(
            start + timedelta(minutes=minutes)
            if decision not in (None, WarningDecision.PENDING)
            else None
        ),
    )


async def _history(
    cohort_id: uuid.UUID, student_id: uuid.UUID, type_: HistoryType, hour: int = 8
) -> uuid.UUID:
    row = await AttendanceHistoryModel.create(
        cohort_id=cohort_id,
        student_id=student_id,
        attend_date=DAY,
        type=type_,
        occurred_at=BASE + timedelta(hours=hour),
    )
    return row.id


async def test_end_summary_groups() -> None:
    cohort_id = (await create_cohort()).id
    outing = await _student(cohort_id)
    absent = await _student(cohort_id)
    waiting = await _student(cohort_id)
    # 외출 처리 대상: 그날 1회 초과 2번, 그달 경고 2번 (다른 달 경고는 세지 않음)
    await _break(cohort_id, outing, hour=0, decision=WarningDecision.WARNED)
    await _break(cohort_id, outing, hour=1, decision=WarningDecision.NO_SANCTION)
    await _break(cohort_id, outing, hour=0, day=date(2026, 12, 3), decision=WarningDecision.WARNED)
    await _break(cohort_id, outing, hour=0, day=date(2026, 11, 30), decision=WarningDecision.WARNED)
    # 결석 처리 대상: 일자 행 누계
    await AttendanceDayModel.create(
        cohort_id=cohort_id,
        student_id=absent,
        attend_date=DAY,
        break_minutes=250,
        non_participation_minutes=170,
    )
    await _history(cohort_id, absent, HistoryType.ABSENCE_TARGET)
    # 경고 처리 대기
    await _break(cohort_id, waiting, hour=7, decision=WarningDecision.PENDING, minutes=25)

    data = await STORE.end_summary(cohort_id, DAY)
    assert data.outing == (OutingRow(outing, 2, 2),)
    assert data.absence == (AbsenceRow(absent, 250, 170),)
    assert data.pending == (PendingRow(waiting, BASE + timedelta(hours=7), 25),)


async def test_end_summary_empty_and_absence_without_day_row() -> None:
    cohort_id = (await create_cohort()).id
    assert (await STORE.end_summary(cohort_id, DAY)).empty
    student = await _student(cohort_id)
    await _history(cohort_id, student, HistoryType.ABSENCE_TARGET)
    assert (await STORE.end_summary(cohort_id, DAY)).absence == (AbsenceRow(student, 0, 0),)


async def test_history_students() -> None:
    cohort_id = (await create_cohort()).id
    other_cohort = (await create_cohort()).id
    a, b = await _student(cohort_id), await _student(cohort_id)
    first = await _history(cohort_id, a, HistoryType.NO_CHECKOUT)
    second = await _history(cohort_id, b, HistoryType.NO_CHECKOUT)
    stranger = await _history(other_cohort, await _student(other_cohort), HistoryType.NO_CHECKOUT)
    assert await STORE.history_students(cohort_id, []) == []
    found = await STORE.history_students(cohort_id, [first, second, stranger, uuid.uuid4()])
    assert sorted(found) == sorted([a, b])
