"""출결 정정 기록 (decisions T56·T57, 계획 AT-12b).

- 만들기: 근거 히스토리(같은 수강생·같은 날 확인 필요)를 고르면 '정정 요청함' 확인 완료로 묶는다.
- 수정: 바꿀 칸만 받는다. 반영 대기면 요청 내용·사유·메모·근거, 반영됨·미반영이면 메모만.
  근거에서 빠진 히스토리는 확인 대기로 돌아간다.
- 취소: 반영 대기만. 행은 '취소'로 남고 근거 히스토리는 확인 대기로 돌아간다.
- 반영 비교·30일 미반영은 HRD 동기화(`hrd_sync`)가 한다.
- 잠금 순서는 정정 → 히스토리(id 순)다. 변경은 감사 로그에 남긴다.
- 묶거나 푼 근거 히스토리의 보낸 Slack 알림은 다시 그리도록 예약한다(T58 ④, 취소면 버튼이 돌아옴).
- 수강생 DM을 켠 기수면 만들 때·요청 출결 코드가 바뀐 수정·취소 때 수강생 DM을 넣는다
  (T63 ⑤~⑦, 처리한 그날 안에 보냄).
- HRD 훈련생 ID가 없는 수강생도 만들 수 있다. 응답의 `hrd_linked`로 화면이 Airtable 고유 ID 입력을
  안내한다(T57).
"""

import dataclasses
import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.contexts.attendance.application.alert_sender import AlertKicker
from app.contexts.attendance.application.history_check import (
    MAX_LIMIT,
    HistoryDirectory,
    HistoryView,
)
from app.contexts.attendance.application.roster import RosterStudent
from app.contexts.attendance.domain import correction as rules
from app.contexts.attendance.domain.correction import (
    Correction,
    CorrectionQuery,
    CorrectionRequest,
    CorrectionStatus,
    request_label,
)
from app.contexts.attendance.domain.enums import DmKind
from app.contexts.attendance.domain.history_check import HistoryRecord
from app.contexts.attendance.domain.hrd_sync import HrdDayValues
from app.contexts.attendance.domain.repositories import (
    AttendanceRecordStore,
    AttendanceSettingsRepository,
    CorrectionStore,
    DeliveryStore,
    HistoryStore,
)
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.attendance.domain.student_dm import PREVIOUS_KEY, REQUEST_KEY, DmTrigger
from app.contexts.audit.application.recorder import AuditRecorder
from app.core.clock import Clock
from app.core.uow import UnitOfWork
from app.shared.errors import NotFoundError
from app.shared.ids import new_id
from app.shared.time import business_date


@dataclass(frozen=True, slots=True)
class CorrectionView:
    correction: Correction
    student_name: str
    hrd_linked: bool  # 수강생에게 HRD 훈련생 ID가 있는지 (T57)
    requested_by_name: str | None
    canceled_by_name: str | None


@dataclass(frozen=True, slots=True)
class CorrectionDetail:
    view: CorrectionView
    histories: list[HistoryView]  # 근거 히스토리
    hrd: HrdDayValues | None  # 그날 지금 HRD 값


@dataclass(frozen=True, slots=True)
class CorrectionPage:
    items: list[CorrectionView]
    counts: dict[CorrectionStatus, int]
    next_cursor: uuid.UUID | None


def _not_found() -> NotFoundError:
    return NotFoundError(
        "출결 정정 기록을 찾을 수 없습니다.", code="attendance_correction_not_found"
    )


def _history_not_found() -> NotFoundError:
    return NotFoundError("히스토리를 찾을 수 없습니다.", code="attendance_history_not_found")


class CorrectionService:
    def __init__(
        self,
        *,
        corrections: CorrectionStore,
        histories: HistoryStore,
        records: AttendanceRecordStore,
        directory: HistoryDirectory,
        settings: AttendanceSettingsRepository,
        deliveries: DeliveryStore,
        alerts: AlertKicker,
        audit: AuditRecorder,
        clock: Clock,
        uow: UnitOfWork,
    ) -> None:
        self._settings = settings
        self._deliveries = deliveries
        self._alerts = alerts
        self._corrections = corrections
        self._histories = histories
        self._records = records
        self._directory = directory
        self._audit = audit
        self._clock = clock
        self._uow = uow

    async def page(self, cohort_id: uuid.UUID, query: CorrectionQuery) -> CorrectionPage:
        limit = max(1, min(query.limit, MAX_LIMIT))
        page = CorrectionQuery(
            start=query.start,
            end=query.end,
            student_id=query.student_id,
            statuses=query.statuses,
            before=query.before,
            limit=limit + 1,
        )
        found = await self._corrections.list_corrections(cohort_id, page)
        counts = await self._corrections.count_corrections(cohort_id, query)
        more = len(found) > limit
        found = found[:limit]
        items = await self._views(cohort_id, found)
        return CorrectionPage(
            items=items, counts=counts, next_cursor=found[-1].id if more else None
        )

    async def get(self, cohort_id: uuid.UUID, correction_id: uuid.UUID) -> CorrectionDetail:
        correction = await self._corrections.get_correction(cohort_id, correction_id)
        if correction is None:
            raise _not_found()
        (view,) = await self._views(cohort_id, [correction])
        records = []
        for history_id in correction.history_ids:
            record = await self._histories.get_history(cohort_id, history_id)
            if record is not None:
                records.append(record)
        records.sort(key=lambda r: (r.occurred_at, r.id))
        hrd = await self._records.hrd_values(cohort_id, correction.attend_date)
        return CorrectionDetail(
            view=view,
            histories=await self._history_views(cohort_id, records),
            hrd=hrd.get(correction.student_id),
        )

    async def create(
        self,
        cohort_id: uuid.UUID,
        *,
        request: CorrectionRequest,
        memo: str | None,
        history_ids: Iterable[uuid.UUID],
        actor_id: uuid.UUID,
    ) -> CorrectionDetail:
        now = self._clock.now()
        async with self._uow:
            histories = await self._lock_histories(cohort_id, set(history_ids))
            correction = rules.create(
                correction_id=new_id(),
                cohort_id=cohort_id,
                request=request,
                memo=memo,
                histories=histories,
                actor_id=actor_id,
                now=now,
                today=business_date(now),
            )
            await self._corrections.add_correction(correction)
            for history in histories:
                await self._histories.save_check(rules.bind(history, actor_id=actor_id, now=now))
            await self._redraw_alerts(correction.history_ids, now)
            await self._enqueue_dm(
                correction, DmKind.CORRECTION_CREATED, now, {REQUEST_KEY: _label(correction)}
            )
            await self._audit.record(
                actor_user_id=actor_id,
                action="attendance.correction.create",
                target_type="attendance_correction",
                target_id=correction.id,
                after=_snapshot(correction),
            )
        return await self.get(cohort_id, correction.id)

    async def update(
        self,
        cohort_id: uuid.UUID,
        correction_id: uuid.UUID,
        *,
        request_changes: Mapping[str, Any] | None,  # CorrectionRequest 칸 이름 → 새 값
        memo: str | None,
        memo_set: bool,
        history_ids: Iterable[uuid.UUID] | None,
        actor_id: uuid.UUID,
    ) -> CorrectionDetail:
        now = self._clock.now()
        async with self._uow:
            correction = await self._corrections.get_correction(cohort_id, correction_id, lock=True)
            if correction is None:
                raise _not_found()
            wanted = set(history_ids) if history_ids is not None else None
            current = set(correction.history_ids)
            locked: dict[uuid.UUID, HistoryRecord] = {}
            # 반영 대기가 아니면 빈 목록을 넘겨 도메인이 '고칠 수 없음'으로 막게 한다
            new_evidence: list[HistoryRecord] | None = [] if wanted is not None else None
            if wanted is not None and correction.status is CorrectionStatus.PENDING:
                locked = {h.id: h for h in await self._lock_histories(cohort_id, current | wanted)}
                # 이미 이 정정에 묶인 근거는 확인 대기로 본 뒤 다시 검사한다
                new_evidence = [
                    rules.unbind(locked[i]) if i in current else locked[i] for i in sorted(wanted)
                ]
            request = (
                dataclasses.replace(correction.request, **request_changes)
                if request_changes
                else None
            )
            updated = rules.update(
                correction,
                request=request,
                memo=memo,
                memo_set=memo_set,
                histories=new_evidence,
            )
            await self._corrections.save_correction(updated)
            for history_id in sorted(current - set(updated.history_ids)):
                await self._histories.save_check(rules.unbind(locked[history_id]))
            for history_id in sorted(set(updated.history_ids) - current):
                await self._histories.save_check(
                    rules.bind(locked[history_id], actor_id=actor_id, now=now)
                )
            await self._redraw_alerts(current ^ set(updated.history_ids), now)
            if updated.request.code != correction.request.code:
                await self._enqueue_dm(
                    updated,
                    DmKind.CORRECTION_CHANGED,
                    now,
                    {PREVIOUS_KEY: _label(correction), REQUEST_KEY: _label(updated)},
                )
            await self._audit.record(
                actor_user_id=actor_id,
                action="attendance.correction.update",
                target_type="attendance_correction",
                target_id=correction.id,
                before=_snapshot(correction),
                after=_snapshot(updated),
            )
        return await self.get(cohort_id, correction_id)

    async def cancel(
        self, cohort_id: uuid.UUID, correction_id: uuid.UUID, *, actor_id: uuid.UUID
    ) -> CorrectionDetail:
        now = self._clock.now()
        async with self._uow:
            correction = await self._corrections.get_correction(cohort_id, correction_id, lock=True)
            if correction is None:
                raise _not_found()
            canceled = rules.cancel(correction, actor_id=actor_id, now=now)
            histories = await self._lock_histories(cohort_id, set(correction.history_ids))
            await self._corrections.save_correction(canceled)
            for history in histories:
                await self._histories.save_check(rules.unbind(history))
            await self._redraw_alerts(correction.history_ids, now)
            await self._enqueue_dm(
                canceled, DmKind.CORRECTION_CANCELED, now, {REQUEST_KEY: _label(canceled)}
            )
            await self._audit.record(
                actor_user_id=actor_id,
                action="attendance.correction.cancel",
                target_type="attendance_correction",
                target_id=correction.id,
                before=_snapshot(correction),
                after=_snapshot(canceled),
            )
        return await self.get(cohort_id, correction_id)

    async def _enqueue_dm(
        self, correction: Correction, kind: DmKind, now: datetime, values: dict[str, str]
    ) -> None:
        """출결 정정 수강생 DM (T63). DM을 끈 기수는 넣지 않고, 커밋 뒤 발송을 깨운다."""
        settings = await self._settings.get_by_cohort(correction.cohort_id) or AttendanceSettings(
            cohort_id=correction.cohort_id
        )
        if not settings.student_dm_enabled:
            return
        trigger = DmTrigger(kind, now, correction_id=correction.id, values=tuple(values.items()))
        await self._deliveries.enqueue_dms(
            correction.cohort_id,
            correction.student_id,
            [trigger],
            revision=settings.delivery_revision,
            now=now,
        )
        self._uow.on_commit(self._alerts.kick)

    async def _redraw_alerts(self, history_ids: Iterable[uuid.UUID], now: datetime) -> None:
        """묶거나 푼 근거의 보낸 Slack 알림을 고치도록 예약하고 커밋 뒤 발송을 깨운다 (T58 ④)."""
        ids = sorted(set(history_ids))
        if not ids:
            return
        await self._deliveries.request_updates(ids, now)
        self._uow.on_commit(self._alerts.kick)

    async def _lock_histories(
        self, cohort_id: uuid.UUID, ids: set[uuid.UUID]
    ) -> list[HistoryRecord]:
        """id 순으로 잠근다. 기수에 없는 히스토리는 404."""
        found = []
        for history_id in sorted(ids):
            record = await self._histories.get_history(cohort_id, history_id, lock=True)
            if record is None:
                raise _history_not_found()
            found.append(record)
        return found

    async def _students(self, cohort_id: uuid.UUID) -> dict[uuid.UUID, RosterStudent]:
        return {s.student_id: s for s in await self._directory.roster(cohort_id)}

    async def _views(
        self, cohort_id: uuid.UUID, corrections: list[Correction]
    ) -> list[CorrectionView]:
        if not corrections:
            return []
        students = await self._students(cohort_id)
        user_ids = {c.requested_by for c in corrections if c.requested_by} | {
            c.canceled_by for c in corrections if c.canceled_by
        }
        users = await self._directory.user_names(user_ids) if user_ids else {}
        views = []
        for c in corrections:
            student = students.get(c.student_id)
            views.append(
                CorrectionView(
                    correction=c,
                    student_name=student.name if student else "",
                    hrd_linked=bool(student and student.hrd_trainee_id),
                    requested_by_name=users.get(c.requested_by) if c.requested_by else None,
                    canceled_by_name=users.get(c.canceled_by) if c.canceled_by else None,
                )
            )
        return views

    async def _history_views(
        self, cohort_id: uuid.UUID, records: list[HistoryRecord]
    ) -> list[HistoryView]:
        if not records:
            return []
        students = await self._students(cohort_id)
        checkers = {r.checked_by for r in records if r.checked_by is not None}
        users = await self._directory.user_names(checkers) if checkers else {}
        return [
            HistoryView(
                record=r,
                student_name=students[r.student_id].name if r.student_id in students else "",
                checked_by_name=users.get(r.checked_by) if r.checked_by else None,
            )
            for r in records
        ]


def _label(correction: Correction) -> str:
    return request_label(correction.request)


def _snapshot(correction: Correction) -> dict[str, object]:
    request = correction.request
    return {
        "status": correction.status.value,
        "attend_date": correction.attend_date.isoformat(),
        "student_id": str(correction.student_id),
        "requested_code": request.code,
        "requested_entry_minute": request.entry_minute,
        "requested_exit_minute": request.exit_minute,
        "reason": request.reason,
        "memo": correction.memo,
        "history_ids": [str(i) for i in correction.history_ids],
    }
