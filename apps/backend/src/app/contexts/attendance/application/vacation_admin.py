"""운영진 휴가 신청 처리 (decisions V7·V13·V14, 계획 VA-3a).

- 권한(그 기수 `attendance.vacation.read|manage`)은 라우터가 본다. 서비스는 신청이 경로의 기수에
  속하는지 본다(다르면 404).
- 승인·반려는 신청 묶음 단위, 반려 사유 필수. 운영진 취소는 날짜를 골라 그날까지, 사유 필수(V14).
- [HRD 처리 완료]는 승인 신청 묶음과 'HRD 처리 필요' 취소 묶음에 한 번만, 되돌리지 않는다(V14).
- 처리는 모두 `audit_logs`(target_type `vacation_request`)에 전·후 값으로 남긴다.
"""

import uuid
from collections.abc import Collection
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Protocol

from app.contexts.attendance.application.alert_sender import AlertKicker
from app.contexts.attendance.application.vacation_notices import VacationNotifier, queue_notice
from app.contexts.attendance.application.vacation_types import VacationCohort, VacationStudent
from app.contexts.attendance.application.vacations import VacationFiles
from app.contexts.attendance.domain.vacation import (
    VacationCancellation,
    VacationRequest,
    VacationRequestRepository,
    VacationStatus,
)
from app.contexts.audit.application.recorder import AuditRecorder
from app.core.clock import Clock
from app.core.uow import UnitOfWork
from app.integrations.pdf.vacation_form import download_name
from app.shared.errors import NotFoundError
from app.shared.time import business_date

TARGET_TYPE = "vacation_request"


class AdminVacationDirectory(Protocol):
    """`app.composition.attendance_cohorts`가 구현한다."""

    async def vacation_cohort(self, cohort_id: uuid.UUID) -> VacationCohort | None: ...

    async def vacation_students(
        self, student_ids: Collection[uuid.UUID]
    ) -> dict[uuid.UUID, VacationStudent]: ...

    async def user_names(self, user_ids: set[uuid.UUID]) -> dict[uuid.UUID, str]: ...


@dataclass(frozen=True, slots=True)
class AdminVacationView:
    """응답에 붙일 이름들."""

    request: VacationRequest
    student: VacationStudent | None
    user_names: dict[uuid.UUID, str]


@dataclass(frozen=True, slots=True)
class AdminVacationPage:
    items: list[AdminVacationView]
    next_cursor: uuid.UUID | None
    counts: dict[VacationStatus, int]


def snapshot(request: VacationRequest) -> dict[str, Any]:
    return {
        "status": request.status.value,
        "start_date": request.start_date.isoformat(),
        "end_date": request.end_date.isoformat(),
        "days": {d.day.isoformat(): d.status.value for d in request.days},
        "reject_reason": request.reject_reason,
        "hrd_processed_at": (
            request.hrd_processed_at.isoformat() if request.hrd_processed_at else None
        ),
        "cancellations": [_cancellation_snapshot(c) for c in request.cancellations],
    }


def _cancellation_snapshot(c: VacationCancellation) -> dict[str, Any]:
    return {
        "id": str(c.id),
        "canceled_by": str(c.canceled_by) if c.canceled_by else None,
        "reason": c.reason,
        "requires_hrd": c.requires_hrd,
        "hrd_processed_at": c.hrd_processed_at.isoformat() if c.hrd_processed_at else None,
    }


def _people(requests: Collection[VacationRequest]) -> set[uuid.UUID]:
    ids: set[uuid.UUID] = set()
    for r in requests:
        ids.update(u for u in (r.decided_by, r.hrd_processed_by) if u)
        for c in r.cancellations:
            ids.update(u for u in (c.canceled_by, c.hrd_processed_by) if u)
    return ids


class AdminVacationService:
    def __init__(
        self,
        *,
        directory: AdminVacationDirectory,
        requests: VacationRequestRepository,
        files: VacationFiles,
        audit: AuditRecorder,
        clock: Clock,
        uow: UnitOfWork,
        notifier: VacationNotifier | None = None,
        kicker: AlertKicker | None = None,
    ) -> None:
        """`notifier`가 있으면 처리 알림(Slack 결과 줄·수강생 DM)을 큐에 넣는다 (VA-3b, V15)."""
        self._notifier = notifier
        self._kicker = kicker
        self._directory = directory
        self._requests = requests
        self._files = files
        self._audit = audit
        self._clock = clock
        self._uow = uow

    async def _views(self, requests: list[VacationRequest]) -> list[AdminVacationView]:
        students = await self._directory.vacation_students({r.student_id for r in requests})
        people = _people(requests)
        names = await self._directory.user_names(people) if people else {}
        return [
            AdminVacationView(request=r, student=students.get(r.student_id), user_names=names)
            for r in requests
        ]

    async def page(
        self,
        cohort_id: uuid.UUID,
        *,
        statuses: Collection[VacationStatus] | None,
        cursor: uuid.UUID | None,
        limit: int,
    ) -> AdminVacationPage:
        rows = await self._requests.page_of_cohort(
            cohort_id, statuses=statuses or None, before=cursor, limit=limit + 1
        )
        items = rows[:limit]
        return AdminVacationPage(
            items=await self._views(items),
            next_cursor=items[-1].id if len(rows) > limit and items else None,
            counts=await self._requests.status_counts(cohort_id),
        )

    async def _of_cohort(
        self, cohort_id: uuid.UUID, request_id: uuid.UUID, *, lock: bool = False
    ) -> VacationRequest:
        request = await self._requests.get(request_id, lock=lock)
        if request is None or request.cohort_id != cohort_id:
            raise NotFoundError("휴가 신청을 찾을 수 없습니다.", code="vacation_not_found")
        return request

    async def get(self, cohort_id: uuid.UUID, request_id: uuid.UUID) -> AdminVacationView:
        return (await self._views([await self._of_cohort(cohort_id, request_id)]))[0]

    async def approve(
        self, actor_id: uuid.UUID, cohort_id: uuid.UUID, request_id: uuid.UUID
    ) -> AdminVacationView:
        now = self._clock.now()
        async with self._uow:
            request = await self._of_cohort(cohort_id, request_id, lock=True)
            before = snapshot(request)
            request.approve(by=actor_id, now=now)
            await self._requests.save_decision(request)
            await self._record(actor_id, "attendance.vacation.approve", request, before)
            await self._decided(request, now)
        return await self.get(cohort_id, request_id)

    async def reject(
        self,
        actor_id: uuid.UUID,
        cohort_id: uuid.UUID,
        request_id: uuid.UUID,
        *,
        reason: str | None,
    ) -> AdminVacationView:
        now = self._clock.now()
        async with self._uow:
            request = await self._of_cohort(cohort_id, request_id, lock=True)
            before = snapshot(request)
            request.reject(by=actor_id, now=now, reason=reason)
            await self._requests.save_decision(request)
            await self._record(actor_id, "attendance.vacation.reject", request, before)
            await self._decided(request, now)
        return await self.get(cohort_id, request_id)

    async def cancel(
        self,
        actor_id: uuid.UUID,
        cohort_id: uuid.UUID,
        request_id: uuid.UUID,
        *,
        days: list[date],
        reason: str | None,
    ) -> AdminVacationView:
        now = self._clock.now()
        async with self._uow:
            request = await self._of_cohort(cohort_id, request_id, lock=True)
            before = snapshot(request)
            was_pending = request.status is VacationStatus.PENDING
            cancellation = request.cancel_days(
                days,
                by=actor_id,
                now=now,
                today=business_date(now),
                staff_reason=reason,
                by_staff=True,
            )
            await self._requests.save_cancellation(request, cancellation)
            await self._record(actor_id, "attendance.vacation.cancel", request, before)
            if (notifier := self._notifier) is not None:
                await queue_notice(
                    self._uow,
                    self._kicker,
                    lambda: notifier.canceled(
                        request, cancellation, was_pending=was_pending, by_staff=True, now=now
                    ),
                    request_id=request.id,
                )
        return await self.get(cohort_id, request_id)

    async def mark_hrd_processed(
        self, actor_id: uuid.UUID, cohort_id: uuid.UUID, request_id: uuid.UUID
    ) -> AdminVacationView:
        now = self._clock.now()
        async with self._uow:
            request = await self._of_cohort(cohort_id, request_id, lock=True)
            before = snapshot(request)
            request.mark_hrd_processed(by=actor_id, now=now)
            await self._requests.save_hrd(request)
            await self._record(actor_id, "attendance.vacation.hrd_process", request, before)
        return await self.get(cohort_id, request_id)

    async def mark_cancellation_hrd_processed(
        self,
        actor_id: uuid.UUID,
        cohort_id: uuid.UUID,
        request_id: uuid.UUID,
        cancellation_id: uuid.UUID,
    ) -> AdminVacationView:
        now = self._clock.now()
        async with self._uow:
            request = await self._of_cohort(cohort_id, request_id, lock=True)
            before = snapshot(request)
            cancellation = request.cancellation(cancellation_id)
            cancellation.mark_hrd_processed(by=actor_id, now=now)
            await self._requests.save_cancellation_hrd(cancellation)
            await self._record(
                actor_id, "attendance.vacation.cancellation_hrd_process", request, before
            )
            if (notifier := self._notifier) is not None:
                await queue_notice(
                    self._uow,
                    self._kicker,
                    lambda: notifier.refunded(request, cancellation, now),
                    request_id=request.id,
                )
        return await self.get(cohort_id, request_id)

    async def _decided(self, request: VacationRequest, now: datetime) -> None:
        if (notifier := self._notifier) is not None:
            await queue_notice(
                self._uow,
                self._kicker,
                lambda: notifier.decided(request, now),
                request_id=request.id,
            )

    async def pdf_link(self, cohort_id: uuid.UUID, request_id: uuid.UUID) -> str:
        request = await self._of_cohort(cohort_id, request_id)
        if not request.pdf_key:
            raise NotFoundError("휴가신청서가 없습니다.", code="vacation_pdf_not_found")
        cohort = await self._directory.vacation_cohort(cohort_id)
        student = (await self._directory.vacation_students([request.student_id])).get(
            request.student_id
        )
        name = (
            download_name(
                start=request.start_date,
                course_name=cohort.course_name,
                cohort_number=cohort.cohort_number,
                name=student.name,
            )
            if cohort is not None and student is not None
            else f"{request.start_date:%Y%m%d}_휴가신청서.pdf"
        )
        return await self._files.presign_get(request.pdf_key, download_name=name)

    async def _record(
        self, actor_id: uuid.UUID, action: str, request: VacationRequest, before: dict[str, Any]
    ) -> None:
        await self._audit.record(
            actor_user_id=actor_id,
            action=action,
            target_type=TARGET_TYPE,
            target_id=request.id,
            before=before,
            after=snapshot(request),
        )
