"""휴가 신청 알림 (decisions V10·V15, 계획 VA-3b-1).

- `VacationNotifier`: 신청·처리 서비스가 같은 트랜잭션 안에서 부른다. 문구를 그때 값으로 만들어
  출결 발송 큐에 넣는다(출결 설정의 Slack·DM 스위치와 종류 스위치가 켜진 기수만).
  - 새 휴가 신청 → Slack. 처음 처리될 때(승인·반려, 승인 전 모두 취소) 그 알림을 결과 줄로 한 번
    고친다(보내기 전이면 보낼 문구를 바꾼다).
  - 수강생 취소 → Slack. 승인 → DM, 반려 → DM, 운영진 취소 → DM, 취소 묶음 HRD 처리 완료(반납) → DM.
- `VacationNoticeSender`: 출결 발송 작업이 매분(그리고 처리 직후 깨워서) 돌린다. 보낼 때 스위치를
  다시 보고 꺼졌으면 취소, 과정 알림 채널이나 수강생 Discord ID가 없으면 실패로 남긴다.
  Discord가 console이면 보내지 않고 보낸 것으로 기록한다. 날이 지나도 보낸다.
"""

import logging
import uuid
from collections.abc import Awaitable, Callable, Collection
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Protocol

from app.contexts.attendance.application.alert_sender import AlertKicker
from app.contexts.attendance.application.roster import RosterStudent
from app.contexts.attendance.application.settings_service import AlertStaff, AttendanceCohort
from app.contexts.attendance.application.vacation_types import VacationCohort, VacationStudent
from app.contexts.attendance.domain.delivery import (
    BATCH_SIZE,
    SendOutcome,
    failure_outcome,
    update_retry,
)
from app.contexts.attendance.domain.enums import (
    DeliveryKind,
    DeliveryStatus,
    DmKind,
    SlackAlertKind,
)
from app.contexts.attendance.domain.messaging import (
    DiscordDirectory,
    MessagingError,
    SlackPoster,
)
from app.contexts.attendance.domain.repositories import AttendanceSettingsRepository
from app.contexts.attendance.domain.vacation import (
    DEFAULT_REASON,
    VacationCancellation,
    VacationDayStatus,
    VacationRequest,
    VacationRequestRepository,
    VacationStatus,
    VacationWindow,
    available_now,
)
from app.contexts.attendance.domain.vacation_notices import (
    RequestAlertValues,
    SlackDraft,
    VacationJob,
    VacationOutcome,
    VacationUpdateJob,
    approved_dm,
    cancel_alert,
    day_ranges,
    delivery_id,
    plain_ranges,
    refunded_dm,
    rejected_dm,
    request_alert,
    staff_canceled_dm,
    vacation_url,
)
from app.core.clock import Clock
from app.core.uow import UnitOfWork
from app.shared.time import business_date

logger = logging.getLogger(__name__)

CONSOLE_MESSAGE_ID = "console"


class VacationNoticeStore(Protocol):
    """`infrastructure.vacation_notices.TortoiseVacationNoticeStore`."""

    async def enqueue_alert(
        self,
        *,
        delivery_id: str,
        cohort_id: uuid.UUID,
        request_id: uuid.UUID,
        notice: SlackAlertKind,
        draft: SlackDraft,
        values: dict[str, object] | None,
        now: datetime,
    ) -> bool: ...

    async def enqueue_dm(
        self,
        *,
        delivery_id: str,
        cohort_id: uuid.UUID,
        request_id: uuid.UUID,
        student_id: uuid.UUID,
        notice: str,
        content: str,
        now: datetime,
    ) -> bool: ...

    async def revise_request_alert(
        self, request_id: uuid.UUID, draft: SlackDraft, outcome: VacationOutcome, now: datetime
    ) -> bool: ...

    async def request_alert_values(self, request_id: uuid.UUID) -> dict[str, object] | None: ...

    async def claim(self, now: datetime, kinds: list[DeliveryKind]) -> VacationJob | None: ...

    async def finish(
        self,
        job: VacationJob,
        outcome: SendOutcome,
        *,
        channel_id: str | None,
        ts: str | None,
        now: datetime,
    ) -> None: ...

    async def claim_update(self, now: datetime) -> VacationUpdateJob | None: ...

    async def finish_update(
        self, job: VacationUpdateJob, *, error: str | None, retry_at: datetime | None
    ) -> None: ...


class VacationNoticeDirectory(Protocol):
    """`app.composition.attendance_cohorts`가 구현한다."""

    async def cohort(self, cohort_id: uuid.UUID) -> AttendanceCohort | None: ...

    async def alert_staff(self, cohort_id: uuid.UUID) -> AlertStaff: ...

    async def vacation_cohort(self, cohort_id: uuid.UUID) -> VacationCohort | None: ...

    async def vacation_students(
        self, student_ids: Collection[uuid.UUID]
    ) -> dict[uuid.UUID, VacationStudent]: ...

    async def roster(self, cohort_id: uuid.UUID) -> list[RosterStudent]: ...


def cohort_label(cohort: AttendanceCohort | None) -> str:
    """'과정 이름 N기' (출결 알림과 같음, T74)."""
    if cohort is None:
        return ""
    return f"{cohort.bootcamp_name or cohort.bootcamp_code} {cohort.cohort_number}기"


def _days_of(request: VacationRequest, cancellation: VacationCancellation) -> list[date]:
    return sorted(d.day for d in request.days if d.cancellation_id == cancellation.id)


async def queue_notice(
    uow: UnitOfWork,
    kicker: AlertKicker | None,
    call: Callable[[], Awaitable[None]],
    *,
    request_id: uuid.UUID,
) -> None:
    """열린 트랜잭션 안에서 알림을 큐에 넣는다. 실패해도 휴가 처리는 되돌리지 않는다(savepoint).
    커밋 뒤 발송 작업을 바로 깨운다."""
    try:
        async with uow.savepoint():
            await call()
    except Exception:
        logger.exception("휴가 알림을 큐에 넣지 못했습니다 (신청 %s)", request_id)
        return
    if kicker is not None:
        uow.on_commit(kicker.kick)


class VacationNotifier:
    def __init__(
        self,
        *,
        directory: VacationNoticeDirectory,
        requests: VacationRequestRepository,
        store: VacationNoticeStore,
        settings: AttendanceSettingsRepository,
        frontend_base_url: str,
    ) -> None:
        self._directory = directory
        self._requests = requests
        self._store = store
        self._settings = settings
        self._frontend = frontend_base_url.rstrip("/")

    async def _slack_on(self, cohort_id: uuid.UUID, kind: SlackAlertKind) -> bool:
        settings = await self._settings.get_by_cohort(cohort_id)
        return settings is not None and settings.slack_alert_on(kind)

    async def _dm_on(self, cohort_id: uuid.UUID, kind: DmKind) -> bool:
        settings = await self._settings.get_by_cohort(cohort_id)
        return settings is not None and settings.dm_on(kind)

    async def _available(self, request: VacationRequest, now: datetime) -> int:
        cohort = await self._directory.vacation_cohort(request.cohort_id)
        if cohort is None:
            return 0
        window = VacationWindow(
            opening=cohort.opening, closing=cohort.closing, today=business_date(now)
        )
        return available_now(
            window=window, existing=await self._requests.of_student(request.student_id)
        )

    async def _name(self, request: VacationRequest) -> str:
        students = await self._directory.vacation_students([request.student_id])
        student = students.get(request.student_id)
        return student.name if student else "(이름 없음)"

    async def _slack_people(
        self, cohort_id: uuid.UUID
    ) -> tuple[str, tuple[str, ...], dict[str, str]]:
        """(기수 표시, 태그 — 조교 + 매니저, 태그 이름)."""
        cohort = await self._directory.cohort(cohort_id)
        staff = await self._directory.alert_staff(cohort_id)
        members = [m for m in (*staff.assistants, *staff.managers) if m.slack_member_id]
        tags = tuple(dict.fromkeys(m.slack_member_id for m in members if m.slack_member_id))
        names = {m.slack_member_id: m.name for m in members if m.slack_member_id}
        return cohort_label(cohort), tags, names

    async def requested(self, request: VacationRequest, now: datetime) -> None:
        kind = SlackAlertKind.VACATION_REQUESTED
        if not await self._slack_on(request.cohort_id, kind):
            return
        label, tags, names = await self._slack_people(request.cohort_id)
        all_days = [d.day for d in request.days]
        values = RequestAlertValues(
            target=f"{label} {await self._name(request)}".strip(),
            days=day_ranges(all_days, all_days),
            reason=request.reason or DEFAULT_REASON,
            available=await self._available(request, now),
            tags=tags,
            mention_names=names,
            url=vacation_url(self._frontend, request.cohort_id, request.id),
        )
        await self._store.enqueue_alert(
            delivery_id=delivery_id(DeliveryKind.VACATION_ALERT, request.id, kind),
            cohort_id=request.cohort_id,
            request_id=request.id,
            notice=kind,
            draft=request_alert(values),
            values=dict(values.to_json()),
            now=now,
        )

    async def _settle(
        self, request: VacationRequest, outcome: VacationOutcome, now: datetime
    ) -> None:
        """새 휴가 신청 알림을 처음 처리 결과로 고친다 (한 번만)."""
        data = await self._store.request_alert_values(request.id)
        if data is None:
            return
        values = RequestAlertValues.from_json(dict(data))
        await self._store.revise_request_alert(
            request.id, request_alert(values, outcome), outcome, now
        )

    async def _dm(
        self,
        request: VacationRequest,
        source_id: uuid.UUID,
        kind: DmKind,
        content: str,
        now: datetime,
    ) -> None:
        await self._store.enqueue_dm(
            delivery_id=delivery_id(DeliveryKind.VACATION_DM, source_id, kind),
            cohort_id=request.cohort_id,
            request_id=request.id,
            student_id=request.student_id,
            notice=kind.value,
            content=content,
            now=now,
        )

    async def decided(self, request: VacationRequest, now: datetime) -> None:
        """승인·반려 직후."""
        approved = request.status is VacationStatus.APPROVED
        await self._settle(
            request, VacationOutcome.APPROVED if approved else VacationOutcome.REJECTED, now
        )
        kind = DmKind.VACATION_APPROVED if approved else DmKind.VACATION_REJECTED
        if not await self._dm_on(request.cohort_id, kind):
            return
        all_days = [d.day for d in request.days]
        name = await self._name(request)
        if approved:
            content = approved_dm(name, day_ranges(request.active_days, all_days))
        else:
            rejected = sorted(d.day for d in request.days if d.status is VacationDayStatus.REJECTED)
            content = rejected_dm(
                name,
                day_ranges(rejected, all_days),
                len(rejected),
                request.reject_reason or "",
            )
        await self._dm(request, request.id, kind, content, now)

    async def canceled(
        self,
        request: VacationRequest,
        cancellation: VacationCancellation,
        *,
        was_pending: bool,
        by_staff: bool,
        now: datetime,
    ) -> None:
        """취소 직후. 수강생 취소는 Slack, 운영진 취소는 DM.

        승인 전에 모두 취소되면 새 휴가 신청 알림을 '취소됨'으로 고친다.
        """
        if was_pending and not request.active_days:
            await self._settle(request, VacationOutcome.CANCELED, now)
        all_days = [d.day for d in request.days]
        days = _days_of(request, cancellation)
        if by_staff:
            kind = DmKind.VACATION_STAFF_CANCELED
            if await self._dm_on(request.cohort_id, kind):
                content = staff_canceled_dm(
                    await self._name(request),
                    day_ranges(days, all_days),
                    len(days),
                    cancellation.reason or "",
                    hrd=cancellation.requires_hrd,
                )
                await self._dm(request, cancellation.id, kind, content, now)
            return
        slack = SlackAlertKind.VACATION_CANCELED
        if not await self._slack_on(request.cohort_id, slack):
            return
        label, tags, names = await self._slack_people(request.cohort_id)
        draft = cancel_alert(
            target=f"{label} {await self._name(request)}".strip(),
            days=day_ranges(days, all_days),
            available=await self._available(request, now),
            tags=tags,
            mention_names=names,
            url=vacation_url(self._frontend, request.cohort_id, request.id),
        )
        await self._store.enqueue_alert(
            delivery_id=delivery_id(DeliveryKind.VACATION_ALERT, cancellation.id, slack),
            cohort_id=request.cohort_id,
            request_id=request.id,
            notice=slack,
            draft=draft,
            values=None,
            now=now,
        )

    async def refunded(
        self, request: VacationRequest, cancellation: VacationCancellation, now: datetime
    ) -> None:
        """취소 묶음 HRD 처리 완료(반납) 직후."""
        kind = DmKind.VACATION_REFUNDED
        if not await self._dm_on(request.cohort_id, kind):
            return
        days = _days_of(request, cancellation)
        after = await self._available(request, now)
        content = refunded_dm(
            await self._name(request),
            plain_ranges(days, [d.day for d in request.days]),
            max(0, after - len(days)),
            after,
        )
        await self._dm(request, cancellation.id, kind, content, now)


@dataclass
class VacationSendSummary:
    results: dict[str, int] = field(default_factory=dict)
    updated: int = 0
    update_failed: int = 0

    def count(self, status: DeliveryStatus) -> None:
        self.results[status.value] = self.results.get(status.value, 0) + 1


class VacationNoticeSender:
    def __init__(
        self,
        *,
        store: VacationNoticeStore,
        settings: AttendanceSettingsRepository,
        directory: VacationNoticeDirectory,
        poster: SlackPoster | None,
        dm_ready: bool,
        discord: DiscordDirectory | None,
        clock: Clock,
    ) -> None:
        """`poster`가 None이면 Slack은 보내지 않고 둔다. `dm_ready`이고 `discord`가 None이면
        console(보내지 않고 로그만)."""
        self._store = store
        self._settings = settings
        self._directory = directory
        self._poster = poster
        self._dm_ready = dm_ready
        self._discord = discord
        self._clock = clock

    async def run(self) -> VacationSendSummary:
        summary = VacationSendSummary()
        kinds = [
            *([DeliveryKind.VACATION_ALERT] if self._poster is not None else []),
            *([DeliveryKind.VACATION_DM] if self._dm_ready else []),
        ]
        rosters: dict[uuid.UUID, dict[uuid.UUID, RosterStudent]] = {}
        for _ in range(BATCH_SIZE):
            job = await self._store.claim(self._clock.now(), kinds)
            if job is None:
                break
            if job.kind is DeliveryKind.VACATION_ALERT:
                summary.count(await self._send_slack(job))
            else:
                summary.count(await self._send_dm(job, rosters))
        if self._poster is not None:
            for _ in range(BATCH_SIZE):
                update = await self._store.claim_update(self._clock.now())
                if update is None:
                    break
                if await self._update(update):
                    summary.updated += 1
                else:
                    summary.update_failed += 1
        return summary

    async def _finish(
        self,
        job: VacationJob,
        outcome: SendOutcome,
        *,
        channel_id: str | None = None,
        ts: str | None = None,
    ) -> DeliveryStatus:
        await self._store.finish(job, outcome, channel_id=channel_id, ts=ts, now=self._clock.now())
        return outcome.status

    async def _send_slack(self, job: VacationJob) -> DeliveryStatus:
        kind = SlackAlertKind(job.notice) if job.notice in SlackAlertKind else None
        settings = await self._settings.get_by_cohort(job.cohort_id)
        if kind is None or job.draft is None:
            return await self._finish(job, SendOutcome(DeliveryStatus.CANCELLED, "not_alert"))
        if settings is None or not settings.slack_alert_on(kind):
            return await self._finish(job, SendOutcome(DeliveryStatus.CANCELLED, "alerts_off"))
        cohort = await self._directory.cohort(job.cohort_id)
        channel_id = cohort.slack_channel_id if cohort else None
        if not channel_id or self._poster is None:
            return await self._finish(job, SendOutcome(DeliveryStatus.FAILED, "no_channel"))
        draft = job.draft
        try:
            posted = await self._poster.post(channel_id, draft.text, draft.blocks, draft.color)
        except MessagingError as e:
            outcome = failure_outcome(e.reason, attempts=job.attempts, now=self._clock.now())
            logger.warning(
                "휴가 Slack 알림 실패 (발송 %s, 이유 %s → %s)", job.id, e.reason, outcome.status
            )
            return await self._finish(job, outcome)
        return await self._finish(
            job, SendOutcome(DeliveryStatus.SENT), channel_id=posted.channel_id, ts=posted.ts
        )

    async def _send_dm(
        self, job: VacationJob, rosters: dict[uuid.UUID, dict[uuid.UUID, RosterStudent]]
    ) -> DeliveryStatus:
        kind = DmKind(job.notice) if job.notice in DmKind else None
        settings = await self._settings.get_by_cohort(job.cohort_id)
        if kind is None or job.content is None or job.student_id is None:
            return await self._finish(job, SendOutcome(DeliveryStatus.CANCELLED, "not_dm"))
        if settings is None or not settings.dm_on(kind):
            return await self._finish(job, SendOutcome(DeliveryStatus.CANCELLED, "dm_off"))
        if job.cohort_id not in rosters:
            students = await self._directory.roster(job.cohort_id)
            rosters[job.cohort_id] = {s.student_id: s for s in students}
        student = rosters[job.cohort_id].get(job.student_id)
        if student is None:
            return await self._finish(job, SendOutcome(DeliveryStatus.CANCELLED, "student_missing"))
        user_id = student.link.discord_user_id
        if not user_id:
            return await self._finish(job, SendOutcome(DeliveryStatus.FAILED, "no_discord_id"))
        if self._discord is None:
            logger.info("휴가 수강생 DM (console, 발송 %s)", job.id)
            return await self._finish(job, SendOutcome(DeliveryStatus.SENT), ts=CONSOLE_MESSAGE_ID)
        try:
            await self._discord.send_direct_message(user_id, job.content)
        except MessagingError as e:
            outcome = failure_outcome(e.reason, attempts=job.attempts, now=self._clock.now())
            logger.warning(
                "휴가 수강생 DM 실패 (발송 %s, 이유 %s → %s)", job.id, e.reason, outcome.status
            )
            return await self._finish(job, outcome)
        return await self._finish(job, SendOutcome(DeliveryStatus.SENT))

    async def _update(self, job: VacationUpdateJob) -> bool:
        if self._poster is None:
            return False
        draft = job.draft
        try:
            await self._poster.update(job.channel_id, job.ts, draft.text, draft.blocks, draft.color)
        except MessagingError as e:
            retry_at = update_retry(attempts=job.attempts, now=self._clock.now())
            logger.warning("휴가 Slack 알림 고치기 실패 (발송 %s, 이유 %s)", job.id, e.reason)
            await self._store.finish_update(job, error=e.reason, retry_at=retry_at)
            return False
        await self._store.finish_update(job, error=None, retry_at=None)
        return True
