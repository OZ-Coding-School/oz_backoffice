"""attendance 리포지토리 구현 (Tortoise)."""

import uuid
from collections.abc import Mapping, Sequence
from datetime import date, datetime
from typing import Any

from tortoise import connections
from tortoise.exceptions import IntegrityError
from tortoise.expressions import Q
from tortoise.functions import Count

from app.contexts.attendance.domain.correction import (
    Correction,
    CorrectionQuery,
    CorrectionRequest,
    CorrectionStatus,
    RequestedCode,
)
from app.contexts.attendance.domain.enums import (
    ONCE_PER_DAY,
    BreakKind,
    CheckResult,
    CheckStatus,
    HistoryType,
)
from app.contexts.attendance.domain.history_check import CheckFilter, HistoryQuery, HistoryRecord
from app.contexts.attendance.domain.hrd_sync import HrdDayValues
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.attendance.domain.state import (
    DayRecord,
    HistoryDraft,
    IntervalRow,
    Presence,
    SlackRef,
)
from app.contexts.attendance.infrastructure.models import (
    AttendanceBreakModel,
    AttendanceCorrectionHistoryModel,
    AttendanceCorrectionModel,
    AttendanceDayModel,
    AttendanceHistoryModel,
    AttendancePresenceModel,
    AttendanceSettingsModel,
)
from app.core.persistence import TortoiseRepository
from app.shared.errors import ConflictError
from app.shared.ids import new_id


class TortoiseAttendanceSettingsRepository(
    TortoiseRepository[AttendanceSettings, AttendanceSettingsModel]
):
    model = AttendanceSettingsModel
    entity = AttendanceSettings
    fields = (
        "cohort_id",
        "slack_alerts_enabled",
        "student_dm_enabled",
        "zep_log_channel_id",
        "class_days",
        "entry_minute",
        "exit_minute",
        "late_grace_minutes",
        "checkout_deadline_minutes",
        "lunch_start_minute",
        "lunch_end_minute",
        "closed_days",
        "break_limit_minutes",
        "revision",
        "delivery_revision",
    )

    def to_entity(self, row: AttendanceSettingsModel) -> AttendanceSettings:
        entity = super().to_entity(row)
        entity.created_at = row.created_at
        entity.updated_at = row.updated_at
        return entity

    def to_values(self, entity: AttendanceSettings) -> dict[str, Any]:
        values = super().to_values(entity)
        values["class_days"] = list(entity.class_days)
        values["closed_days"] = list(entity.closed_days)
        return values

    async def get_by_cohort(self, cohort_id: uuid.UUID) -> AttendanceSettings | None:
        row = await AttendanceSettingsModel.get_or_none(cohort_id=cohort_id)
        return self.to_entity(row) if row else None

    async def lock_by_cohort(self, cohort_id: uuid.UUID) -> AttendanceSettings | None:
        row = await AttendanceSettingsModel.select_for_update().get_or_none(cohort_id=cohort_id)
        return self.to_entity(row) if row else None

    async def list_by_channel(self, channel_id: str) -> list[AttendanceSettings]:
        """이 채널을 ZEP 로그 채널로 쓰는 기수 설정 (진행 중·감시일은 ZEP 수신이 본다, T53)."""
        rows = await AttendanceSettingsModel.filter(zep_log_channel_id=channel_id)
        return [self.to_entity(row) for row in rows]

    async def add(self, settings: AttendanceSettings) -> None:
        try:
            await super().add(settings)
        except IntegrityError as exc:  # 같은 기수의 첫 저장이 동시에 들어옴
            raise ConflictError(
                "다른 사람이 먼저 설정을 바꿨습니다. 새로 불러온 뒤 다시 저장하세요.",
                code="attendance_settings_conflict",
            ) from exc
        row = await AttendanceSettingsModel.get(id=settings.id)
        settings.created_at, settings.updated_at = row.created_at, row.updated_at


def _hrd_columns(values: HrdDayValues) -> dict[str, Any]:
    return {
        "hrd_entry_minute": values.entry_minute,
        "hrd_exit_minute": values.exit_minute,
        "hrd_status_code": values.status_code,
        "hrd_status_name": values.status_name,
    }


class TortoiseAttendanceRecordStore:
    async def hrd_values(self, cohort_id: uuid.UUID, day: date) -> dict[uuid.UUID, HrdDayValues]:
        rows = await AttendanceDayModel.filter(cohort_id=cohort_id, attend_date=day).values(
            "student_id",
            "hrd_entry_minute",
            "hrd_exit_minute",
            "hrd_status_code",
            "hrd_status_name",
        )
        return {
            row["student_id"]: HrdDayValues(
                entry_minute=row["hrd_entry_minute"],
                exit_minute=row["hrd_exit_minute"],
                status_code=row["hrd_status_code"],
                status_name=row["hrd_status_name"],
            )
            for row in rows
        }

    async def save_hrd(
        self,
        cohort_id: uuid.UUID,
        day: date,
        *,
        created: dict[uuid.UUID, HrdDayValues],
        changed: dict[uuid.UUID, HrdDayValues],
        seen: list[uuid.UUID],
        now: datetime,
        recheck: bool,
    ) -> None:
        stamps: dict[str, Any] = {"hrd_fetched_at": now}
        if recheck:
            stamps["hrd_rechecked_at"] = now
        if created:
            # 동시에 만든 행이 있으면 건너뛰고 다음 조회에서 맞춘다
            await AttendanceDayModel.bulk_create(
                [
                    AttendanceDayModel(
                        cohort_id=cohort_id,
                        student_id=student_id,
                        attend_date=day,
                        hrd_first_fetched_at=now,
                        **_hrd_columns(values),
                        **stamps,
                    )
                    for student_id, values in created.items()
                ],
                ignore_conflicts=True,
            )
        for student_id, values in changed.items():
            await AttendanceDayModel.filter(student_id=student_id, attend_date=day).update(
                **_hrd_columns(values)
            )
        if seen:
            rows = AttendanceDayModel.filter(
                cohort_id=cohort_id, attend_date=day, student_id__in=seen
            )
            await rows.filter(hrd_first_fetched_at__isnull=True).update(
                hrd_first_fetched_at=now, **stamps
            )
            await rows.update(**stamps)


WARNING_SEQ_PLACEHOLDER = 32767  # 다시 매기기 전 새 경고의 순번 (smallint 최대)


def _next_month(first: date) -> date:
    return date(first.year + first.month // 12, first.month % 12 + 1, 1)


def _db() -> Any:
    """현재 트랜잭션(UoW) 안이면 그 연결."""
    return connections.get("default")


def _ref(ts: str | None, text: str | None) -> SlackRef | None:
    return SlackRef(ts=ts, text=text or "") if ts is not None else None


def _interval(row: AttendanceBreakModel) -> IntervalRow:
    return IntervalRow(
        id=row.id,
        kind=BreakKind(row.kind),
        started_at=row.started_at,
        start=_ref(row.start_message_ts, row.start_message_text),
        ended_at=row.ended_at,
        end=_ref(row.end_message_ts, row.end_message_text),
        minutes=row.minutes,
        over_limit_seq=row.over_limit_seq,
        counted_as_break=row.counted_as_break,
        warning_canceled=row.warning_canceled,
    )


def interval_of(row: AttendanceBreakModel) -> IntervalRow:
    return _interval(row)


def presence_of(row: AttendancePresenceModel) -> Presence:
    return Presence(
        online=row.online,
        online_at=row.online_changed_at,
        online_message=_ref(row.online_message_ts, row.online_message_text),
        camera_on=row.camera_on,
        camera_at=row.camera_changed_at,
        camera_message=_ref(row.camera_message_ts, row.camera_message_text),
        ready_at=row.ready_at,
        last_event_at=row.last_event_at,
        away_since=row.away_since,
        away_message=_ref(row.away_message_ts, row.away_message_text),
    )


_UPSERT_PRESENCE = """
INSERT INTO "attendance_presences" (
    "id", "cohort_id", "student_id", "online", "online_changed_at", "online_message_ts",
    "online_message_text", "camera_on", "camera_changed_at", "camera_message_ts",
    "camera_message_text", "ready_at", "last_event_at", "away_since", "away_message_ts",
    "away_message_text", "created_at", "updated_at")
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15, $16, now(), now())
ON CONFLICT ("student_id") DO UPDATE SET
    "cohort_id" = EXCLUDED."cohort_id",
    "online" = EXCLUDED."online",
    "online_changed_at" = EXCLUDED."online_changed_at",
    "online_message_ts" = EXCLUDED."online_message_ts",
    "online_message_text" = EXCLUDED."online_message_text",
    "camera_on" = EXCLUDED."camera_on",
    "camera_changed_at" = EXCLUDED."camera_changed_at",
    "camera_message_ts" = EXCLUDED."camera_message_ts",
    "camera_message_text" = EXCLUDED."camera_message_text",
    "ready_at" = EXCLUDED."ready_at",
    "last_event_at" = EXCLUDED."last_event_at",
    "away_since" = EXCLUDED."away_since",
    "away_message_ts" = EXCLUDED."away_message_ts",
    "away_message_text" = EXCLUDED."away_message_text",
    "updated_at" = now()
"""

_UPSERT_BREAK = """
INSERT INTO "attendance_breaks" (
    "id", "cohort_id", "student_id", "attend_date", "kind", "started_at", "ended_at", "minutes",
    "start_message_ts", "start_message_text", "end_message_ts", "end_message_text",
    "over_limit_seq", "counted_as_break", "created_at", "updated_at")
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, now(), now())
ON CONFLICT ("id") DO UPDATE SET
    "ended_at" = EXCLUDED."ended_at",
    "minutes" = EXCLUDED."minutes",
    "end_message_ts" = EXCLUDED."end_message_ts",
    "end_message_text" = EXCLUDED."end_message_text",
    -- 한 번 매긴 경고 순번은 운영진만 바꾼다(취소·다시 매기기, T61 ⑤)
    "over_limit_seq" = CASE WHEN "attendance_breaks"."warning_canceled" THEN NULL
        ELSE COALESCE("attendance_breaks"."over_limit_seq", EXCLUDED."over_limit_seq") END,
    "counted_as_break" = "attendance_breaks"."counted_as_break" OR EXCLUDED."counted_as_break",
    "updated_at" = now()
"""

# 조기 퇴실로 이어진 ZEP 퇴실 구간의 '제한 초과'(확인 대기)를 자동 확인하고 알림 고치기 예약 (T61 ⑥)
_FOLLOW_EARLY_EXIT = """
WITH done AS (
    UPDATE "attendance_histories" SET
        "check_status" = 'DONE',
        "check_result" = 'EARLY_EXIT_FOLLOWED',
        "checked_by_id" = NULL,
        "checked_at" = $2,
        "updated_at" = now()
    WHERE "attendance_break_id" = $1 AND "type" = 'EXIT_OVER_LIMIT' AND "check_status" = 'PENDING'
    RETURNING "id"
)
UPDATE "attendance_deliveries" SET
    "update_due_at" = $2, "update_attempts" = 0, "update_error" = NULL
WHERE "kind" = 'HISTORY_ALERT' AND "history_id" IN (SELECT "id" FROM done)
"""

_INSERT_HISTORY = """
INSERT INTO "attendance_histories" (
    "id", "cohort_id", "student_id", "attend_date", "type", "occurred_at",
    "attendance_break_id", "message_ts", "message_text", "needs_check", "check_status",
    "created_at", "updated_at")
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, now(), now())
ON CONFLICT DO NOTHING
RETURNING "id"
"""


async def _insert_history(
    db: Any,
    cohort_id: uuid.UUID,
    student_id: uuid.UUID,
    day: date,
    h: HistoryDraft,
    *,
    history_id: uuid.UUID | None = None,
) -> int:
    # execute_query는 INSERT 결과 'INSERT 0 n'의 0(oid)을 건수로 읽어 RETURNING 행으로 센다
    rows = await db.execute_query_dict(
        _INSERT_HISTORY,
        [
            history_id or h.id,
            cohort_id,
            student_id,
            day,
            h.type.value,
            h.at,
            h.break_id,
            h.message.ts if h.message else None,
            h.message.text if h.message else None,
            h.needs_check,
            CheckStatus.PENDING.value if h.needs_check else None,
        ],
    )
    return len(rows)


class TortoiseDayHistoryStore:
    async def history_types(
        self, cohort_id: uuid.UUID, day: date
    ) -> dict[uuid.UUID, set[HistoryType]]:
        rows = await AttendanceHistoryModel.filter(cohort_id=cohort_id, attend_date=day).values(
            "student_id", "type"
        )
        found: dict[uuid.UUID, set[HistoryType]] = {}
        for row in rows:
            found.setdefault(row["student_id"], set()).add(HistoryType(row["type"]))
        return found

    async def add_histories(
        self, cohort_id: uuid.UUID, day: date, histories: Mapping[uuid.UUID, Sequence[HistoryDraft]]
    ) -> int:
        db = _db()
        added = 0
        for student_id, drafts in histories.items():
            for h in drafts:
                # 하루 마감 초안은 수강생마다 같은 객체를 쓸 수 있어 id를 새로 만든다
                added += await _insert_history(
                    db, cohort_id, student_id, day, h, history_id=new_id()
                )
        return added


class TortoiseZepRecordStore:
    async def presence(self, student_id: uuid.UUID) -> Presence | None:
        row = await AttendancePresenceModel.get_or_none(student_id=student_id)
        return None if row is None else presence_of(row)

    async def presence_owners(self) -> list[tuple[uuid.UUID, uuid.UUID]]:
        rows = await AttendancePresenceModel.all().values_list("cohort_id", "student_id")
        return [(c, s) for c, s in rows]

    async def day_record(
        self,
        student_id: uuid.UUID,
        day: date,
        *,
        break_since: datetime | None,
        exit_since: datetime | None,
    ) -> DayRecord:
        rows = await AttendanceBreakModel.filter(student_id=student_id, attend_date=day)
        closed = sum(
            r.minutes
            for r in rows
            if r.ended_at is not None and (r.kind == BreakKind.CAMERA_OFF or r.counted_as_break)
        )
        absent = sum(r.minutes for r in rows if r.ended_at is not None)

        def current(kind: BreakKind, since: datetime | None) -> IntervalRow | None:
            if since is None:
                return None
            found = next((r for r in rows if r.kind == kind and r.started_at == since), None)
            return _interval(found) if found is not None else None

        month_over = await AttendanceBreakModel.filter(
            student_id=student_id,
            attend_date__gte=day.replace(day=1),
            attend_date__lte=day,
            over_limit_seq__isnull=False,
        ).count()
        found = await AttendanceHistoryModel.filter(
            student_id=student_id,
            attend_date=day,
            type__in=[*ONCE_PER_DAY, HistoryType.EXIT_OVER_LIMIT],
        ).values_list("type", "attendance_break_id")
        types = {str(t) for t, _ in found}
        flagged = frozenset(
            b for t, b in found if t == HistoryType.EXIT_OVER_LIMIT and b is not None
        )
        return DayRecord(
            break_row=current(BreakKind.CAMERA_OFF, break_since),
            exit_row=current(BreakKind.ZEP_EXIT, exit_since),
            closed_break_minutes=closed,
            closed_absent_minutes=absent,
            month_over_count=month_over,
            recorded=frozenset(t for t in ONCE_PER_DAY if t.value in types),
            flagged_exits=flagged,
        )

    async def save_zep(
        self,
        cohort_id: uuid.UUID,
        student_id: uuid.UUID,
        day: date,
        *,
        presence: Presence | None,
        breaks: Sequence[IntervalRow],
        histories: Sequence[HistoryDraft],
        followed_exit: tuple[uuid.UUID, datetime] | None = None,
    ) -> set[uuid.UUID]:
        db = _db()
        if presence is None:
            await AttendancePresenceModel.filter(student_id=student_id).delete()
        else:
            await self._upsert_presence(db, cohort_id, student_id, presence)
        for b in breaks:
            await db.execute_query(
                _UPSERT_BREAK,
                [
                    b.id,
                    cohort_id,
                    student_id,
                    day,
                    b.kind.value,
                    b.started_at,
                    b.ended_at,
                    b.minutes,
                    b.start.ts if b.start else None,
                    b.start.text if b.start else None,
                    b.end.ts if b.end else None,
                    b.end.text if b.end else None,
                    b.over_limit_seq,
                    b.counted_as_break,
                ],
            )
        inserted: set[uuid.UUID] = set()
        for h in histories:
            if await _insert_history(db, cohort_id, student_id, day, h):
                inserted.add(h.id)
        if followed_exit is not None:
            await db.execute_query(_FOLLOW_EARLY_EXIT, [*followed_exit])
        return inserted

    @staticmethod
    async def _upsert_presence(
        db: Any, cohort_id: uuid.UUID, student_id: uuid.UUID, p: Presence
    ) -> None:
        await db.execute_query(
            _UPSERT_PRESENCE,
            [
                new_id(),
                cohort_id,
                student_id,
                p.online,
                p.online_at,
                p.online_message.ts if p.online_message else None,
                p.online_message.text if p.online_message else None,
                p.camera_on,
                p.camera_at,
                p.camera_message.ts if p.camera_message else None,
                p.camera_message.text if p.camera_message else None,
                p.ready_at,
                p.last_event_at,
                p.away_since,
                p.away_message.ts if p.away_message else None,
                p.away_message.text if p.away_message else None,
            ],
        )


def _history(
    row: AttendanceHistoryModel,
    interval: IntervalRow | None,
    correction_id: uuid.UUID | None = None,
) -> HistoryRecord:
    return HistoryRecord(
        id=row.id,
        cohort_id=row.cohort_id,  # type: ignore[attr-defined]  # FK의 _id 칸
        student_id=row.student_id,  # type: ignore[attr-defined]
        attend_date=row.attend_date,
        type=HistoryType(row.type),
        occurred_at=row.occurred_at,
        message=_ref(row.message_ts, row.message_text),
        interval=interval,
        needs_check=row.needs_check,
        check_status=CheckStatus(row.check_status) if row.check_status else None,
        check_result=CheckResult(row.check_result) if row.check_result else None,
        checked_by=row.checked_by_id,  # type: ignore[attr-defined]
        checked_at=row.checked_at,
        memo=row.memo,
        correction_id=correction_id,
    )


async def _history_records(rows: Sequence[AttendanceHistoryModel]) -> list[HistoryRecord]:
    """근거 구간과 묶인 정정(취소 제외)을 IN 쿼리로 붙인다."""
    ids = {r.attendance_break_id for r in rows if r.attendance_break_id}  # type: ignore[attr-defined]
    breaks = {b.id: _interval(b) for b in await AttendanceBreakModel.filter(id__in=ids)}
    links = await AttendanceCorrectionHistoryModel.filter(
        history_id__in=[r.id for r in rows],
        correction__status__not=CorrectionStatus.CANCELED,
    ).values_list("history_id", "correction_id")
    corrections: dict[uuid.UUID, uuid.UUID] = {h: c for h, c in links}
    return [
        _history(
            r,
            breaks.get(r.attendance_break_id),  # type: ignore[attr-defined]
            corrections.get(r.id),
        )
        for r in rows
    ]


def _check_filter(check: CheckFilter) -> Q:
    if check == "pending":
        return Q(check_status=CheckStatus.PENDING)
    if check == "done":
        return Q(check_status=CheckStatus.DONE)
    return Q(needs_check=False)


class TortoiseHistoryStore:
    def _base(self, cohort_id: uuid.UUID, query: HistoryQuery) -> Any:
        rows = AttendanceHistoryModel.filter(cohort_id=cohort_id)
        if query.start is not None:
            rows = rows.filter(attend_date__gte=query.start)
        if query.end is not None:
            rows = rows.filter(attend_date__lte=query.end)
        if query.student_id is not None:
            rows = rows.filter(student_id=query.student_id)
        if query.types:
            rows = rows.filter(type__in=[t.value for t in query.types])
        return rows

    async def list_histories(
        self, cohort_id: uuid.UUID, query: HistoryQuery
    ) -> list[HistoryRecord]:
        rows = self._base(cohort_id, query)
        if query.check is not None:
            rows = rows.filter(_check_filter(query.check))
        if query.before is not None:
            cursor = await AttendanceHistoryModel.get_or_none(id=query.before, cohort_id=cohort_id)
            if cursor is not None:
                rows = rows.filter(
                    Q(occurred_at__lt=cursor.occurred_at)
                    | Q(occurred_at=cursor.occurred_at, id__lt=cursor.id)
                )
        found = await rows.order_by("-occurred_at", "-id").limit(query.limit)
        return await _history_records(list(found))

    async def count_histories(
        self, cohort_id: uuid.UUID, query: HistoryQuery
    ) -> dict[CheckFilter, int]:
        base = self._base(cohort_id, query)
        checks: tuple[CheckFilter, ...] = ("pending", "done", "reference")
        return {c: await base.filter(_check_filter(c)).count() for c in checks}

    async def get_history(
        self, cohort_id: uuid.UUID, history_id: uuid.UUID, *, lock: bool = False
    ) -> HistoryRecord | None:
        rows = AttendanceHistoryModel.filter(id=history_id, cohort_id=cohort_id)
        if lock:
            rows = rows.select_for_update()
        row = await rows.first()
        if row is None:
            return None
        (record,) = await _history_records([row])
        return record

    async def save_check(self, record: HistoryRecord) -> None:
        await AttendanceHistoryModel.filter(id=record.id).update(
            check_status=record.check_status,
            check_result=record.check_result,
            checked_by_id=record.checked_by,
            checked_at=record.checked_at,
            memo=record.memo,
        )

    async def set_counted_as_break(self, break_id: uuid.UUID, value: bool) -> None:
        await AttendanceBreakModel.filter(id=break_id).update(counted_as_break=value)

    async def set_warning(self, break_id: uuid.UUID, warned: bool) -> None:
        rows = AttendanceBreakModel.filter(id=break_id)
        if warned:
            # 순번은 곧바로 `set_seqs`가 다시 매긴다. 그 전까지 맨 뒤로 둔다
            await rows.filter(over_limit_seq__isnull=True).update(
                warning_canceled=False, over_limit_seq=WARNING_SEQ_PLACEHOLDER
            )
        else:
            await rows.update(warning_canceled=True, over_limit_seq=None)

    async def month_warnings(self, student_id: uuid.UUID, day: date) -> list[IntervalRow]:
        first = day.replace(day=1)
        rows = await AttendanceBreakModel.filter(
            student_id=student_id,
            attend_date__gte=first,
            attend_date__lt=_next_month(first),
            over_limit_seq__isnull=False,
        )
        return [_interval(r) for r in rows]

    async def set_seqs(self, seqs: Mapping[uuid.UUID, int]) -> None:
        for break_id, seq in seqs.items():
            await AttendanceBreakModel.filter(id=break_id).update(over_limit_seq=seq)

    async def history_by_break(
        self, break_id: uuid.UUID, type: HistoryType
    ) -> HistoryRecord | None:
        row = await AttendanceHistoryModel.get_or_none(attendance_break_id=break_id, type=type)
        if row is None:
            return None
        (record,) = await _history_records([row])
        return record

    async def break_over_history_ids(self, break_ids: Sequence[uuid.UUID]) -> list[uuid.UUID]:
        if not break_ids:
            return []
        rows = await AttendanceHistoryModel.filter(
            attendance_break_id__in=list(break_ids), type=HistoryType.BREAK_OVER_LIMIT
        ).values_list("id", flat=True)
        return [uuid.UUID(str(r)) for r in rows]

    async def day_intervals(self, student_id: uuid.UUID, day: date) -> list[IntervalRow]:
        rows = await AttendanceBreakModel.filter(student_id=student_id, attend_date=day)
        return [_interval(r) for r in rows]

    async def ready_at(self, student_id: uuid.UUID, day: date) -> datetime | None:
        row = await AttendanceHistoryModel.get_or_none(
            student_id=student_id, attend_date=day, type=HistoryType.READY
        )
        return row.occurred_at if row is not None else None


def _correction(row: AttendanceCorrectionModel, history_ids: Sequence[uuid.UUID]) -> Correction:
    reflected = None
    if row.reflected_at is not None:
        reflected = HrdDayValues(
            entry_minute=row.reflected_hrd_entry_minute,
            exit_minute=row.reflected_hrd_exit_minute,
            status_code=row.reflected_hrd_status_code,
            status_name=None,
        )
    code: RequestedCode = row.requested_code  # type: ignore[assignment]  # DB CHECK가 막는다
    return Correction(
        id=row.id,
        cohort_id=row.cohort_id,  # type: ignore[attr-defined]  # FK의 _id 칸
        student_id=row.student_id,  # type: ignore[attr-defined]
        attend_date=row.attend_date,
        request=CorrectionRequest(
            code=code,
            entry_minute=row.requested_entry_minute,
            exit_minute=row.requested_exit_minute,
            reason=row.reason,
        ),
        memo=row.memo,
        status=CorrectionStatus(row.status),
        requested_by=row.requested_by_id,  # type: ignore[attr-defined]
        requested_at=row.requested_at,
        history_ids=tuple(sorted(history_ids)),
        reflected_at=row.reflected_at,
        reflected_hrd=reflected,
        closed_at=row.closed_at,
        canceled_by=row.canceled_by_id,  # type: ignore[attr-defined]
    )


def _correction_columns(c: Correction) -> dict[str, Any]:
    hrd = c.reflected_hrd
    return {
        "status": c.status,
        "requested_code": c.request.code,
        "requested_entry_minute": c.request.entry_minute,
        "requested_exit_minute": c.request.exit_minute,
        "reason": c.request.reason,
        "memo": c.memo,
        "reflected_at": c.reflected_at,
        "reflected_hrd_status_code": hrd.status_code if hrd else None,
        "reflected_hrd_entry_minute": hrd.entry_minute if hrd else None,
        "reflected_hrd_exit_minute": hrd.exit_minute if hrd else None,
        "closed_at": c.closed_at,
        "canceled_by_id": c.canceled_by,
    }


def _pending_exists() -> ConflictError:
    return ConflictError(
        "이 수강생·날짜에 반영 대기 중인 출결 정정이 이미 있습니다.",
        code="attendance_correction_pending_exists",
    )


async def _corrections(rows: Sequence[AttendanceCorrectionModel]) -> list[Correction]:
    links = await AttendanceCorrectionHistoryModel.filter(
        correction_id__in=[r.id for r in rows]
    ).values_list("correction_id", "history_id")
    by_correction: dict[uuid.UUID, list[uuid.UUID]] = {}
    for correction_id, history_id in links:
        by_correction.setdefault(correction_id, []).append(history_id)
    return [_correction(r, by_correction.get(r.id, [])) for r in rows]


class TortoiseCorrectionStore:
    def _base(self, cohort_id: uuid.UUID, query: CorrectionQuery) -> Any:
        rows = AttendanceCorrectionModel.filter(cohort_id=cohort_id)
        if query.start is not None:
            rows = rows.filter(attend_date__gte=query.start)
        if query.end is not None:
            rows = rows.filter(attend_date__lte=query.end)
        if query.student_id is not None:
            rows = rows.filter(student_id=query.student_id)
        return rows

    async def list_corrections(
        self, cohort_id: uuid.UUID, query: CorrectionQuery
    ) -> list[Correction]:
        rows = self._base(cohort_id, query)
        if query.statuses:
            rows = rows.filter(status__in=[s.value for s in query.statuses])
        if query.before is not None:
            rows = rows.filter(id__lt=query.before)  # uuid7: 만든 순서
        found = await rows.order_by("-id").limit(query.limit)
        return await _corrections(list(found))

    async def count_corrections(
        self, cohort_id: uuid.UUID, query: CorrectionQuery
    ) -> dict[CorrectionStatus, int]:
        counts = {s: 0 for s in CorrectionStatus}
        rows = (
            await self._base(cohort_id, query)
            .group_by("status")
            .annotate(n=Count("id"))
            .values_list("status", "n")
        )
        for status, n in rows:
            counts[CorrectionStatus(status)] = n
        return counts

    async def get_correction(
        self, cohort_id: uuid.UUID, correction_id: uuid.UUID, *, lock: bool = False
    ) -> Correction | None:
        rows = AttendanceCorrectionModel.filter(id=correction_id, cohort_id=cohort_id)
        if lock:
            rows = rows.select_for_update()
        row = await rows.first()
        if row is None:
            return None
        (correction,) = await _corrections([row])
        return correction

    async def add_correction(self, correction: Correction) -> None:
        if await AttendanceCorrectionModel.exists(
            student_id=correction.student_id,
            attend_date=correction.attend_date,
            status=CorrectionStatus.PENDING,
        ):
            raise _pending_exists()
        try:
            await AttendanceCorrectionModel.create(
                id=correction.id,
                cohort_id=correction.cohort_id,
                student_id=correction.student_id,
                attend_date=correction.attend_date,
                requested_by_id=correction.requested_by,
                requested_at=correction.requested_at,
                **_correction_columns(correction),
            )
        except IntegrityError as e:  # 동시에 만든 반영 대기 (부분 유일 인덱스)
            raise _pending_exists() from e
        await AttendanceCorrectionHistoryModel.bulk_create(
            [
                AttendanceCorrectionHistoryModel(
                    id=new_id(), correction_id=correction.id, history_id=history_id
                )
                for history_id in correction.history_ids
            ]
        )

    async def save_correction(self, correction: Correction) -> None:
        await AttendanceCorrectionModel.filter(id=correction.id).update(
            **_correction_columns(correction)
        )
        linked = set(
            await AttendanceCorrectionHistoryModel.filter(correction_id=correction.id).values_list(
                "history_id", flat=True
            )
        )
        wanted = set(correction.history_ids)
        if linked - wanted:
            await AttendanceCorrectionHistoryModel.filter(
                correction_id=correction.id, history_id__in=list(linked - wanted)
            ).delete()
        if wanted - linked:
            await AttendanceCorrectionHistoryModel.bulk_create(
                [
                    AttendanceCorrectionHistoryModel(
                        id=new_id(), correction_id=correction.id, history_id=history_id
                    )
                    for history_id in sorted(wanted - linked)
                ]
            )

    async def pending_on(self, cohort_id: uuid.UUID, day: date) -> list[Correction]:
        rows = (
            await AttendanceCorrectionModel.filter(
                cohort_id=cohort_id, attend_date=day, status=CorrectionStatus.PENDING
            )
            .order_by("id")
            .select_for_update()
        )
        return await _corrections(list(rows))

    async def pending_dates(self, before: date) -> dict[uuid.UUID, set[date]]:
        rows = (
            await AttendanceCorrectionModel.filter(
                status=CorrectionStatus.PENDING, attend_date__lt=before
            )
            .distinct()
            .values_list("cohort_id", "attend_date")
        )
        found: dict[uuid.UUID, set[date]] = {}
        for cohort_id, day in rows:
            found.setdefault(cohort_id, set()).add(day)
        return found

    async def expire(self, requested_before: datetime, now: datetime) -> int:
        return int(
            await AttendanceCorrectionModel.filter(
                status=CorrectionStatus.PENDING, requested_at__lt=requested_before
            ).update(status=CorrectionStatus.NOT_REFLECTED, closed_at=now)
        )
