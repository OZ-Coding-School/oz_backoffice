"""attendance 리포지토리 구현 (Tortoise)."""

import uuid
from datetime import date, datetime
from typing import Any

from tortoise.exceptions import IntegrityError

from app.contexts.attendance.domain.enums import HrdRecheckResult, IssueStatus
from app.contexts.attendance.domain.hrd_sync import (
    HRD_REFLECTED_RESULTS,
    HrdDayValues,
    ReflectedIssue,
)
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.attendance.infrastructure.models import (
    AttendanceDayModel,
    AttendanceIssueModel,
    AttendanceSettingsModel,
)
from app.core.persistence import TortoiseRepository
from app.shared.errors import ConflictError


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
