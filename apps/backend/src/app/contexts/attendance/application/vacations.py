"""수강생 휴가 신청·조회·취소 (decisions V2~V8·V13, 계획 VA-2).

- 신청은 그 기수의 수강 중 수강생 본인만 한다(V2). 이름·생년월일은 명단, 훈련과정·차수는 HRD 값
  (없으면 과정 이름·기수)으로 PDF를 채운다.
- 서명 이미지(PNG)와 서버가 만든 휴가신청서 PDF를 S3에 먼저 올리고, 수강생 잠금 안에서 다시
  검사한 뒤 저장한다. 저장하지 못하면 올린 파일을 지운다.
- 조회·취소·PDF 링크는 신청한 본인만 한다(수강이 끝나도 된다).
"""

import asyncio
import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Protocol

from app.contexts.attendance.application.alert_sender import AlertKicker
from app.contexts.attendance.application.vacation_notices import VacationNotifier, queue_notice
from app.contexts.attendance.application.vacation_types import VacationCohort, VacationStudent
from app.contexts.attendance.domain.repositories import AttendanceSettingsRepository
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.attendance.domain.vacation import (
    DEFAULT_REASON,
    VacationBalance,
    VacationDay,
    VacationRequest,
    VacationRequestRepository,
    VacationStatus,
    VacationWindow,
    check_new_request,
    clean_reason,
    vacation_balance,
)
from app.core.clock import Clock
from app.core.uow import UnitOfWork
from app.integrations.pdf.vacation_form import VacationForm, download_name
from app.shared.errors import BusinessRuleViolation, NotFoundError, PermissionDeniedError
from app.shared.time import business_date

logger = logging.getLogger(__name__)

SIGNATURE_MAX_BYTES = 500 * 1024  # 서명 이미지 상한 (V13)
PDF_CONTENT_TYPE = "application/pdf"
PNG_CONTENT_TYPE = "image/png"


class VacationDirectory(Protocol):
    """`app.composition.attendance_cohorts`가 구현한다."""

    async def vacation_student(
        self, user_id: uuid.UUID, cohort_id: uuid.UUID
    ) -> VacationStudent | None: ...

    async def vacation_cohort(self, cohort_id: uuid.UUID) -> VacationCohort | None: ...

    async def public_holidays(self, start: date, end: date) -> set[date]: ...


class VacationFiles(Protocol):
    """S3 어댑터(`app.integrations.s3.S3Storage`)가 만족한다."""

    async def put(self, key: str, body: bytes, *, content_type: str) -> None: ...

    async def delete(self, key: str) -> None: ...

    async def presign_get(self, key: str, *, download_name: str | None = None) -> str: ...


@dataclass(frozen=True, slots=True)
class VacationFormValues:
    """휴가신청서 미리보기 값 (V20 ①). PDF와 같은 출처다."""

    name: str
    birth_date: date | None
    course_name: str
    cohort_number: int
    written_on: date
    default_reason: str


@dataclass(frozen=True, slots=True)
class VacationPage:
    items: list[VacationRequest]
    next_cursor: uuid.UUID | None


def _signature_key(request: VacationRequest) -> str:
    return f"vacations/{request.cohort_id}/{request.id}/signature.png"


def _pdf_key(request: VacationRequest) -> str:
    return f"vacations/{request.cohort_id}/{request.id}/vacation_request.pdf"


class StudentVacationService:
    def __init__(
        self,
        *,
        directory: VacationDirectory,
        requests: VacationRequestRepository,
        settings: AttendanceSettingsRepository,
        files: VacationFiles,
        render_pdf: Callable[[VacationForm], bytes],
        check_signature: Callable[[bytes], bool],
        clock: Clock,
        uow: UnitOfWork,
        notifier: VacationNotifier | None = None,
        kicker: AlertKicker | None = None,
    ) -> None:
        """`notifier`가 있으면 새 신청·취소 알림을 큐에 넣는다 (VA-3b, V15)."""
        self._notifier = notifier
        self._kicker = kicker
        self._directory = directory
        self._requests = requests
        self._settings = settings
        self._files = files
        self._render_pdf = render_pdf
        self._check_signature = check_signature
        self._clock = clock
        self._uow = uow

    async def _enrolled(
        self, user_id: uuid.UUID, cohort_id: uuid.UUID
    ) -> tuple[VacationStudent, VacationCohort]:
        cohort = await self._directory.vacation_cohort(cohort_id)
        if cohort is None:
            raise NotFoundError("기수를 찾을 수 없습니다.", code="cohort_not_found")
        student = await self._directory.vacation_student(user_id, cohort_id)
        if student is None or not student.enrolled:
            raise PermissionDeniedError(
                "그 기수를 수강 중인 수강생만 휴가를 신청할 수 있습니다.",
                code="vacation_not_enrolled",
            )
        return student, cohort

    async def _settings_of(self, cohort_id: uuid.UUID) -> AttendanceSettings:
        # 출결 설정을 저장하지 않은 기수는 기본값 (V12 ④)
        return await self._settings.get_by_cohort(cohort_id) or AttendanceSettings(
            cohort_id=cohort_id
        )

    def _window(self, cohort: VacationCohort) -> VacationWindow:
        return VacationWindow(
            opening=cohort.opening,
            closing=cohort.closing,
            today=business_date(self._clock.now()),
        )

    async def balance(self, user_id: uuid.UUID, cohort_id: uuid.UUID) -> VacationBalance:
        student, cohort = await self._enrolled(user_id, cohort_id)
        window = self._window(cohort)
        holidays = await self._directory.public_holidays(
            min(window.first_selectable, cohort.closing), cohort.closing
        )
        return vacation_balance(
            window=window,
            settings=await self._settings_of(cohort_id),
            public_holidays=holidays,
            existing=await self._requests.of_student(student.student_id),
        )

    async def form(self, user_id: uuid.UUID, cohort_id: uuid.UUID) -> VacationFormValues:
        """휴가신청서에 들어갈 값 (화면이 양식을 그린다, V20 ①)."""
        student, cohort = await self._enrolled(user_id, cohort_id)
        return VacationFormValues(
            name=student.name,
            birth_date=student.birth_date,
            course_name=cohort.course_name,
            cohort_number=cohort.cohort_number,
            written_on=business_date(self._clock.now()),
            default_reason=DEFAULT_REASON,
        )

    async def check(
        self, user_id: uuid.UUID, cohort_id: uuid.UUID, *, start: date, end: date
    ) -> list[date]:
        """신청과 같은 규칙으로 기간을 검사하고 휴가로 쓰는 훈련일을 돌려준다 (저장 없음, V20 ③)."""
        student, cohort = await self._enrolled(user_id, cohort_id)
        return check_new_request(
            window=self._window(cohort),
            start=start,
            end=end,
            settings=await self._settings_of(cohort_id),
            public_holidays=await self._directory.public_holidays(start, max(start, end)),
            existing=await self._requests.of_student(student.student_id),
        )

    async def submit(
        self,
        user_id: uuid.UUID,
        cohort_id: uuid.UUID,
        *,
        start: date,
        end: date,
        reason: str | None,
        signature: bytes,
    ) -> VacationRequest:
        if not signature or len(signature) > SIGNATURE_MAX_BYTES:
            raise BusinessRuleViolation(
                "서명 이미지는 500KB까지 올릴 수 있습니다.", code="vacation_signature_too_large"
            )
        if not self._check_signature(signature):
            raise BusinessRuleViolation(
                "서명 이미지는 PNG 파일이어야 합니다.", code="vacation_signature_invalid"
            )
        text = clean_reason(reason)
        student, cohort = await self._enrolled(user_id, cohort_id)
        window = self._window(cohort)
        settings = await self._settings_of(cohort_id)
        holidays = await self._directory.public_holidays(start, max(start, end))

        def check(existing: list[VacationRequest]) -> list[date]:
            return check_new_request(
                window=window,
                start=start,
                end=end,
                settings=settings,
                public_holidays=holidays,
                existing=existing,
            )

        # 파일을 올리기 전에 먼저 걸러 낸다 (저장 직전에 잠금 안에서 다시 본다)
        days = check(await self._requests.of_student(student.student_id))
        now = self._clock.now()
        request = VacationRequest(
            cohort_id=cohort_id,
            student_id=student.student_id,
            applicant_id=user_id,
            status=VacationStatus.PENDING,
            start_date=start,
            end_date=end,
            reason=text,
            signature_image_key="",
            days=[VacationDay(day=d) for d in days],
            created_at=now,
        )
        request.signature_image_key = _signature_key(request)
        request.pdf_key = _pdf_key(request)
        form = VacationForm(
            name=student.name,
            birth_date=student.birth_date,
            course_name=cohort.course_name,
            cohort_number=cohort.cohort_number,
            start_date=start,
            end_date=end,
            day_count=len(days),
            reason=text or DEFAULT_REASON,
            written_on=window.today,
            signature_png=signature,
        )
        pdf = await asyncio.to_thread(self._render_pdf, form)
        await self._files.put(request.signature_image_key, signature, content_type=PNG_CONTENT_TYPE)
        await self._files.put(request.pdf_key, pdf, content_type=PDF_CONTENT_TYPE)
        try:
            async with self._uow:
                await self._requests.lock_student(student.student_id)
                check(await self._requests.of_student(student.student_id))
                await self._requests.add(request)
                if (notifier := self._notifier) is not None:
                    await queue_notice(
                        self._uow,
                        self._kicker,
                        lambda: notifier.requested(request, now),
                        request_id=request.id,
                    )
        except BaseException:
            await self._discard(request)
            raise
        return request

    async def _discard(self, request: VacationRequest) -> None:
        for key in (request.signature_image_key, request.pdf_key):
            if key:
                try:
                    await self._files.delete(key)
                except Exception:  # 정리 실패는 신청 결과에 영향을 주지 않는다
                    logger.warning("휴가 신청 파일 정리 실패: request_id=%s", request.id)

    async def page(
        self,
        user_id: uuid.UUID,
        cohort_id: uuid.UUID,
        *,
        cursor: uuid.UUID | None,
        limit: int,
    ) -> VacationPage:
        rows = await self._requests.page_of_applicant(
            user_id, cohort_id, before=cursor, limit=limit + 1
        )
        items = rows[:limit]
        return VacationPage(
            items=items, next_cursor=items[-1].id if len(rows) > limit and items else None
        )

    async def get(self, user_id: uuid.UUID, request_id: uuid.UUID) -> VacationRequest:
        request = await self._requests.get(request_id)
        if request is None or request.applicant_id != user_id:
            raise NotFoundError("휴가 신청을 찾을 수 없습니다.", code="vacation_not_found")
        return request

    async def cancel(
        self, user_id: uuid.UUID, request_id: uuid.UUID, days: list[date]
    ) -> VacationRequest:
        await self.get(user_id, request_id)
        now = self._clock.now()
        async with self._uow:
            request = await self._requests.get(request_id, lock=True)
            if request is None:
                raise NotFoundError("휴가 신청을 찾을 수 없습니다.", code="vacation_not_found")
            was_pending = request.status is VacationStatus.PENDING
            cancellation = request.cancel_days(days, by=user_id, now=now, today=business_date(now))
            await self._requests.save_cancellation(request, cancellation)
            if (notifier := self._notifier) is not None:
                canceled = request
                await queue_notice(
                    self._uow,
                    self._kicker,
                    lambda: notifier.canceled(
                        canceled, cancellation, was_pending=was_pending, by_staff=False, now=now
                    ),
                    request_id=request.id,
                )
        return request

    async def pdf_link(self, user_id: uuid.UUID, request_id: uuid.UUID) -> str:
        """휴가신청서 PDF presigned GET (만료는 S3 설정, 기본 10분)."""
        request = await self.get(user_id, request_id)
        if not request.pdf_key:
            raise NotFoundError("휴가신청서가 없습니다.", code="vacation_pdf_not_found")
        cohort = await self._directory.vacation_cohort(request.cohort_id)
        student = await self._directory.vacation_student(request.applicant_id, request.cohort_id)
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
