"""기수 출결 감시 설정·감시 시작/중지·운영 상태·과정 알림 채널 (decisions T4·T15·T19).

- 처음 조회하면 저장하지 않은 기본값(준비 중)을 돌려주고, 처음 저장할 때 행을 만든다.
- 저장·시작·중지·운영 상태 전환은 `revision`이 다르면 409 `attendance_settings_conflict`.
- [감시 시작] 조건: 종료·보관이 아님, ZEP 로그 채널, 과정 알림 채널,
  Slack 봇 연결(워크스페이스 일치).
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

from app.contexts.attendance.domain.enums import AttendanceStatus
from app.contexts.attendance.domain.repositories import AttendanceSettingsRepository
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.audit.application.recorder import AuditRecorder
from app.core.clock import Clock
from app.core.uow import UnitOfWork
from app.shared.errors import BusinessRuleViolation, NotFoundError, PermissionDeniedError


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

    async def set_bootcamp_channel(
        self, bootcamp_id: uuid.UUID, channel_id: str | None, *, actor_id: uuid.UUID
    ) -> None: ...


class SlackReadiness(Protocol):
    async def slack_ready(self) -> bool:
        """Slack 봇이 연결돼 있고 워크스페이스가 맞는지."""
        ...


@dataclass(frozen=True, slots=True)
class SettingsView:
    settings: AttendanceSettings
    configured: bool  # 저장된 행이 있는지
    bootcamp_id: uuid.UUID
    bootcamp_channel_id: str | None
    alert_staff: AlertStaff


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
        slack: SlackReadiness,
        audit: AuditRecorder,
        clock: Clock,
        uow: UnitOfWork,
    ) -> None:
        self._settings = settings
        self._directory = directory
        self._slack = slack
        self._audit = audit
        self._clock = clock
        self._uow = uow

    # ------------------------------------------------------------------ 기수 설정
    async def get(self, cohort_id: uuid.UUID) -> SettingsView:
        cohort = await self._cohort(cohort_id)
        current = await self._settings.get_by_cohort(cohort_id)
        return SettingsView(
            settings=current or AttendanceSettings(cohort_id=cohort_id),
            configured=current is not None,
            bootcamp_id=cohort.bootcamp_id,
            bootcamp_channel_id=cohort.slack_channel_id,
            alert_staff=await self._directory.alert_staff(cohort_id),
        )

    async def save(
        self, cohort_id: uuid.UUID, values: dict[str, Any], *, revision: int, actor_id: uuid.UUID
    ) -> SettingsView:
        await self._mutate(cohort_id, revision, "update", actor_id, lambda s: s.changed(values))
        return await self.get(cohort_id)

    async def start(
        self, cohort_id: uuid.UUID, *, revision: int, actor_id: uuid.UUID
    ) -> SettingsView:
        cohort = await self._cohort(cohort_id)
        now = self._clock.now()

        def start(s: AttendanceSettings) -> AttendanceSettings:
            started = s.started(now)  # 종료·보관, ZEP 로그 채널은 도메인이 먼저 본다
            if cohort.slack_channel_id is None:
                raise BusinessRuleViolation(
                    "과정 Slack 알림 채널을 먼저 지정하세요.",
                    code="attendance_alert_channel_missing",
                )
            return started

        # Slack 확인은 외부 호출이라 트랜잭션 밖에서 먼저 한다
        if not await self._slack.slack_ready():
            current = await self._settings.get_by_cohort(cohort_id)
            start(current or AttendanceSettings(cohort_id=cohort_id))  # 기수 쪽 사유가 먼저
            raise BusinessRuleViolation(
                "Slack 봇이 연결되어 있지 않습니다. 봇 연결 상태를 확인하세요.",
                code="attendance_slack_not_connected",
            )
        await self._mutate(cohort_id, revision, "start", actor_id, start)
        return await self.get(cohort_id)

    async def stop(
        self, cohort_id: uuid.UUID, *, revision: int, actor_id: uuid.UUID
    ) -> SettingsView:
        await self._cohort(cohort_id)
        await self._mutate(cohort_id, revision, "stop", actor_id, lambda s: s.stopped())
        return await self.get(cohort_id)

    async def change_status(
        self,
        cohort_id: uuid.UUID,
        status: AttendanceStatus,
        *,
        revision: int,
        actor_id: uuid.UUID,
    ) -> SettingsView:
        await self._cohort(cohort_id)
        await self._mutate(cohort_id, revision, "status", actor_id, lambda s: s.with_status(status))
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
