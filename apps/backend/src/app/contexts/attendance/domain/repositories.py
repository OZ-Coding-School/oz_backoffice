"""attendance 리포지토리 Protocol."""

import uuid
from collections.abc import Sequence
from datetime import date, datetime
from typing import Protocol

from app.contexts.attendance.domain.hrd_sync import HrdDayValues
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.attendance.domain.state import DayRecord, HistoryDraft, IntervalRow, Presence


class AttendanceSettingsRepository(Protocol):
    async def get_by_cohort(self, cohort_id: uuid.UUID) -> AttendanceSettings | None: ...

    async def lock_by_cohort(self, cohort_id: uuid.UUID) -> AttendanceSettings | None:
        """행 잠금 (저장 직렬화)."""
        ...

    async def add(self, settings: AttendanceSettings) -> None: ...

    async def save(self, settings: AttendanceSettings) -> None: ...


class AttendanceRecordStore(Protocol):
    """출결 일자 행의 HRD 칸 (T38·T49·T53)."""

    async def hrd_values(self, cohort_id: uuid.UUID, day: date) -> dict[uuid.UUID, HrdDayValues]:
        """그날 일자 행이 있는 수강생의 지금 HRD 칸."""
        ...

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
        """새 행 만들기·바뀐 칸 고치기, HRD가 준 수강생(`seen`)의 조회 시각(재조회 시각)."""
        ...


class ZepRecordStore(Protocol):
    """ZEP 현재 상태와 그날 구간·히스토리 (T53·T54)."""

    async def presence(self, student_id: uuid.UUID) -> Presence | None: ...

    async def day_record(
        self,
        student_id: uuid.UUID,
        day: date,
        *,
        break_since: datetime | None,
        exit_since: datetime | None,
    ) -> DayRecord:
        """그날 기록: 시작 시각이 같은 진행 중 구간 행, 닫힌 휴식 분, 그달 초과 수,
        한 번만 만드는 히스토리."""
        ...

    async def save_zep(
        self,
        cohort_id: uuid.UUID,
        student_id: uuid.UUID,
        day: date,
        *,
        presence: Presence,
        breaks: Sequence[IntervalRow],
        histories: Sequence[HistoryDraft],
    ) -> None:
        """현재 상태 upsert, 구간 행 upsert(id), 히스토리 추가(유일 제약에 걸리면 건너뜀)."""
        ...
