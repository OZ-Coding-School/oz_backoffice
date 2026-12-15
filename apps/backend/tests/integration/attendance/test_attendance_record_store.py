"""HRD 출결 저장소 (AT-8b, decisions T49): 일자 행 만들기·바뀐 칸·조회 시각·재조회 표시."""

from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest

from app.contexts.academy.infrastructure.repositories import TortoiseStudentRepository
from app.contexts.attendance.domain.enums import (
    HrdRecheckResult,
    IssueReason,
    IssueResult,
    IssueStatus,
    IssueType,
)
from app.contexts.attendance.domain.hrd_sync import HrdDayValues
from app.contexts.attendance.infrastructure.models import AttendanceDayModel, AttendanceIssueModel
from app.contexts.attendance.infrastructure.repositories import TortoiseAttendanceRecordStore
from tests.factories.academy import create_cohort, make_student

pytestmark = pytest.mark.integration

DAY = date(2026, 12, 14)
NOW = datetime(2026, 12, 14, 1, 0, tzinfo=UTC)
ABSENT = HrdDayValues(None, None, "02", "결석")
PRESENT = HrdDayValues(600, None, "01", "출석")


async def test_save_hrd_creates_updates_and_stamps() -> None:
    cohort = await create_cohort()
    kim, lee, park = (make_student(cohort_id=cohort.id) for _ in range(3))
    for s in (kim, lee, park):
        await TortoiseStudentRepository().add(s)
    # 박은 ZEP 값으로 먼저 만들어진 행 (HRD 시각 없음)
    await AttendanceDayModel.create(
        cohort_id=cohort.id, student_id=park.id, attend_date=DAY, zep_first_entry_at=NOW
    )
    store = TortoiseAttendanceRecordStore()

    await store.save_hrd(
        cohort.id, DAY, created={kim.id: ABSENT, lee.id: ABSENT}, changed={}, seen=[],
        now=NOW, recheck=False,
    )  # fmt: skip
    assert set((await store.hrd_values(cohort.id, DAY)).values()) == {
        ABSENT,
        HrdDayValues(None, None, None, None),
    }

    later = NOW + timedelta(minutes=5)
    await store.save_hrd(
        cohort.id, DAY, created={}, changed={kim.id: PRESENT, park.id: ABSENT},
        seen=[kim.id, lee.id, park.id], now=later, recheck=True,
    )  # fmt: skip
    values = await store.hrd_values(cohort.id, DAY)
    assert (values[kim.id], values[lee.id], values[park.id]) == (PRESENT, ABSENT, ABSENT)
    rows = {
        r.student_id: r  # type: ignore[attr-defined]  # FK의 _id 칸
        for r in await AttendanceDayModel.filter(cohort_id=cohort.id)
    }
    assert rows[kim.id].hrd_first_fetched_at == NOW  # 처음 받은 시각은 그대로
    assert rows[park.id].hrd_first_fetched_at == later  # ZEP 행은 이번에 처음
    assert {r.hrd_fetched_at for r in rows.values()} == {later}
    assert {r.hrd_rechecked_at for r in rows.values()} == {later}
    assert rows[park.id].zep_first_entry_at == NOW


async def test_reflected_issues_and_recheck() -> None:
    cohort = await create_cohort()
    student = make_student(cohort_id=cohort.id)
    await TortoiseStudentRepository().add(student)
    earlier = DAY - timedelta(days=7)
    days = {
        d: await AttendanceDayModel.create(
            cohort_id=cohort.id, student_id=student.id, attend_date=d
        )
        for d in (earlier, DAY)
    }

    async def issue(day: date, issue_type: IssueType, result: IssueResult, **extra: Any):  # type: ignore[no-untyped-def]  # 짧은 테스트 도우미
        return await AttendanceIssueModel.create(
            day_id=days[day].id,
            type=issue_type,
            status=IssueStatus.RESOLVED,
            result=result,
            reason=IssueReason.NETWORK,
            resolved_at=NOW,
            **extra,
        )

    late = await issue(DAY, IssueType.ZEP_LATE_ENTRY, result=IssueResult.LATE, hrd_reflected_at=NOW)
    await issue(DAY, IssueType.EARLY_EXIT, IssueResult.NOT_APPLICABLE, hrd_reflected_at=NOW)
    await issue(DAY, IssueType.NO_CHECKOUT, IssueResult.ABSENT)  # HRD 반영 체크 전
    old = await issue(earlier, IssueType.ZEP_LATE_ENTRY, IssueResult.OUTING, hrd_reflected_at=NOW)
    store = TortoiseAttendanceRecordStore()

    reflected = await store.reflected_issues(cohort.id, DAY)
    assert [(r.issue_id, r.student_id, r.result) for r in reflected] == [
        (late.id, student.id, IssueResult.LATE)
    ]
    assert await store.awaiting_recheck_dates(cohort.id, NOW + timedelta(seconds=1)) == {
        earlier,
        DAY,
    }
    assert await store.awaiting_recheck_dates(cohort.id, NOW) == set()  # 체크 시각이 기준 이후

    await store.set_recheck(
        [(late.id, HrdRecheckResult.MATCH), (old.id, HrdRecheckResult.MISMATCH)], NOW
    )
    rows = {r.id: r for r in await AttendanceIssueModel.filter(id__in=[late.id, old.id])}
    assert rows[late.id].hrd_recheck_result == HrdRecheckResult.MATCH
    assert rows[old.id].hrd_recheck_result == HrdRecheckResult.MISMATCH
    assert await store.awaiting_recheck_dates(cohort.id, NOW + timedelta(seconds=1)) == set()
