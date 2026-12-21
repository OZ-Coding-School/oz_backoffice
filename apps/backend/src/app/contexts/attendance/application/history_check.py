"""출결 히스토리 조회·확인 (decisions T53·T54 ④·T56, 계획 AT-12a).

- 목록: 기간·수강생·유형·확인 상태로 거르고 일이 생긴 시각 최신순, 커서는 마지막 항목 id.
  확인 상태별 건수(확인 대기·확인 완료·참고)를 함께 준다.
- 처리: 조치 없음 · 휴식으로 처리(+ 경고 1회) · 경고 취소 + 사유(필수) (T70). 다시 고를 수 있고
  감사 로그를 남긴다(T60·T61). 처리 이력은 그 감사 로그다(T70 ⑥).
  이미 보낸 Slack 알림(순번이 바뀐 알림 포함)을 고치도록 예약하고 커밋 뒤 발송 작업을 깨운다.
  휴식에 넣으면 그날 하루 휴식 총량을 다시 보고 넘으면 '하루 휴식 초과'를 더한다.
- 수강생 DM을 켠 기수면 처리 결과 DM을 발송 큐에 넣는다(T63): ZEP 퇴실 구간 휴식 처리·휴식 +
  경고, 경고가 빠짐(경고 취소, '외출 예정'이 풀린 휴식 초과 건 안내), '예정' DM을 받은
  히스토리를 처음 조치 없음으로 처리. 다시 고를 때마다 넣는다.
"""

import dataclasses
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal, Protocol

from app.contexts.attendance.application.alert_sender import AlertKicker
from app.contexts.attendance.application.history import AuditReader
from app.contexts.attendance.application.roster import RosterStudent
from app.contexts.attendance.domain.enums import (
    CheckAction,
    CheckResult,
    CheckStatus,
    DmKind,
    HistoryType,
)
from app.contexts.attendance.domain.history_check import (
    EXIT_TYPES,
    CheckFilter,
    CheckPlan,
    HistoryQuery,
    HistoryRecord,
    check,
    daily_break_exceeded,
    renumber,
)
from app.contexts.attendance.domain.repositories import (
    AttendanceSettingsRepository,
    DayHistoryStore,
    DeliveryStore,
    HistoryStore,
)
from app.contexts.attendance.domain.schedule import DaySchedule
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.attendance.domain.state import HistoryDraft, IntervalRow
from app.contexts.attendance.domain.student_dm import (
    PREDICTED_KEY,
    RELEASED_KEY,
    DmTrigger,
    released_notice,
)
from app.contexts.audit.application.recorder import AuditRecorder
from app.core.clock import Clock
from app.core.uow import UnitOfWork
from app.shared.errors import NotFoundError

MAX_LIMIT = 100


class HistoryDirectory(Protocol):
    """`app.composition.attendance_cohorts`가 구현한다."""

    async def roster(self, cohort_id: uuid.UUID) -> list[RosterStudent]: ...

    async def user_names(self, user_ids: set[uuid.UUID]) -> dict[uuid.UUID, str]: ...


@dataclass(frozen=True, slots=True)
class HistoryView:
    record: HistoryRecord
    student_name: str
    checked_by_name: str | None


ProcessKind = Literal["CHECK", "CORRECTION_CREATE", "CORRECTION_UPDATE"]
PROCESS_ACTIONS: dict[str, ProcessKind] = {
    "attendance.history.check": "CHECK",
    "attendance.correction.create": "CORRECTION_CREATE",
    "attendance.correction.update": "CORRECTION_UPDATE",
}


@dataclass(frozen=True, slots=True)
class ProcessEntry:
    """처리 이력 한 줄 (감사 로그, T70 ⑥)."""

    kind: ProcessKind
    at: datetime
    actor_name: str | None
    result: CheckResult | None  # 히스토리 처리 결과 (정정은 None)
    warning: bool  # 휴식으로 처리 + 경고 1회
    memo: str | None  # 처리 사유 (정정은 사유)


@dataclass(frozen=True, slots=True)
class HistoryDetail:
    view: HistoryView
    process: list[ProcessEntry]  # 최신순


@dataclass(frozen=True, slots=True)
class HistoryPage:
    items: list[HistoryView]
    counts: dict[CheckFilter, int]
    next_cursor: uuid.UUID | None


def _not_found() -> NotFoundError:
    return NotFoundError("히스토리를 찾을 수 없습니다.", code="attendance_history_not_found")


class HistoryCheckService:
    def __init__(
        self,
        *,
        histories: HistoryStore,
        day_histories: DayHistoryStore,
        settings: AttendanceSettingsRepository,
        directory: HistoryDirectory,
        deliveries: DeliveryStore,
        alerts: AlertKicker,
        audit: AuditRecorder,
        audit_reader: AuditReader,
        clock: Clock,
        uow: UnitOfWork,
    ) -> None:
        self._audit_reader = audit_reader
        self._deliveries = deliveries
        self._alerts = alerts
        self._histories = histories
        self._day_histories = day_histories
        self._settings = settings
        self._directory = directory
        self._audit = audit
        self._clock = clock
        self._uow = uow

    async def page(self, cohort_id: uuid.UUID, query: HistoryQuery) -> HistoryPage:
        limit = max(1, min(query.limit, MAX_LIMIT))
        page = HistoryQuery(
            start=query.start,
            end=query.end,
            student_id=query.student_id,
            types=query.types,
            check=query.check,
            before=query.before,
            limit=limit + 1,
        )
        records = await self._histories.list_histories(cohort_id, page)
        counts = await self._histories.count_histories(cohort_id, query)
        more = len(records) > limit
        records = records[:limit]
        items = await self._views(cohort_id, records)
        return HistoryPage(items=items, counts=counts, next_cursor=records[-1].id if more else None)

    async def get(self, cohort_id: uuid.UUID, history_id: uuid.UUID) -> HistoryView:
        record = await self._histories.get_history(cohort_id, history_id)
        if record is None:
            raise _not_found()
        (view,) = await self._views(cohort_id, [record])
        return view

    async def detail(self, cohort_id: uuid.UUID, history_id: uuid.UUID) -> HistoryDetail:
        """단건과 처리 이력 (그 히스토리 처리 + 묶인 출결 정정 만들기·고치기)."""
        view = await self.get(cohort_id, history_id)
        targets = [("attendance_history", history_id)]
        if view.record.correction_id is not None:
            targets.append(("attendance_correction", view.record.correction_id))
        logs = await self._audit_reader.list_for_targets(
            targets, actions=frozenset(PROCESS_ACTIONS), limit=MAX_LIMIT
        )
        actors = {log.actor_user_id for log in logs if log.actor_user_id is not None}
        names = await self._directory.user_names(actors) if actors else {}
        entries = []
        for log in logs:
            after = log.after or {}
            kind = PROCESS_ACTIONS[log.action]
            result = after.get("check_result") if kind == "CHECK" else None
            entries.append(
                ProcessEntry(
                    kind=kind,
                    at=log.created_at,
                    actor_name=names.get(log.actor_user_id) if log.actor_user_id else None,
                    result=CheckResult(result) if isinstance(result, str) else None,
                    warning=bool(after.get("warning")),
                    memo=str(after.get("memo" if kind == "CHECK" else "reason") or "") or None,
                )
            )
        return HistoryDetail(view=view, process=entries)

    async def check(
        self,
        cohort_id: uuid.UUID,
        history_id: uuid.UUID,
        *,
        memo: str,
        action: CheckAction,
        warning: bool = False,
        actor_id: uuid.UUID,
    ) -> HistoryDetail:
        now = self._clock.now()
        async with self._uow:
            record = await self._histories.get_history(cohort_id, history_id, lock=True)
            if record is None:
                raise _not_found()
            plan = check(
                record,
                memo=memo,
                action=action,
                warning=warning,
                actor_id=actor_id,
                now=now,
            )
            updated = plan.record
            await self._histories.save_check(updated)
            interval = record.interval
            touched: list[uuid.UUID] = [record.id]
            added = False
            released: list[IntervalRow] = []
            if interval is not None:
                # 경고 취소 → 휴식 처리 바꾸기 → 경고 매기기 순서(ZEP 퇴실 구간은 휴식일 때만 순번)
                before: list[IntervalRow] = []
                if plan.warn is False:
                    before = await self._histories.month_warnings(
                        record.student_id, record.attend_date
                    )
                    await self._histories.set_warning(interval.id, False)
                if plan.counted_as_break is not None:
                    await self._histories.set_counted_as_break(interval.id, plan.counted_as_break)
                if plan.warn is True:
                    await self._histories.set_warning(interval.id, True)
                if plan.warn is not None:
                    touched += await self._renumber(record)
                if plan.warn is False:
                    released = await self._released(record, before)
                if plan.counted_as_break:
                    added = await self._recheck_daily_total(updated)
                if plan.warn is True and record.type in EXIT_TYPES:
                    touched += await self._exit_warning(updated, interval, actor_id, now)
                if plan.warn is False and record.type in EXIT_TYPES:
                    touched += await self._exit_unwarned(updated, interval, actor_id, now)
            await self._deliveries.request_updates(touched, now)
            await self._enqueue_dms(record, plan, released, now)
            self._uow.on_commit(self._alerts.kick)
            await self._audit.record(
                actor_user_id=actor_id,
                action="attendance.history.check",
                target_type="attendance_history",
                target_id=record.id,
                before=_snapshot(record),
                after={
                    **_snapshot(updated),
                    "action": action.value,
                    "warning": warning,
                    "daily_break_exceeded_added": added,
                },
            )
        return await self.detail(cohort_id, history_id)

    async def _enqueue_dms(
        self,
        record: HistoryRecord,
        plan: CheckPlan,
        released: list[IntervalRow],
        now: datetime,
    ) -> None:
        """처리 결과 수강생 DM (T63). DM을 끈 기수는 넣지 않는다."""
        settings = await self._cohort_settings(record.cohort_id)
        if not settings.student_dm_enabled:
            return
        triggers: list[DmTrigger] = []

        def add(kind: DmKind, **values: str) -> None:
            triggers.append(
                DmTrigger(kind, now, history_id=record.id, values=tuple(values.items()))
            )

        if plan.warn is False:
            add(DmKind.WARNING_CANCELED, **{RELEASED_KEY: released_notice(released)})
        elif plan.warn is True and record.type in EXIT_TYPES:
            add(DmKind.BREAK_WARNED)
        elif plan.counted_as_break is True:
            add(DmKind.BREAK_TREATED)
        if (
            plan.record.check_result is CheckResult.NO_CORRECTION
            and record.check_status is CheckStatus.PENDING
        ):
            predicted = await self._predicted(record)
            if predicted is not None:
                add(DmKind.NO_CORRECTION, **{PREDICTED_KEY: predicted})
        await self._deliveries.enqueue_dms(
            record.cohort_id,
            record.student_id,
            triggers,
            revision=settings.delivery_revision,
            now=now,
        )

    async def _related_ids(self, record: HistoryRecord) -> list[uuid.UUID]:
        """같은 구간의 '1회 휴식 초과'·'ZEP 퇴실 제한 초과' 히스토리 (휴식 + 경고 DM이 외출 예정을
        알렸으면 그 구간의 '1회 휴식 초과'도 예정 DM을 받은 것으로 본다)."""
        ids = [record.id]
        if record.interval is None:
            return ids
        for t in (HistoryType.BREAK_OVER_LIMIT, HistoryType.EXIT_OVER_LIMIT):
            if t is record.type:
                continue
            other = await self._histories.history_by_break(record.interval.id, t)
            if other is not None:
                ids.append(other.id)
        return ids

    async def _predicted(self, record: HistoryRecord) -> str | None:
        """그 히스토리(같은 구간 포함)로 보낸 수강생 DM이 알린 예정 출결."""
        found = await self._deliveries.predicted_dms(await self._related_ids(record))
        return found.get(record.id) or next(iter(found.values()), None)

    async def _released(
        self, record: HistoryRecord, before: list[IntervalRow]
    ) -> list[IntervalRow]:
        """경고 취소로 순번이 2 아래로 내려가 '외출 예정'이 풀린 휴식 초과 구간 (T63 ⑩).

        외출 예정을 알린 DM을 실제로 받았고 정정을 요청하지 않은 건만.
        """
        after = {
            r.id: r.over_limit_seq
            for r in await self._histories.month_warnings(record.student_id, record.attend_date)
        }
        found: list[IntervalRow] = []
        for row in before:
            if (row.over_limit_seq or 0) < 2 or (after.get(row.id) or 0) >= 2:
                continue
            over = await self._histories.history_by_break(row.id, HistoryType.BREAK_OVER_LIMIT)
            if over is None or over.check_result is CheckResult.CORRECTION_REQUESTED:
                continue
            if await self._predicted(over) is not None:
                found.append(row)
        return found

    async def _renumber(self, record: HistoryRecord) -> list[uuid.UUID]:
        """그달 경고 순번을 다시 매기고, 순번이 바뀐 '1회 휴식 초과' 히스토리 id (T61 ⑤)."""
        rows = await self._histories.month_warnings(record.student_id, record.attend_date)
        seqs = renumber(rows)
        changed = {r.id: seqs[r.id] for r in rows if r.over_limit_seq != seqs[r.id]}
        await self._histories.set_seqs(changed)
        return await self._histories.break_over_history_ids(list(changed))

    async def _exit_warning(
        self, record: HistoryRecord, interval: IntervalRow, actor_id: uuid.UUID, now: datetime
    ) -> list[uuid.UUID]:
        """ZEP 퇴실 구간에 경고를 붙이면 '1회 휴식 초과'를 만든다 (T61 ④).

        그달 첫 번째면 같은 사람·사유로 확인 완료, 두 번째부터 확인 대기(외출 정정 판단).
        이미 있으면(다시 고름) 그대로 둔다.
        """
        if await self._histories.history_by_break(interval.id, HistoryType.BREAK_OVER_LIMIT):
            return []
        schedule = DaySchedule.of(await self._cohort_settings(record.cohort_id), record.attend_date)
        ended = interval.ended_at or now
        at = schedule.reach(interval.started_at, timedelta(), schedule.break_limit)
        draft = HistoryDraft(
            HistoryType.BREAK_OVER_LIMIT,
            at if at is not None and at <= ended else ended,
            needs_check=True,
            break_id=interval.id,
        )
        await self._day_histories.add_histories(
            record.cohort_id, record.attend_date, {record.student_id: [draft]}
        )
        made = await self._histories.history_by_break(interval.id, HistoryType.BREAK_OVER_LIMIT)
        if made is None:
            return []
        seq = made.interval.over_limit_seq if made.interval else None
        if seq == 1:
            await self._histories.save_check(
                dataclasses.replace(
                    made,
                    check_status=CheckStatus.DONE,
                    check_result=CheckResult.NO_CORRECTION,
                    checked_by=actor_id,
                    checked_at=now,
                    memo=record.memo,
                )
            )
        return [made.id]

    async def _exit_unwarned(
        self, record: HistoryRecord, interval: IntervalRow, actor_id: uuid.UUID, now: datetime
    ) -> list[uuid.UUID]:
        """ZEP 퇴실 구간의 경고를 빼면 확인 대기인 '1회 휴식 초과'를 같은 사람·사유로 끝낸다."""
        made = await self._histories.history_by_break(interval.id, HistoryType.BREAK_OVER_LIMIT)
        if made is None or made.check_status is not CheckStatus.PENDING:
            return []
        await self._histories.save_check(
            dataclasses.replace(
                made,
                check_status=CheckStatus.DONE,
                check_result=CheckResult.WARNING_CANCELED,
                checked_by=actor_id,
                checked_at=now,
                memo=record.memo,
            )
        )
        return [made.id]

    async def _recheck_daily_total(self, record: HistoryRecord) -> bool:
        """휴식 처리를 켠 뒤 하루 총량을 다시 본다. '하루 휴식 초과'를 새로 만들었으면 True."""
        day, student_id = record.attend_date, record.student_id
        recorded = await self._day_histories.history_types(record.cohort_id, day)
        if HistoryType.DAILY_BREAK_EXCEEDED in recorded.get(student_id, set()):
            return False
        schedule = DaySchedule.of(await self._cohort_settings(record.cohort_id), day)
        draft = daily_break_exceeded(
            await self._histories.day_intervals(student_id, day),
            await self._histories.ready_at(student_id, day),
            schedule,
        )
        if draft is None:
            return False
        added = await self._day_histories.add_histories(
            record.cohort_id, day, {student_id: [draft]}
        )
        return added > 0

    async def _cohort_settings(self, cohort_id: uuid.UUID) -> AttendanceSettings:
        return await self._settings.get_by_cohort(cohort_id) or AttendanceSettings(
            cohort_id=cohort_id
        )

    async def _views(self, cohort_id: uuid.UUID, records: list[HistoryRecord]) -> list[HistoryView]:
        if not records:
            return []
        names = {s.student_id: s.name for s in await self._directory.roster(cohort_id)}
        checkers = {r.checked_by for r in records if r.checked_by is not None}
        users = await self._directory.user_names(checkers) if checkers else {}
        return [
            HistoryView(
                record=r,
                student_name=names.get(r.student_id, ""),
                checked_by_name=users.get(r.checked_by) if r.checked_by else None,
            )
            for r in records
        ]


def _snapshot(record: HistoryRecord) -> dict[str, object]:
    return {
        "check_status": record.check_status.value if record.check_status else None,
        "check_result": record.check_result.value if record.check_result else None,
        "memo": record.memo,
        "counted_as_break": record.interval.counted_as_break if record.interval else None,
        "warning_canceled": record.interval.warning_canceled if record.interval else None,
    }
