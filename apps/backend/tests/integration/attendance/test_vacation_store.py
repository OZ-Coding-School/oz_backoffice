"""휴가 신청 저장과 CHECK·같은 날 막기 (VA-1·VA-2, decisions V7·V13)."""

from dataclasses import replace
from datetime import UTC, date, datetime
from typing import Any

import pytest
from tortoise import connections
from tortoise.exceptions import IntegrityError

from app.contexts.academy.infrastructure.repositories import TortoiseStudentRepository
from app.contexts.attendance.domain.vacation import (
    VacationCancellation,
    VacationDay,
    VacationDayStatus,
    VacationRequest,
    VacationStatus,
)
from app.contexts.attendance.infrastructure.models import (
    VacationCancellationModel,
    VacationDayModel,
    VacationRequestModel,
)
from app.contexts.attendance.infrastructure.vacations import TortoiseVacationRequestRepository
from app.shared.errors import ConflictError
from app.shared.ids import new_id
from tests.factories.academy import create_cohort, make_student
from tests.factories.educator import create_user

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 28, 9, 0, tzinfo=UTC)


async def _base(code: str = "VA") -> VacationRequest:
    cohort = await create_cohort(code, cohort_number=1)
    user = await create_user()
    kim = make_student(cohort_id=cohort.id, name="김수강", user_id=user.id)
    await TortoiseStudentRepository().add(kim)
    return VacationRequest(
        id=new_id(),
        cohort_id=cohort.id,
        student_id=kim.id,
        applicant_id=user.id,
        status=VacationStatus.PENDING,
        start_date=date(2026, 12, 28),
        end_date=date(2026, 12, 29),
        reason="병원",
        signature_image_key="vacations/sig.png",
        days=[VacationDay(day=date(2026, 12, 28)), VacationDay(day=date(2026, 12, 29))],
    )


def _copy(base: VacationRequest, *days: date, **changes: Any) -> VacationRequest:
    status = changes.get("status", VacationStatus.PENDING)
    day_status = {
        VacationStatus.REJECTED: VacationDayStatus.REJECTED,
    }.get(status, VacationDayStatus.ACTIVE)
    return replace(
        base,
        id=new_id(),
        days=[VacationDay(day=d, status=day_status) for d in days],
        **changes,
    )


async def test_round_trip_and_of_student() -> None:
    repo = TortoiseVacationRequestRepository()
    base = await _base()
    later = _copy(base, date(2027, 1, 4), start_date=date(2027, 1, 4), end_date=date(2027, 1, 4))
    await repo.add(later)
    await repo.add(base)

    loaded = await repo.get(base.id, lock=True)
    assert loaded is not None
    assert loaded.status is VacationStatus.PENDING
    assert loaded.reason == "병원"
    assert loaded.created_at is not None
    assert loaded.signature_image_key == "vacations/sig.png"
    assert loaded.active_days == [date(2026, 12, 28), date(2026, 12, 29)]
    assert [r.id for r in await repo.of_student(base.student_id)] == [base.id, later.id]
    assert await repo.get(new_id()) is None


async def test_same_active_day_is_blocked() -> None:
    repo = TortoiseVacationRequestRepository()
    base = await _base()
    await repo.add(base)
    with pytest.raises(ConflictError):
        await repo.add(_copy(base, date(2026, 12, 29), date(2026, 12, 30)))
    # 하루 휴가는 한 문장으로 넣으므로 일부만 남지 않는다 (신청 묶음은 서비스 트랜잭션이 되돌림)
    assert await VacationDayModel.filter(vacation_date=date(2026, 12, 30)).count() == 0


async def test_canceled_or_rejected_day_may_repeat() -> None:
    repo = TortoiseVacationRequestRepository()
    base = await _base()
    await repo.add(base)
    loaded = await repo.get(base.id)
    assert loaded is not None
    cancellation = loaded.cancel_days(
        [date(2026, 12, 29)], by=base.applicant_id, now=NOW, today=date(2026, 12, 28)
    )
    await repo.save_cancellation(loaded, cancellation)
    await repo.add(
        _copy(
            base,
            date(2026, 12, 29),
            status=VacationStatus.REJECTED,
            decided_at=NOW,
            reject_reason="날짜 확인",
        )
    )
    await repo.add(_copy(base, date(2026, 12, 29)))

    reloaded = await repo.get(base.id)
    assert reloaded is not None
    assert reloaded.active_days == [date(2026, 12, 28)]
    assert [c.id for c in reloaded.cancellations] == [cancellation.id]
    assert reloaded.days[1].cancellation_id == cancellation.id
    assert len(await repo.of_student(base.student_id)) == 3


async def test_cancel_all_days_saves_request_status() -> None:
    repo = TortoiseVacationRequestRepository()
    base = await _base()
    await repo.add(base)
    loaded = await repo.get(base.id)
    assert loaded is not None
    cancellation = loaded.cancel_days(
        [date(2026, 12, 28), date(2026, 12, 29)],
        by=base.applicant_id,
        now=NOW,
        today=date(2026, 12, 28),
    )
    await repo.save_cancellation(loaded, cancellation)
    row = await VacationRequestModel.get(id=base.id)
    assert (row.status, row.canceled_at) == (VacationStatus.CANCELED, NOW)


async def test_page_of_applicant_newest_first() -> None:
    repo = TortoiseVacationRequestRepository()
    base = await _base()
    others = [
        _copy(base, date(2027, 1, day), start_date=date(2027, 1, day), end_date=date(2027, 1, day))
        for day in (4, 5)
    ]
    for request in (base, *others):
        await repo.add(request)
    page = await repo.page_of_applicant(base.applicant_id, base.cohort_id, before=None, limit=2)
    assert [r.id for r in page] == [others[1].id, others[0].id]
    rest = await repo.page_of_applicant(
        base.applicant_id, base.cohort_id, before=others[0].id, limit=2
    )
    assert [r.id for r in rest] == [base.id]


@pytest.mark.parametrize(
    "changes",
    [
        {"start_date": date(2026, 12, 30)},  # 시작 > 종료
        {"reason": "  "},
        {"status": "REJECTED", "decided_at": NOW},  # 반려 사유 없음
        {"reject_reason": "사유"},  # 반려가 아닌데 사유
        {"status": "APPROVED"},  # 승인 시각 없음
        {"decided_at": NOW},  # 대기인데 처리 시각
        {"status": "CANCELED"},  # 취소 시각 없음
        {"canceled_at": NOW},  # 취소가 아닌데 취소 시각
        {"hrd_processed_at": NOW},  # 대기는 HRD 처리 불가
        {"status": "CANCELED", "canceled_at": NOW, "hrd_processed_at": NOW},  # 승인 전 취소
    ],
)
async def test_checks(changes: dict[str, Any]) -> None:
    base = await _base()
    values = {
        "id": base.id,
        "cohort_id": base.cohort_id,
        "student_id": base.student_id,
        "applicant_id": base.applicant_id,
        "status": base.status.value,
        "start_date": base.start_date,
        "end_date": base.end_date,
        "reason": base.reason,
        "signature_image_key": base.signature_image_key,
        **changes,
    }
    with pytest.raises(IntegrityError):
        await VacationRequestModel.create(**values)


async def test_hrd_processed_allowed_after_approval() -> None:
    base = await _base()
    repo = TortoiseVacationRequestRepository()
    await repo.add(
        replace(base, status=VacationStatus.APPROVED, decided_at=NOW, hrd_processed_at=NOW)
    )


async def test_status_check() -> None:
    base = await _base()
    await TortoiseVacationRequestRepository().add(base)
    db = connections.get("default")
    with pytest.raises(IntegrityError):
        await db.execute_query(
            "UPDATE vacation_requests SET status = 'DONE' WHERE id = $1", [str(base.id)]
        )
    with pytest.raises(IntegrityError):
        await db.execute_query(
            "UPDATE vacation_days SET status = 'GONE' WHERE request_id = $1", [str(base.id)]
        )


async def test_day_and_cancellation_checks() -> None:
    base = await _base()
    await TortoiseVacationRequestRepository().add(base)
    day = await VacationDayModel.filter(request_id=base.id).first()
    assert day is not None
    with pytest.raises(IntegrityError):  # 취소인데 취소 묶음 없음
        await VacationDayModel.filter(id=day.id).update(status=VacationDayStatus.CANCELED)
    cancellation = VacationCancellation(
        canceled_at=NOW, canceled_by=base.applicant_id, requires_hrd=False
    )
    with pytest.raises(IntegrityError):  # HRD 처리가 필요 없는 취소는 처리 완료 표시 불가
        await VacationCancellationModel.create(
            id=cancellation.id,
            request_id=base.id,
            canceled_at=NOW,
            canceled_by_id=base.applicant_id,
            requires_hrd=False,
            hrd_processed_at=NOW,
        )
    await VacationCancellationModel.create(
        id=cancellation.id,
        request_id=base.id,
        canceled_at=NOW,
        canceled_by_id=base.applicant_id,
        requires_hrd=True,
        hrd_processed_at=NOW,
    )
    with pytest.raises(IntegrityError):  # 사용 중인데 취소 묶음
        await VacationDayModel.filter(id=day.id).update(cancellation_id=cancellation.id)


async def test_decisions_hrd_and_staff_cancellation_round_trip() -> None:
    """승인·반려·HRD 처리 완료·운영진 취소 사유 저장 (VA-3a, V14)."""
    repo = TortoiseVacationRequestRepository()
    base = await _base()
    rejected = _copy(base, date(2027, 1, 4), start_date=date(2027, 1, 4), end_date=date(2027, 1, 4))
    staff = await create_user()
    await repo.add(base)
    await repo.add(rejected)

    loaded = await repo.get(rejected.id)
    assert loaded is not None
    loaded.reject(by=staff.id, now=NOW, reason="증빙 없음")
    await repo.save_decision(loaded)
    again = await repo.get(rejected.id)
    assert again is not None
    assert (again.status, again.reject_reason, again.decided_by) == (
        VacationStatus.REJECTED,
        "증빙 없음",
        staff.id,
    )
    assert {d.status for d in again.days} == {VacationDayStatus.REJECTED}

    approved = await repo.get(base.id)
    assert approved is not None
    approved.approve(by=staff.id, now=NOW)
    await repo.save_decision(approved)
    approved.mark_hrd_processed(by=staff.id, now=NOW)
    await repo.save_hrd(approved)
    cancellation = approved.cancel_days(
        [date(2026, 12, 29)],
        by=staff.id,
        now=NOW,
        today=date(2026, 12, 28),
        staff_reason="수강생 요청",
        by_staff=True,
    )
    await repo.save_cancellation(approved, cancellation)
    cancellation.mark_hrd_processed(by=staff.id, now=NOW)
    await repo.save_cancellation_hrd(cancellation)

    reloaded = await repo.get(base.id)
    assert reloaded is not None
    assert (reloaded.status, reloaded.hrd_processed_by) == (VacationStatus.APPROVED, staff.id)
    saved = reloaded.cancellations[0]
    assert (saved.reason, saved.requires_hrd, saved.hrd_processed_by) == (
        "수강생 요청",
        True,
        staff.id,
    )
    assert not reloaded.hrd_pending


async def test_page_of_cohort_filters_and_counts() -> None:
    repo = TortoiseVacationRequestRepository()
    base = await _base()
    rejected = _copy(
        base,
        date(2027, 1, 4),
        start_date=date(2027, 1, 4),
        end_date=date(2027, 1, 4),
        status=VacationStatus.REJECTED,
        decided_at=NOW,
        reject_reason="사유",
    )
    pending = _copy(base, date(2027, 1, 5), start_date=date(2027, 1, 5), end_date=date(2027, 1, 5))
    for request in (base, rejected, pending):
        await repo.add(request)
    other = await _base("VB")
    await repo.add(other)

    page = await repo.page_of_cohort(base.cohort_id, statuses=None, before=None, limit=2)
    assert [r.id for r in page] == [pending.id, rejected.id]
    rest = await repo.page_of_cohort(base.cohort_id, statuses=None, before=rejected.id, limit=2)
    assert [r.id for r in rest] == [base.id]
    only = await repo.page_of_cohort(
        base.cohort_id, statuses=[VacationStatus.PENDING], before=None, limit=10
    )
    assert [r.id for r in only] == [pending.id, base.id]
    assert await repo.status_counts(base.cohort_id) == {
        VacationStatus.PENDING: 2,
        VacationStatus.APPROVED: 0,
        VacationStatus.REJECTED: 1,
        VacationStatus.CANCELED: 0,
    }


async def test_cancellation_reason_check() -> None:
    base = await _base()
    await TortoiseVacationRequestRepository().add(base)
    with pytest.raises(IntegrityError):  # 빈 취소 사유
        await VacationCancellationModel.create(
            id=new_id(),
            request_id=base.id,
            canceled_at=NOW,
            canceled_by_id=base.applicant_id,
            requires_hrd=False,
            reason="  ",
        )
