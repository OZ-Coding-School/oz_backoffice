"""attendance 리포지토리 구현 (Tortoise)."""

import uuid
from collections.abc import Sequence
from datetime import date, datetime, timedelta
from typing import Any

from tortoise import connections
from tortoise.exceptions import IntegrityError

from app.contexts.attendance.domain.enums import (
    AttendanceStatus,
    BreakKind,
    HrdRecheckResult,
    IssueStatus,
)
from app.contexts.attendance.domain.hrd_sync import (
    HRD_REFLECTED_RESULTS,
    HrdDayValues,
    ReflectedIssue,
)
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.attendance.domain.state import BreakRow, DayValues, IssueDraft
from app.contexts.attendance.domain.zep_ingest import ZepDaySnapshot
from app.contexts.attendance.infrastructure.models import (
    AttendanceBreakModel,
    AttendanceDayModel,
    AttendanceIssueModel,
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
        "status",
        "monitoring_enabled",
        "notifications_enabled",
        "notify_slack",
        "notify_discord",
        "activated_at",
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
        "dm_messages",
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
        values["dm_messages"] = dict(entity.dm_messages)
        return values

    async def get_by_cohort(self, cohort_id: uuid.UUID) -> AttendanceSettings | None:
        row = await AttendanceSettingsModel.get_or_none(cohort_id=cohort_id)
        return self.to_entity(row) if row else None

    async def lock_by_cohort(self, cohort_id: uuid.UUID) -> AttendanceSettings | None:
        row = await AttendanceSettingsModel.select_for_update().get_or_none(cohort_id=cohort_id)
        return self.to_entity(row) if row else None

    async def list_running_by_channel(self, channel_id: str) -> list[AttendanceSettings]:
        rows = await AttendanceSettingsModel.filter(
            zep_log_channel_id=channel_id, status=AttendanceStatus.RUNNING
        )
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

    async def reflected_issues(self, cohort_id: uuid.UUID, day: date) -> list[ReflectedIssue]:
        rows = await AttendanceIssueModel.filter(
            day__cohort_id=cohort_id,
            day__attend_date=day,
            status=IssueStatus.RESOLVED,
            result__in=HRD_REFLECTED_RESULTS,
            hrd_reflected_at__isnull=False,
        ).values("id", "day__student_id", "result")
        return [
            ReflectedIssue(
                issue_id=row["id"], student_id=row["day__student_id"], result=row["result"]
            )
            for row in rows
        ]

    async def awaiting_recheck_dates(
        self, cohort_id: uuid.UUID, reflected_before: datetime
    ) -> set[date]:
        rows = await AttendanceIssueModel.filter(
            day__cohort_id=cohort_id,
            status=IssueStatus.RESOLVED,
            result__in=HRD_REFLECTED_RESULTS,
            hrd_reflected_at__lt=reflected_before,
            hrd_rechecked_at__isnull=True,
        ).values_list("day__attend_date", flat=True)
        return set(rows)  # type: ignore[arg-type]  # values_list(flat=True)는 날짜 목록

    async def set_recheck(
        self, results: list[tuple[uuid.UUID, HrdRecheckResult]], now: datetime
    ) -> None:
        for result in (HrdRecheckResult.MATCH, HrdRecheckResult.MISMATCH):
            ids = [issue_id for issue_id, r in results if r == result]
            if ids:
                await AttendanceIssueModel.filter(id__in=ids).update(
                    hrd_recheck_result=result, hrd_rechecked_at=now
                )


def _db() -> Any:
    """현재 트랜잭션(UoW) 안이면 그 연결."""
    return connections.get("default")


_UPSERT_DAY = """
INSERT INTO "attendance_days" (
    "id", "cohort_id", "student_id", "attend_date", "zep_first_entry_at", "zep_camera_on_at",
    "daily_break_allowance_minutes", "break_minutes", "handled_break_minutes",
    "final_statuses", "reasons", "created_at", "updated_at")
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, 0, '{}', '{}', now(), now())
ON CONFLICT ("student_id", "attend_date") DO UPDATE SET
    "zep_first_entry_at" = EXCLUDED."zep_first_entry_at",
    "zep_camera_on_at" = EXCLUDED."zep_camera_on_at",
    "daily_break_allowance_minutes" = EXCLUDED."daily_break_allowance_minutes",
    "break_minutes" = EXCLUDED."break_minutes",
    "updated_at" = now()
RETURNING "id"
"""

_UPSERT_BREAK = """
INSERT INTO "attendance_breaks" (
    "id", "day_id", "kind", "started_at", "ended_at", "minutes",
    "start_message_ts", "start_message_text", "end_message_ts", "end_message_text",
    "over_limit_seq", "over_daily", "created_at", "updated_at")
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, now(), now())
ON CONFLICT ("id") DO UPDATE SET
    "ended_at" = EXCLUDED."ended_at",
    "minutes" = EXCLUDED."minutes",
    "end_message_ts" = EXCLUDED."end_message_ts",
    "end_message_text" = EXCLUDED."end_message_text",
    "over_limit_seq" = EXCLUDED."over_limit_seq",
    "over_daily" = EXCLUDED."over_daily",
    "updated_at" = now()
"""

_INSERT_ISSUE = """
INSERT INTO "attendance_issues" (
    "id", "day_id", "attendance_break_id", "type", "status", "handled_break_minutes",
    "created_at", "updated_at")
VALUES ($1, $2, $3, $4, 'OPEN', 0, now(), now())
ON CONFLICT DO NOTHING
"""


class TortoiseZepRecordStore:
    async def zep_snapshot(self, student_id: uuid.UUID, day: date) -> ZepDaySnapshot:
        month_over = await AttendanceBreakModel.filter(
            day__student_id=student_id,
            day__attend_date__gte=day.replace(day=1),
            day__attend_date__lte=day,
            over_limit_seq__isnull=False,
        ).count()
        row = await AttendanceDayModel.get_or_none(student_id=student_id, attend_date=day)
        if row is None:
            return ZepDaySnapshot(month_over_count=month_over)
        breaks = await AttendanceBreakModel.filter(
            day_id=row.id, kind=BreakKind.CAMERA_OFF
        ).values_list("minutes", "ended_at", "over_daily")
        closed = sum(m for m, ended_at, _ in breaks if ended_at is not None)
        return ZepDaySnapshot(
            zep_entered_at=row.zep_first_entry_at,
            ready_at=row.zep_camera_on_at,
            break_total=timedelta(minutes=closed),
            handled_break=timedelta(minutes=row.handled_break_minutes),
            month_over_count=month_over,
            daily_exceeded=any(over for _, _, over in breaks),
        )

    async def close_open_intervals(self, student_id: uuid.UUID, day: date) -> int:
        rows = await AttendanceBreakModel.filter(
            day__student_id=student_id, day__attend_date=day, ended_at__isnull=True
        )
        for row in rows:
            row.ended_at = row.started_at + timedelta(minutes=row.minutes)
            await row.save(update_fields=["ended_at", "updated_at"])
        return len(rows)

    async def save_zep(
        self,
        cohort_id: uuid.UUID,
        student_id: uuid.UUID,
        day: date,
        *,
        values: DayValues,
        breaks: Sequence[BreakRow],
        issues: Sequence[IssueDraft],
    ) -> None:
        db = _db()
        rows = await db.execute_query_dict(
            _UPSERT_DAY,
            [
                new_id(),
                cohort_id,
                student_id,
                day,
                values.zep_first_entry_at,
                values.zep_camera_on_at,
                values.daily_break_allowance_minutes,
                values.break_minutes,
            ],
        )
        day_id = rows[0]["id"]
        for b in breaks:
            await db.execute_query(
                _UPSERT_BREAK,
                [
                    b.id,
                    day_id,
                    b.kind.value,
                    b.started_at,
                    b.ended_at,
                    b.minutes,
                    b.start.ts if b.start else None,
                    b.start.text if b.start else None,
                    b.end.ts if b.end else None,
                    b.end.text if b.end else None,
                    b.over_limit_seq,
                    b.over_daily,
                ],
            )
        for issue in issues:
            await db.execute_query(
                _INSERT_ISSUE, [new_id(), day_id, issue.break_id, issue.type.value]
            )
