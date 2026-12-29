"""휴가 신청 저장 (decisions V1·V13). 신청 묶음과 하루 휴가·취소 묶음을 함께 다룬다."""

import uuid
from collections import defaultdict
from collections.abc import Collection
from datetime import date
from typing import Any

from tortoise import connections
from tortoise.exceptions import IntegrityError
from tortoise.functions import Count

from app.contexts.attendance.domain.vacation import (
    ApprovedVacation,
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
from app.shared.errors import ConflictError


def _request_of(
    row: VacationRequestModel,
    days: list[VacationDayModel],
    cancellations: list[VacationCancellationModel],
) -> VacationRequest:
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
        days=[
            VacationDay(
                id=d.id,
                day=d.vacation_date,
                status=d.status,
                cancellation_id=d.cancellation_id,  # type: ignore[attr-defined]  # FK의 _id 칸
            )
            for d in sorted(days, key=lambda d: d.vacation_date)
        ],
        cancellations=[
            VacationCancellation(
                id=c.id,
                canceled_at=c.canceled_at,
                canceled_by=c.canceled_by_id,  # type: ignore[attr-defined]  # FK의 _id 칸
                requires_hrd=c.requires_hrd,
                reason=c.reason,
                hrd_processed_at=c.hrd_processed_at,
                hrd_processed_by=c.hrd_processed_by_id,  # type: ignore[attr-defined]  # FK의 _id 칸
            )
            for c in sorted(cancellations, key=lambda c: (c.canceled_at, c.id))
        ],
    )


async def _with_children(rows: list[VacationRequestModel]) -> list[VacationRequest]:
    if not rows:
        return []
    ids = [r.id for r in rows]
    days: dict[uuid.UUID, list[VacationDayModel]] = defaultdict(list)
    for d in await VacationDayModel.filter(request_id__in=ids):
        days[d.request_id].append(d)  # type: ignore[attr-defined]  # FK의 _id 칸
    cancellations: dict[uuid.UUID, list[VacationCancellationModel]] = defaultdict(list)
    for c in await VacationCancellationModel.filter(request_id__in=ids):
        cancellations[c.request_id].append(c)  # type: ignore[attr-defined]  # FK의 _id 칸
    return [_request_of(r, days[r.id], cancellations[r.id]) for r in rows]


class TortoiseVacationRequestRepository:
    async def add(self, request: VacationRequest) -> None:
        try:
            await self._insert(request)
        except IntegrityError as exc:  # 같은 수강생 × 날짜의 사용 중 휴가 (부분 유니크)
            raise ConflictError(
                "같은 날에 승인 대기·승인된 휴가가 있습니다. "
                "기존 신청을 취소한 뒤 다시 신청하세요.",
                code="vacation_overlap",
            ) from exc

    async def _insert(self, request: VacationRequest) -> None:
        await VacationRequestModel.create(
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
        await VacationDayModel.bulk_create(
            [
                VacationDayModel(
                    id=d.id,
                    request_id=request.id,
                    student_id=request.student_id,
                    vacation_date=d.day,
                    status=d.status,
                    cancellation_id=d.cancellation_id,
                )
                for d in request.days
            ]
        )

    async def save_cancellation(
        self, request: VacationRequest, cancellation: VacationCancellation
    ) -> None:
        await VacationCancellationModel.create(
            id=cancellation.id,
            request_id=request.id,
            canceled_at=cancellation.canceled_at,
            canceled_by_id=cancellation.canceled_by,
            requires_hrd=cancellation.requires_hrd,
            reason=cancellation.reason,
            hrd_processed_at=cancellation.hrd_processed_at,
            hrd_processed_by_id=cancellation.hrd_processed_by,
        )
        canceled = [d.id for d in request.days if d.cancellation_id == cancellation.id]
        await VacationDayModel.filter(id__in=canceled).update(
            status=VacationDayStatus.CANCELED, cancellation_id=cancellation.id
        )
        await VacationRequestModel.filter(id=request.id).update(
            status=request.status, canceled_at=request.canceled_at
        )

    async def save_decision(self, request: VacationRequest) -> None:
        await VacationRequestModel.filter(id=request.id).update(
            status=request.status,
            decided_at=request.decided_at,
            decided_by_id=request.decided_by,
            reject_reason=request.reject_reason,
        )
        if request.status is VacationStatus.REJECTED:
            await VacationDayModel.filter(
                request_id=request.id, status=VacationDayStatus.ACTIVE
            ).update(status=VacationDayStatus.REJECTED)

    async def save_hrd(self, request: VacationRequest) -> None:
        await VacationRequestModel.filter(id=request.id).update(
            hrd_processed_at=request.hrd_processed_at,
            hrd_processed_by_id=request.hrd_processed_by,
        )

    async def save_cancellation_hrd(self, cancellation: VacationCancellation) -> None:
        await VacationCancellationModel.filter(id=cancellation.id).update(
            hrd_processed_at=cancellation.hrd_processed_at,
            hrd_processed_by_id=cancellation.hrd_processed_by,
        )

    async def page_of_cohort(
        self,
        cohort_id: uuid.UUID,
        *,
        statuses: Collection[VacationStatus] | None,
        before: uuid.UUID | None,
        limit: int,
    ) -> list[VacationRequest]:
        query = VacationRequestModel.filter(cohort_id=cohort_id)
        if statuses:
            query = query.filter(status__in=list(statuses))
        if before is not None:
            query = query.filter(id__lt=before)
        rows = await query.order_by("-id").limit(limit)
        return await _with_children(list(rows))

    async def status_counts(self, cohort_id: uuid.UUID) -> dict[VacationStatus, int]:
        rows = (
            await VacationRequestModel.filter(cohort_id=cohort_id)
            .group_by("status")
            .annotate(count=Count("id"))
            .values("status", "count")
        )
        counts = dict.fromkeys(VacationStatus, 0)
        for row in rows:
            counts[VacationStatus(row["status"])] = row["count"]
        return counts

    async def get(self, request_id: uuid.UUID, *, lock: bool = False) -> VacationRequest | None:
        query = VacationRequestModel.filter(id=request_id)
        if lock:
            query = query.select_for_update()
        row = await query.first()
        return (await _with_children([row]))[0] if row else None

    async def of_student(self, student_id: uuid.UUID) -> list[VacationRequest]:
        rows = await VacationRequestModel.filter(student_id=student_id).order_by("start_date", "id")
        return await _with_children(list(rows))

    async def lock_student(self, student_id: uuid.UUID) -> None:
        # 수강생 행은 학사 컨텍스트 테이블이므로 트랜잭션 advisory lock으로 직렬화한다
        await connections.get("default").execute_query(
            "SELECT pg_advisory_xact_lock(hashtextextended($1, 0))",
            [f"vacation:{student_id}"],
        )

    async def page_of_applicant(
        self,
        applicant_id: uuid.UUID,
        cohort_id: uuid.UUID,
        *,
        before: uuid.UUID | None,
        limit: int,
    ) -> list[VacationRequest]:
        query = VacationRequestModel.filter(applicant_id=applicant_id, cohort_id=cohort_id)
        if before is not None:
            query = query.filter(id__lt=before)
        rows = await query.order_by("-id").limit(limit)
        return await _with_children(list(rows))


_ON_VACATION = """
SELECT DISTINCT vd.student_id
FROM vacation_days vd
JOIN vacation_requests vr ON vr.id = vd.request_id AND vr.status = 'APPROVED'
WHERE vd.student_id = ANY($1::uuid[]) AND vd.vacation_date = $2 AND vd.status = 'ACTIVE'
"""


class TortoiseApprovedVacationDays:
    """승인된 휴가 날 (VA-3c-1, V17)."""

    async def on_vacation(self, student_ids: Collection[uuid.UUID], day: date) -> set[uuid.UUID]:
        if not student_ids:
            return set()
        rows: list[dict[str, Any]] = await connections.get("default").execute_query_dict(
            _ON_VACATION, [list(student_ids), day]
        )
        return {r["student_id"] for r in rows}

    async def by_student(self, cohort_id: uuid.UUID) -> dict[uuid.UUID, frozenset[date]]:
        """기수 수강생별 승인된 휴가 날 (감시 제외 판정, VA-3c-2·V18)."""
        rows: list[dict[str, Any]] = await connections.get("default").execute_query_dict(
            _COHORT_DAYS, [cohort_id]
        )
        found: dict[uuid.UUID, set[date]] = defaultdict(set)
        for r in rows:
            found[r["student_id"]].add(r["vacation_date"])
        return {sid: frozenset(days) for sid, days in found.items()}

    async def of_student(
        self, cohort_id: uuid.UUID, student_id: uuid.UUID
    ) -> list[ApprovedVacation]:
        """수강생의 승인된 휴가 신청과 사용 중인 날 (출결 상세, VA-3c-2)."""
        rows: list[dict[str, Any]] = await connections.get("default").execute_query_dict(
            _STUDENT_VACATIONS, [cohort_id, student_id]
        )
        return [
            ApprovedVacation(
                request_id=r["id"],
                days=tuple(sorted(r["days"])),
                reason=r["reason"],
                decided_at=r["decided_at"],
                decided_by=r["decided_by"],
            )
            for r in rows
        ]


_ACTIVE_APPROVED = """
FROM vacation_days vd
JOIN vacation_requests vr ON vr.id = vd.request_id AND vr.status = 'APPROVED'
WHERE vr.cohort_id = $1 AND vd.status = 'ACTIVE'
"""
_COHORT_DAYS = "SELECT vd.student_id, vd.vacation_date" + _ACTIVE_APPROVED
_STUDENT_VACATIONS = (
    "SELECT vr.id, vr.reason, vr.decided_at, vr.decided_by_id AS decided_by,"
    " array_agg(vd.vacation_date) AS days"
    + _ACTIVE_APPROVED
    + " AND vd.student_id = $2 GROUP BY vr.id ORDER BY min(vd.vacation_date), vr.id"
)
