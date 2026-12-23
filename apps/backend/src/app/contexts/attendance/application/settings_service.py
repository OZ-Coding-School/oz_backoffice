"""기수 출결 감시 설정·과정 알림 채널 (decisions T4·T19·T53).

- 처음 조회하면 저장하지 않은 기본값을 돌려주고, 처음 저장할 때 행을 만든다.
- 저장은 `revision`이 다르면 409 `attendance_settings_conflict`.
- 감시 켜기·끄기는 없다. ZEP 로그 채널이 있는 진행 중 기수의 감시일이면 ZEP 수신이 감시한다(T53).
- 알림 담당(조교·매니저)은 담당 배정에서 계산해 함께 돌려준다(읽기 전용, T4).
- 모든 변경은 `audit_logs`(target_type `attendance_settings`)에 전·후 스냅샷으로 남긴다
  (변경 이력은 `history`, 복원은 하지 않는다 T29).
"""

import dataclasses
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from enum import Enum
from typing import Any, Protocol

from app.contexts.attendance.domain.channel_names import alert_channel_name, zep_log_channel_name
from app.contexts.attendance.domain.repositories import AttendanceSettingsRepository
from app.contexts.attendance.domain.schedule import DayGuide
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.audit.application.recorder import AuditRecorder
from app.core.uow import UnitOfWork
from app.shared.errors import NotFoundError, PermissionDeniedError


@dataclass(frozen=True, slots=True)
class AlertStaffMember:
    employee_id: uuid.UUID
    name: str
    slack_member_id: str | None
    discord_user_id: str | None = None  # 시험 DM 받을 곳 (T31)


@dataclass(frozen=True, slots=True)
class AlertStaff:
    """조교 = 기수 담당자, 매니저 = 과정 담당자 중 직위 '운영 매니저' (T4)."""

    assistants: tuple[AlertStaffMember, ...] = ()
    managers: tuple[AlertStaffMember, ...] = ()


@dataclass(frozen=True, slots=True)
class AttendanceCohort:
    cohort_id: uuid.UUID
    bootcamp_id: uuid.UUID
    slack_channel_id: str | None  # 과정 알림 채널
    discord_guild_id: str | None = None  # 기수 디스코드 서버
    bootcamp_code: str = ""
    cohort_number: int = 0
    bootcamp_name: str = ""


@dataclass(frozen=True, slots=True)
class BootcampCohort:
    """같은 과정의 기수 (이전 기수 복사 후보, T90 ②)."""

    cohort_id: uuid.UUID
    cohort_number: int
    start_date: date
    end_date: date


@dataclass(frozen=True, slots=True)
class CopySource:
    cohort: BootcampCohort
    saved_at: datetime | None  # 설정을 마지막으로 저장한 때


@dataclass(frozen=True, slots=True)
class AttendanceBootcamp:
    bootcamp_id: uuid.UUID
    code: str
    slack_channel_id: str | None  # 과정 알림 채널


@dataclass(frozen=True, slots=True)
class ReadScope:
    """과정 알림 채널 조회 범위 (`attendance.settings.read`)."""

    is_global: bool
    bootcamp_ids: frozenset[uuid.UUID]
    cohort_ids: frozenset[uuid.UUID]


class AttendanceDirectory(Protocol):
    """학사·조직 조회와 과정 알림 채널 저장 (`app.composition.attendance_cohorts`)."""

    async def cohort(self, cohort_id: uuid.UUID) -> AttendanceCohort | None: ...

    async def alert_staff(self, cohort_id: uuid.UUID) -> AlertStaff: ...

    async def bootcamp_channel(self, bootcamp_id: uuid.UUID) -> str | None:
        """과정이 없으면 404 `bootcamp_not_found`."""
        ...

    async def bootcamp_cohort_ids(self, bootcamp_id: uuid.UUID) -> set[uuid.UUID]: ...

    async def bootcamp_cohorts(self, bootcamp_id: uuid.UUID) -> list[BootcampCohort]: ...

    async def set_bootcamp_channel(
        self, bootcamp_id: uuid.UUID, channel_id: str | None, *, actor_id: uuid.UUID
    ) -> None: ...


@dataclass(frozen=True, slots=True)
class SettingsView:
    settings: AttendanceSettings
    configured: bool  # 저장된 행이 있는지
    bootcamp_id: uuid.UUID
    bootcamp_channel_id: str | None
    alert_staff: AlertStaff
    zep_log_channel_suggestion: str | None = None  # 이름 규칙대로의 채널 이름 (T27)
    bootcamp_channel_suggestion: str | None = None

    @property
    def guide(self) -> DayGuide:
        return DayGuide.of(self.settings)


def _jsonable(value: Any) -> Any:
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, date | datetime):
        return value.isoformat()
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, tuple):
        return [_jsonable(v) for v in value]
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    return value


def snapshot(settings: AttendanceSettings) -> dict[str, Any]:
    skip = {"id", "created_at", "updated_at"}
    return {
        f.name: _jsonable(getattr(settings, f.name))
        for f in dataclasses.fields(settings)
        if f.init and f.name not in skip
    }


class AttendanceSettingsService:
    def __init__(
        self,
        *,
        settings: AttendanceSettingsRepository,
        directory: AttendanceDirectory,
        audit: AuditRecorder,
        uow: UnitOfWork,
    ) -> None:
        self._settings = settings
        self._directory = directory
        self._audit = audit
        self._uow = uow

    # ------------------------------------------------------------------ 기수 설정
    async def get(self, cohort_id: uuid.UUID) -> SettingsView:
        cohort = await self._cohort(cohort_id)
        current = await self._settings.get_by_cohort(cohort_id)
        code = cohort.bootcamp_code
        return SettingsView(
            settings=current or AttendanceSettings(cohort_id=cohort_id),
            configured=current is not None,
            bootcamp_id=cohort.bootcamp_id,
            bootcamp_channel_id=cohort.slack_channel_id,
            alert_staff=await self._directory.alert_staff(cohort_id),
            zep_log_channel_suggestion=(
                zep_log_channel_name(code, cohort.cohort_number) if code else None
            ),
            bootcamp_channel_suggestion=alert_channel_name(code) if code else None,
        )

    async def preview(self, cohort_id: uuid.UUID, values: dict[str, Any]) -> DayGuide:
        """저장하지 않고 고친 값으로 하루 기준 시각을 계산한다(저장과 같은 검증, 422)."""
        await self._cohort(cohort_id)
        current = await self._settings.get_by_cohort(cohort_id)
        base = current or AttendanceSettings(cohort_id=cohort_id)
        return DayGuide.of(base.changed(values))

    # ------------------------------------------------------------------ 이전 기수 복사 (T90 ②)
    async def copy_sources(self, cohort_id: uuid.UUID) -> list[CopySource]:
        """같은 과정에서 설정을 저장한 다른 기수 (종료 포함, 최근 기수부터)."""
        cohort = await self._cohort(cohort_id)
        others = {
            c.cohort_id: c
            for c in await self._directory.bootcamp_cohorts(cohort.bootcamp_id)
            if c.cohort_id != cohort_id
        }
        saved = await self._settings.list_by_cohorts(list(others))
        sources = [CopySource(cohort=others[s.cohort_id], saved_at=s.updated_at) for s in saved]
        return sorted(
            sources, key=lambda s: (s.cohort.cohort_number, s.cohort.start_date), reverse=True
        )

    async def copy_values(self, cohort_id: uuid.UUID, source_id: uuid.UUID) -> AttendanceSettings:
        """고른 기수의 설정. ZEP 로그 채널·휴강일은 빼고 돌려준다(저장하지 않음).

        같은 과정의 다른 기수이고 설정을 저장했을 때만, 아니면 404
        `attendance_copy_source_not_found`.
        """
        cohort = await self._cohort(cohort_id)
        source = await self._directory.cohort(source_id)
        found = (
            await self._settings.get_by_cohort(source_id)
            if source is not None
            and source_id != cohort_id
            and source.bootcamp_id == cohort.bootcamp_id
            else None
        )
        if found is None:
            raise NotFoundError(
                "복사할 수 있는 기수 설정이 없습니다.", code="attendance_copy_source_not_found"
            )
        return found.changed({"zep_log_channel_id": None, "closed_days": ()})

    async def save(
        self, cohort_id: uuid.UUID, values: dict[str, Any], *, revision: int, actor_id: uuid.UUID
    ) -> SettingsView:
        await self._mutate(cohort_id, revision, "update", actor_id, lambda s: s.changed(values))
        return await self.get(cohort_id)

    # ------------------------------------------------------------------ 과정 알림 채널
    async def bootcamp_channel(self, bootcamp_id: uuid.UUID, scope: ReadScope) -> str | None:
        """그 과정의 담당이거나 과정에 속한 기수 하나라도 담당이면 본다 (§2.2)."""
        channel = await self._directory.bootcamp_channel(bootcamp_id)
        if not (scope.is_global or bootcamp_id in scope.bootcamp_ids):
            cohorts = await self._directory.bootcamp_cohort_ids(bootcamp_id)
            if not cohorts & scope.cohort_ids:
                raise PermissionDeniedError(
                    "이 작업을 할 권한이 없습니다.", code="permission_denied"
                )
        return channel

    async def set_bootcamp_channel(
        self, bootcamp_id: uuid.UUID, channel_id: str | None, *, actor_id: uuid.UUID
    ) -> str | None:
        await self._directory.set_bootcamp_channel(bootcamp_id, channel_id, actor_id=actor_id)
        return await self._directory.bootcamp_channel(bootcamp_id)

    # ------------------------------------------------------------------ 내부
    async def _cohort(self, cohort_id: uuid.UUID) -> AttendanceCohort:
        cohort = await self._directory.cohort(cohort_id)
        if cohort is None:
            raise NotFoundError("기수를 찾을 수 없습니다.", code="cohort_not_found")
        return cohort

    async def _mutate(
        self,
        cohort_id: uuid.UUID,
        revision: int,
        action: str,
        actor_id: uuid.UUID,
        change: Callable[[AttendanceSettings], AttendanceSettings],
    ) -> AttendanceSettings:
        await self._cohort(cohort_id)
        async with self._uow:
            current = await self._settings.lock_by_cohort(cohort_id)
            base = current or AttendanceSettings(cohort_id=cohort_id)
            base.check_revision(revision)
            updated = change(base)
            if current is None:
                await self._settings.add(updated)
            else:
                await self._settings.save(updated)
            await self._audit.record(
                actor_user_id=actor_id,
                action=f"attendance.settings.{action}",
                target_type="attendance_settings",
                target_id=updated.id,
                before=snapshot(current) if current else None,
                after=snapshot(updated),
            )
        return updated
