"""휴가 신청 저장 (decisions V1·V12)."""

import uuid

from app.contexts.attendance.domain.vacation import VacationRequest
from app.contexts.attendance.infrastructure.models import VacationRequestModel


def vacation_of(row: VacationRequestModel) -> VacationRequest:
    return VacationRequest(
        id=row.id,
        cohort_id=row.cohort_id,  # type: ignore[attr-defined]  # FK의 _id 칸
        student_id=row.student_id,  # type: ignore[attr-defined]  # FK의 _id 칸
        applicant_id=row.applicant_id,  # type: ignore[attr-defined]  # FK의 _id 칸
        status=row.status,
        start_date=row.start_date,
        end_date=row.end_date,
        reason=row.reason,
        signature_image_key=row.signature_image_key,
        pdf_key=row.pdf_key,
        decided_at=row.decided_at,
        decided_by=row.decided_by_id,  # type: ignore[attr-defined]  # FK의 _id 칸
        reject_reason=row.reject_reason,
        canceled_at=row.canceled_at,
        hrd_processed_at=row.hrd_processed_at,
        hrd_processed_by=row.hrd_processed_by_id,  # type: ignore[attr-defined]  # FK의 _id 칸
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


class TortoiseVacationRequestRepository:
    async def add(self, request: VacationRequest) -> VacationRequest:
        row = await VacationRequestModel.create(
            id=request.id,
            cohort_id=request.cohort_id,
            student_id=request.student_id,
            applicant_id=request.applicant_id,
            status=request.status,
            start_date=request.start_date,
            end_date=request.end_date,
            reason=request.reason,
            signature_image_key=request.signature_image_key,
            pdf_key=request.pdf_key,
            decided_at=request.decided_at,
            decided_by_id=request.decided_by,
            reject_reason=request.reject_reason,
            canceled_at=request.canceled_at,
            hrd_processed_at=request.hrd_processed_at,
            hrd_processed_by_id=request.hrd_processed_by,
        )
        return vacation_of(row)

    async def get(self, request_id: uuid.UUID, *, lock: bool = False) -> VacationRequest | None:
        query = VacationRequestModel.filter(id=request_id)
        if lock:
            query = query.select_for_update()
        row = await query.first()
        return vacation_of(row) if row else None

    async def of_student(self, student_id: uuid.UUID) -> list[VacationRequest]:
        rows = await VacationRequestModel.filter(student_id=student_id).order_by("start_date", "id")
        return [vacation_of(r) for r in rows]
