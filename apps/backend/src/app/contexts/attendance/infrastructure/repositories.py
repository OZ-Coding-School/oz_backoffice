"""attendance 리포지토리 구현 (Tortoise)."""

import uuid
from typing import Any

from tortoise.exceptions import IntegrityError

from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.attendance.infrastructure.models import AttendanceSettingsModel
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
        "lunch_start_minute",
        "lunch_end_minute",
        "closed_days",
        "break_limit_minutes",
        "daily_break_limit_minutes",
        "admin_basis",
        "reentry_wait_minutes",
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
