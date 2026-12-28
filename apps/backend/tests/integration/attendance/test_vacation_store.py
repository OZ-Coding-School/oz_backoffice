"""휴가 신청 저장과 CHECK·겹침 막기 (VA-1, decisions V7·V12)."""

from dataclasses import replace
from datetime import UTC, date, datetime
from typing import Any

import pytest
from tortoise import connections
from tortoise.exceptions import IntegrityError, OperationalError

from app.contexts.academy.infrastructure.repositories import TortoiseStudentRepository
from app.contexts.attendance.domain.vacation import VacationRequest, VacationStatus
from app.contexts.attendance.infrastructure.models import VacationRequestModel
from app.contexts.attendance.infrastructure.vacations import TortoiseVacationRequestRepository
from app.shared.ids import new_id
from tests.factories.academy import create_cohort, make_student
from tests.factories.educator import create_user

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 28, 9, 0, tzinfo=UTC)


async def _base() -> VacationRequest:
    cohort = await create_cohort("VA", cohort_number=1)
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
    )


async def test_round_trip_and_of_student() -> None:
    repo = TortoiseVacationRequestRepository()
    base = await _base()
    later = replace(base, id=new_id(), start_date=date(2027, 1, 4), end_date=date(2027, 1, 4))
    await repo.add(later)
    saved = await repo.add(base)

    assert saved.reason == "병원"
    assert saved.created_at is not None
    loaded = await repo.get(base.id, lock=False)
    assert loaded is not None
    assert loaded.status is VacationStatus.PENDING
    assert loaded.signature_image_key == "vacations/sig.png"
    assert [r.id for r in await repo.of_student(base.student_id)] == [base.id, later.id]
    assert await repo.get(new_id()) is None


async def test_active_requests_cannot_overlap() -> None:
    repo = TortoiseVacationRequestRepository()
    base = await _base()
    await repo.add(base)
    with pytest.raises((IntegrityError, OperationalError)):
        await repo.add(
            replace(base, id=new_id(), start_date=date(2026, 12, 29), end_date=date(2026, 12, 31))
        )


async def test_canceled_or_rejected_may_overlap() -> None:
    repo = TortoiseVacationRequestRepository()
    base = await _base()
    await repo.add(replace(base, status=VacationStatus.CANCELED, canceled_at=NOW))
    await repo.add(
        replace(
            base,
            id=new_id(),
            status=VacationStatus.REJECTED,
            decided_at=NOW,
            reject_reason="날짜 확인",
        )
    )
    await repo.add(replace(base, id=new_id()))
    assert len(await repo.of_student(base.student_id)) == 3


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
    await repo.add(
        replace(
            base,
            id=new_id(),
            status=VacationStatus.CANCELED,
            decided_at=NOW,
            canceled_at=NOW,
            hrd_processed_at=NOW,
        )
    )


async def test_status_check() -> None:
    base = await _base()
    await TortoiseVacationRequestRepository().add(base)
    with pytest.raises(IntegrityError):
        await connections.get("default").execute_query(
            "UPDATE vacation_requests SET status = 'DONE' WHERE id = $1", [str(base.id)]
        )
