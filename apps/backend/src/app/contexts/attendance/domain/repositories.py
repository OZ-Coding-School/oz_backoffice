"""attendance 리포지토리 Protocol."""

import uuid
from collections.abc import Sequence
from datetime import date, datetime
from typing import Protocol

from app.contexts.attendance.domain.enums import HrdRecheckResult
from app.contexts.attendance.domain.hrd_sync import HrdDayValues, ReflectedIssue
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.attendance.domain.state import BreakRow, DayValues, IssueDraft
from app.contexts.attendance.domain.zep_ingest import ZepDaySnapshot


class AttendanceSettingsRepository(Protocol):
    async def get_by_cohort(self, cohort_id: uuid.UUID) -> AttendanceSettings | None: ...

    async def lock_by_cohort(self, cohort_id: uuid.UUID) -> AttendanceSettings | None:
        """행 잠금 (저장·시작·중지 직렬화)."""
        ...

    async def add(self, settings: AttendanceSettings) -> None: ...

    async def save(self, settings: AttendanceSettings) -> None: ...


class AttendanceRecordStore(Protocol):
    """출결 기록(일자·확인 항목)의 HRD 칸 (T38·T40·T49)."""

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

    async def reflected_issues(self, cohort_id: uuid.UUID, day: date) -> list[ReflectedIssue]:
        """그날 'HRD 반영'을 체크한 확인 항목 (외출·지각·조퇴·결석)."""
        ...

    async def awaiting_recheck_dates(
        self, cohort_id: uuid.UUID, reflected_before: datetime
    ) -> set[date]:
        """이 시각 전에 'HRD 반영'을 체크했는데 아직 재조회하지 않은 확인 항목의 날짜."""
        ...

    async def set_recheck(
        self, results: list[tuple[uuid.UUID, HrdRecheckResult]], now: datetime
    ) -> None: ...


class ZepRecordStore(Protocol):
    """ZEP 이벤트 판정 결과의 기록 (T43·T52)."""

    async def zep_snapshot(self, student_id: uuid.UUID, day: date) -> ZepDaySnapshot:
        """상태를 다시 만들 때 읽는 그날 값과 그달 초과 횟수."""
        ...

    async def close_open_intervals(self, student_id: uuid.UUID, day: date) -> int:
        """진행 중으로 남은 구간 행을 마지막으로 알던 때(시작 + 저장한 분)에 닫는다."""
        ...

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
        """일자 행 ZEP·휴식 칸 upsert, 구간 행 upsert, 확인 항목 추가(이미 있으면 건너뜀)."""
        ...
