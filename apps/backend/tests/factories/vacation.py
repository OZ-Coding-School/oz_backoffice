"""휴가 신청 테스트 데이터."""

import uuid
from collections.abc import Sequence
from datetime import UTC, date, datetime

from app.contexts.attendance.domain.vacation import (
    VacationDay,
    VacationDayStatus,
    VacationRequest,
    VacationStatus,
)
from app.contexts.attendance.infrastructure.vacations import TortoiseVacationRequestRepository
from app.shared.ids import new_id
from tests.factories.educator import create_user

DECIDED_AT = datetime(2026, 12, 1, 5, 0, tzinfo=UTC)


async def create_vacation(
    cohort_id: uuid.UUID,
    student_id: uuid.UUID,
    days: Sequence[date],
    *,
    status: VacationStatus = VacationStatus.APPROVED,
    reason: str | None = "병원 진료",
    decided_by: uuid.UUID | None = None,
) -> VacationRequest:
    """신청 묶음 하나 (기본은 승인, 반려면 날도 반려).

    승인·반려면 `decided_by`(없으면 새 사용자)가 처리한다.
    """
    applicant = await create_user()
    decided = status is not VacationStatus.PENDING
    rejected = status is VacationStatus.REJECTED
    day_status = VacationDayStatus.REJECTED if rejected else VacationDayStatus.ACTIVE
    request = VacationRequest(
        id=new_id(),
        cohort_id=cohort_id,
        student_id=student_id,
        applicant_id=applicant.id,
        status=status,
        start_date=min(days),
        end_date=max(days),
        reason=reason,
        signature_image_key="vacations/sig.png",
        days=[VacationDay(day=d, status=day_status) for d in days],
        decided_at=DECIDED_AT if decided else None,
        decided_by=(decided_by or applicant.id) if decided else None,
        reject_reason="다른 날로 다시 신청해 주세요." if rejected else None,
    )
    await TortoiseVacationRequestRepository().add(request)
    return request
