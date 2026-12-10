"""attendance 리포지토리 Protocol."""

import uuid
from typing import Protocol

from app.contexts.attendance.domain.settings import AttendanceSettings


class AttendanceSettingsRepository(Protocol):
    async def get_by_cohort(self, cohort_id: uuid.UUID) -> AttendanceSettings | None: ...

    async def lock_by_cohort(self, cohort_id: uuid.UUID) -> AttendanceSettings | None:
        """행 잠금 (저장·시작·중지 직렬화)."""
        ...

    async def add(self, settings: AttendanceSettings) -> None: ...

    async def save(self, settings: AttendanceSettings) -> None: ...
