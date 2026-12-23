"""attendance 리포지토리 구현 (Tortoise)."""

import uuid
from collections.abc import Collection, Mapping, Sequence
from datetime import date, datetime, timedelta
from typing import Any, cast

from tortoise import connections
from tortoise.exceptions import IntegrityError
from tortoise.expressions import Q

from app.contexts.attendance.domain.enums import (
    HISTORY_GROUPS,
    ONCE_PER_DAY,
    BreakEndReason,
    BreakKind,
    HistoryGroup,
    HistoryType,
    WarningDecision,
)
from app.contexts.attendance.domain.history_record import HistoryQuery, HistoryRecord
from app.contexts.attendance.domain.hrd_sync import HrdDayValues
from app.contexts.attendance.domain.schedule import DaySchedule, at_minute
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.attendance.domain.state import (
    DayRecord,
    DayTotals,
    HistoryDraft,
    IntervalRow,
    Presence,
    SlackRef,
    break_calc,
)
from app.contexts.attendance.domain.summaries import (
    AbsenceRow,
    EndSummaryData,
    OutingRow,
    PendingRow,
)
from app.contexts.attendance.domain.warning import WarningTarget
from app.contexts.attendance.infrastructure.models import (
    AttendanceBreakModel,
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
        "slack_alert_kinds_off",
        "dm_kinds_off",
        "zep_log_channel_id",
        "class_days",
        "entry_minute",
        "exit_minute",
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
        values["slack_alert_kinds_off"] = [k.value for k in entity.slack_alert_kinds_off]
        values["dm_kinds_off"] = [k.value for k in entity.dm_kinds_off]
        return values

    async def get_by_cohort(self, cohort_id: uuid.UUID) -> AttendanceSettings | None:
        row = await AttendanceSettingsModel.get_or_none(cohort_id=cohort_id)
        return self.to_entity(row) if row else None

    async def lock_by_cohort(self, cohort_id: uuid.UUID) -> AttendanceSettings | None:
        row = await AttendanceSettingsModel.select_for_update().get_or_none(cohort_id=cohort_id)
        return self.to_entity(row) if row else None

    async def list_by_cohorts(self, cohort_ids: Collection[uuid.UUID]) -> list[AttendanceSettings]:
        if not cohort_ids:
            return []
        rows = await AttendanceSettingsModel.filter(cohort_id__in=list(cohort_ids))
        return [self.to_entity(r) for r in rows]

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
        end_reason=BreakEndReason(row.end_reason) if row.end_reason else None,
        minutes=row.minutes,
        overflow_minutes=row.overflow_minutes,
        over_limit_at=row.over_limit_at,
        warning_decision=WarningDecision(row.warning_decision) if row.warning_decision else None,
        warning_reason=row.warning_reason,
        decided_by_id=row.decided_by_id,  # type: ignore[attr-defined]  # FK의 _id 칸
        decided_at=row.decided_at,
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
        away_kind=BreakKind(row.away_kind) if row.away_kind else None,
    )


_UPSERT_PRESENCE = """
INSERT INTO "attendance_presences" (
    "id", "cohort_id", "student_id", "online", "online_changed_at", "online_message_ts",
    "online_message_text", "camera_on", "camera_changed_at", "camera_message_ts",
    "camera_message_text", "ready_at", "last_event_at", "away_since", "away_message_ts",
    "away_message_text", "away_kind", "created_at", "updated_at")
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15, $16, $17, now(), now())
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
    "away_kind" = EXCLUDED."away_kind",
    "updated_at" = now()
"""

_UPSERT_BREAK = """
INSERT INTO "attendance_breaks" (
    "id", "cohort_id", "student_id", "attend_date", "kind", "started_at", "ended_at",
    "end_reason", "minutes", "overflow_minutes", "over_limit_at", "warning_decision",
    "start_message_ts", "start_message_text", "end_message_ts", "end_message_text",
    "created_at", "updated_at")
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15, $16, now(), now())
ON CONFLICT ("id") DO UPDATE SET
    "ended_at" = EXCLUDED."ended_at",
    "end_reason" = EXCLUDED."end_reason",
    "minutes" = EXCLUDED."minutes",
    "overflow_minutes" = EXCLUDED."overflow_minutes",
    "over_limit_at" = COALESCE("attendance_breaks"."over_limit_at", EXCLUDED."over_limit_at"),
    -- 경고 결정은 처음 대기로만 넣고, 그 뒤는 운영진만 바꾼다
    "warning_decision" = COALESCE(
        "attendance_breaks"."warning_decision", EXCLUDED."warning_decision"),
    "end_message_ts" = EXCLUDED."end_message_ts",
    "end_message_text" = EXCLUDED."end_message_text",
    "updated_at" = now()
"""

_UPSERT_DAY_TOTALS = """
INSERT INTO "attendance_days" (
    "id", "cohort_id", "student_id", "attend_date", "daily_break_limit_minutes",
    "break_minutes", "non_participation_minutes", "created_at", "updated_at")
VALUES ($1, $2, $3, $4, $5, $6, $7, now(), now())
ON CONFLICT ("student_id", "attend_date") DO UPDATE SET
    "daily_break_limit_minutes" = EXCLUDED."daily_break_limit_minutes",
    "break_minutes" = EXCLUDED."break_minutes",
    "non_participation_minutes" = EXCLUDED."non_participation_minutes",
    "updated_at" = now()
WHERE ("attendance_days"."daily_break_limit_minutes", "attendance_days"."break_minutes",
       "attendance_days"."non_participation_minutes")
    IS DISTINCT FROM (EXCLUDED."daily_break_limit_minutes", EXCLUDED."break_minutes",
       EXCLUDED."non_participation_minutes")
"""

_INSERT_HISTORY = """
INSERT INTO "attendance_histories" (
    "id", "cohort_id", "student_id", "attend_date", "type", "occurred_at",
    "attendance_break_id", "message_ts", "message_text", "created_at", "updated_at")
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, now(), now())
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
        self, student_id: uuid.UUID, schedule: DaySchedule, *, linked: bool, monitoring: bool
    ) -> DayRecord:
        day = schedule.day
        rows = await AttendanceBreakModel.filter(student_id=student_id, attend_date=day)
        closed = sum(r.minutes for r in rows if r.ended_at is not None)
        open_row = next((r for r in rows if r.ended_at is None), None)
        day_row = await AttendanceDayModel.get_or_none(student_id=student_id, attend_date=day)
        entry_minute = day_row.hrd_entry_minute if day_row is not None else None
        qr_entry = at_minute(day, entry_minute) if entry_minute is not None else None
        found = await AttendanceHistoryModel.filter(
            student_id=student_id, attend_date=day, type__in=list(ONCE_PER_DAY)
        ).values_list("type", flat=True)
        types = {str(t) for t in found}
        return DayRecord(
            calc=break_calc(schedule, monitoring=monitoring, linked=linked, qr_entry=qr_entry),
            open_row=_interval(open_row) if open_row is not None else None,
            closed_minutes=closed,
            recorded=frozenset(t for t in ONCE_PER_DAY if t.value in types),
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
        totals: DayTotals | None = None,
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
                    b.end_reason.value if b.end_reason else None,
                    b.minutes,
                    b.overflow_minutes,
                    b.over_limit_at,
                    b.warning_decision.value if b.warning_decision else None,
                    b.start.ts if b.start else None,
                    b.start.text if b.start else None,
                    b.end.ts if b.end else None,
                    b.end.text if b.end else None,
                ],
            )
        if totals is not None:
            await db.execute_query(
                _UPSERT_DAY_TOTALS,
                [
                    new_id(),
                    cohort_id,
                    student_id,
                    day,
                    totals.daily_break_limit_minutes,
                    totals.break_minutes,
                    totals.non_participation_minutes,
                ],
            )
        inserted: set[uuid.UUID] = set()
        for h in histories:
            if await _insert_history(db, cohort_id, student_id, day, h):
                inserted.add(h.id)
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
                p.away_kind.value if p.away_kind else None,
            ],
        )


def _history(row: AttendanceHistoryModel, interval: IntervalRow | None) -> HistoryRecord:
    return HistoryRecord(
        id=row.id,
        cohort_id=row.cohort_id,  # type: ignore[attr-defined]  # FK의 _id 칸
        student_id=row.student_id,  # type: ignore[attr-defined]
        attend_date=row.attend_date,
        type=HistoryType(row.type),
        occurred_at=row.occurred_at,
        message=_ref(row.message_ts, row.message_text),
        interval=interval,
    )


async def _history_records(rows: Sequence[AttendanceHistoryModel]) -> list[HistoryRecord]:
    """근거 휴식을 IN 쿼리로 붙인다."""
    ids = {r.attendance_break_id for r in rows if r.attendance_break_id}  # type: ignore[attr-defined]
    breaks = {b.id: _interval(b) for b in await AttendanceBreakModel.filter(id__in=ids)}
    return [
        _history(r, breaks.get(r.attendance_break_id))  # type: ignore[attr-defined]
        for r in rows
    ]


def _group_types(group: HistoryGroup) -> list[str]:
    return [t.value for t, g in HISTORY_GROUPS.items() if g is group]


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
        if query.group is not None:
            rows = rows.filter(type__in=_group_types(query.group))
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
    ) -> dict[HistoryGroup, int]:
        rows = await self._base(cohort_id, query).values_list("type", flat=True)
        counts = dict.fromkeys(HistoryGroup, 0)
        for t in rows:
            counts[HISTORY_GROUPS[HistoryType(t)]] += 1
        return counts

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

    async def history_by_break(
        self, break_id: uuid.UUID, type: HistoryType
    ) -> HistoryRecord | None:
        row = await AttendanceHistoryModel.get_or_none(attendance_break_id=break_id, type=type)
        if row is None:
            return None
        (record,) = await _history_records([row])
        return record

    async def day_intervals(self, student_id: uuid.UUID, day: date) -> list[IntervalRow]:
        rows = await AttendanceBreakModel.filter(student_id=student_id, attend_date=day)
        return [_interval(r) for r in rows]

    async def daily_break_limit(self, student_id: uuid.UUID, day: date) -> int | None:
        value = (
            await AttendanceDayModel.filter(student_id=student_id, attend_date=day)
            .first()
            .values_list("daily_break_limit_minutes", flat=True)
        )
        return cast(int | None, value)

    async def warning_count(self, student_id: uuid.UUID, start: date, end: date) -> int:
        return await AttendanceBreakModel.filter(
            student_id=student_id,
            attend_date__gte=start,
            attend_date__lte=end,
            warning_decision=WarningDecision.WARNED,
        ).count()


_EXPIRE_PENDING = """
UPDATE attendance_breaks
SET warning_decision = 'NO_SANCTION', warning_reason = $2, decided_at = $3, updated_at = $3
WHERE warning_decision = 'PENDING' AND attend_date < $1
RETURNING id
"""


class TortoiseWarningStore:
    """1회 초과 경고 결정 (R-3b, T88)."""

    async def _target(self, row: AttendanceBreakModel) -> WarningTarget:
        history_id = (
            await AttendanceHistoryModel.filter(
                attendance_break_id=row.id, type=HistoryType.BREAK_OVER_LIMIT
            )
            .first()
            .values_list("id", flat=True)
        )
        return WarningTarget(
            cohort_id=row.cohort_id,  # type: ignore[attr-defined]  # FK의 _id 칸
            student_id=row.student_id,  # type: ignore[attr-defined]
            attend_date=row.attend_date,
            interval=_interval(row),
            history_id=cast(uuid.UUID | None, history_id),
        )

    async def get_target(self, cohort_id: uuid.UUID, break_id: uuid.UUID) -> WarningTarget | None:
        row = await AttendanceBreakModel.get_or_none(id=break_id, cohort_id=cohort_id)
        return None if row is None else await self._target(row)

    async def lock_target(self, cohort_id: uuid.UUID, break_id: uuid.UUID) -> WarningTarget | None:
        row = await AttendanceBreakModel.get_or_none(id=break_id, cohort_id=cohort_id)
        if row is None:
            return None
        first = row.attend_date.replace(day=1)
        locked = (
            await AttendanceBreakModel.filter(
                Q(id=break_id)
                | Q(
                    student_id=row.student_id,  # type: ignore[attr-defined]
                    attend_date__gte=first,
                    over_limit_at__isnull=False,
                )
            )
            .filter(attend_date__lt=_next_month(first))
            .order_by("id")
            .select_for_update()
        )
        mine = next((r for r in locked if r.id == break_id), None)
        return None if mine is None else await self._target(mine)

    async def decide(
        self,
        break_id: uuid.UUID,
        decision: WarningDecision,
        reason: str,
        *,
        actor_id: uuid.UUID | None,
        at: datetime,
    ) -> None:
        await AttendanceBreakModel.filter(
            id=break_id, warning_decision=WarningDecision.PENDING
        ).update(
            warning_decision=decision,
            warning_reason=reason,
            decided_by_id=actor_id,
            decided_at=at,
        )

    async def add_outing_target(self, target: WarningTarget, at: datetime) -> bool:
        draft = HistoryDraft(type=HistoryType.OUTING_TARGET, at=at, break_id=target.interval.id)
        added = await _insert_history(
            _db(), target.cohort_id, target.student_id, target.attend_date, draft
        )
        return added > 0

    async def expire_pending(self, before: date, reason: str, at: datetime) -> list[uuid.UUID]:
        rows = await _db().execute_query_dict(_EXPIRE_PENDING, [before, reason, at])
        if not rows:
            return []
        ids = [r["id"] for r in rows]
        found = await AttendanceHistoryModel.filter(
            attendance_break_id__in=ids, type=HistoryType.BREAK_OVER_LIMIT
        ).values_list("id", flat=True)
        return cast(list[uuid.UUID], found)


_OUTING_ROWS = """
SELECT h.student_id,
       (SELECT count(*) FROM attendance_breaks b
        WHERE b.student_id = h.student_id AND b.attend_date = h.attend_date
          AND b.over_limit_at IS NOT NULL) AS over_limit_count,
       (SELECT count(*) FROM attendance_breaks b
        WHERE b.student_id = h.student_id AND b.attend_date >= $3 AND b.attend_date < $4
          AND b.warning_decision = 'WARNED') AS monthly_warnings
FROM attendance_histories h
WHERE h.cohort_id = $1 AND h.attend_date = $2 AND h.type = 'OUTING_TARGET'
ORDER BY h.occurred_at, h.id
"""

_ABSENCE_ROWS = """
SELECT h.student_id, COALESCE(d.break_minutes, 0) AS total_break,
       COALESCE(d.non_participation_minutes, 0) AS non_participation
FROM attendance_histories h
LEFT JOIN attendance_days d ON d.student_id = h.student_id AND d.attend_date = h.attend_date
WHERE h.cohort_id = $1 AND h.attend_date = $2 AND h.type = 'ABSENCE_TARGET'
ORDER BY h.occurred_at, h.id
"""


class TortoiseSummaryStore:
    """종료 요약·미퇴실 공유에 넣을 값 (R-4, T89)."""

    async def end_summary(self, cohort_id: uuid.UUID, day: date) -> EndSummaryData:
        first = day.replace(day=1)
        db = _db()
        outing = await db.execute_query_dict(
            _OUTING_ROWS, [cohort_id, day, first, _next_month(first)]
        )
        absence = await db.execute_query_dict(_ABSENCE_ROWS, [cohort_id, day])
        pending = await AttendanceBreakModel.filter(
            cohort_id=cohort_id, attend_date=day, warning_decision=WarningDecision.PENDING
        ).order_by("started_at", "id")
        return EndSummaryData(
            outing=tuple(
                OutingRow(r["student_id"], r["over_limit_count"], r["monthly_warnings"])
                for r in outing
            ),
            absence=tuple(
                AbsenceRow(r["student_id"], r["total_break"], r["non_participation"])
                for r in absence
            ),
            pending=tuple(
                PendingRow(
                    student_id=r.student_id,  # type: ignore[attr-defined]  # FK의 _id 칸
                    break_start=r.started_at,
                    minutes=r.minutes,
                )
                for r in pending
            ),
        )

    async def history_students(
        self, cohort_id: uuid.UUID, history_ids: Sequence[uuid.UUID]
    ) -> list[uuid.UUID]:
        if not history_ids:
            return []
        rows = await AttendanceHistoryModel.filter(
            cohort_id=cohort_id, id__in=list(history_ids)
        ).values_list("student_id", flat=True)
        return list(dict.fromkeys(cast(list[uuid.UUID], rows)))


def _next_month(first: date) -> date:
    return (first.replace(day=28) + timedelta(days=4)).replace(day=1)
