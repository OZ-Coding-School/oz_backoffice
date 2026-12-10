"""출결 Slack 채널 만들기 (decisions T27, 계획 AT-3c).

- 과정 알림 채널 `{과정코드}-출결알림`, 기수 ZEP 로그 채널 `{과정코드}-{기수}기-zep-monitoring`을
  봇이 비공개로 만든다(과정 코드는 소문자로). 봇은 만든 채널에 들어가 있다.
- 채널이 이미 지정돼 있으면 만들지 않는다(409 `attendance_channel_already_set`, 사용자 결정).
- 만들면 바로 저장하고(과정 알림 채널은 학사, ZEP 로그 채널은 기수 감시 설정 `revision` +1),
  만든 사람 + 과정 운영진 전체(과정 담당자 + 그 과정 모든 기수의 기수 담당자)를 초대한다.
  Slack 멤버 ID가 없거나 초대에 실패한 사람은 결과에 사유와 함께 남긴다.
- 담당이 나중에 바뀌어도 자동으로 초대하지 않는다.
"""

import uuid
from dataclasses import dataclass
from typing import Protocol

from app.contexts.attendance.application.settings_service import (
    AlertStaffMember,
    AttendanceBootcamp,
    AttendanceCohort,
    AttendanceSettingsService,
)
from app.contexts.attendance.domain.messaging import (
    DirectoryChannel,
    MessagingError,
    SlackDirectory,
)
from app.contexts.attendance.domain.repositories import AttendanceSettingsRepository
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.shared.errors import (
    BusinessRuleViolation,
    ConflictError,
    NotFoundError,
    ServiceUnavailableError,
)

NO_SLACK_ID = "no_slack_id"
FORBIDDEN_ERRORS = frozenset({"restricted_action", "missing_scope", "not_allowed_token_type"})


def alert_channel_name(bootcamp_code: str) -> str:
    return f"{bootcamp_code.lower()}-출결알림"


def zep_log_channel_name(bootcamp_code: str, cohort_number: int) -> str:
    return f"{bootcamp_code.lower()}-{cohort_number}기-zep-monitoring"


@dataclass(frozen=True, slots=True)
class Invitee:
    name: str
    slack_member_id: str | None
    error: str | None = None  # None이면 초대함, `no_slack_id` 또는 Slack 오류 코드


@dataclass(frozen=True, slots=True)
class CreatedChannel:
    channel_id: str
    channel_name: str
    invitees: tuple[Invitee, ...]
    revision: int | None = None  # ZEP 로그 채널이면 저장 후 기수 설정 revision


class ChannelDirectory(Protocol):
    """`app.composition.attendance_cohorts`가 구현한다."""

    async def cohort(self, cohort_id: uuid.UUID) -> AttendanceCohort | None: ...

    async def bootcamp(self, bootcamp_id: uuid.UUID) -> AttendanceBootcamp | None: ...

    async def bootcamp_team(self, bootcamp_id: uuid.UUID) -> tuple[AlertStaffMember, ...]: ...

    async def staff_member(self, user_id: uuid.UUID) -> AlertStaffMember | None: ...

    async def set_bootcamp_channel(
        self, bootcamp_id: uuid.UUID, channel_id: str | None, *, actor_id: uuid.UUID
    ) -> None: ...


class SlackWriter(Protocol):
    def slack_for_write(self) -> SlackDirectory:
        """console·설정 없음이면 503 `slack_not_configured`."""
        ...


def _already_set() -> ConflictError:
    return ConflictError(
        "이미 채널이 지정되어 있습니다. 채널이 없을 때만 만들 수 있습니다.",
        code="attendance_channel_already_set",
    )


class AttendanceChannelService:
    def __init__(
        self,
        *,
        settings: AttendanceSettingsRepository,
        settings_service: AttendanceSettingsService,
        directory: ChannelDirectory,
        slack: SlackWriter,
    ) -> None:
        self._settings = settings
        self._settings_service = settings_service
        self._directory = directory
        self._slack = slack

    async def create_alert_channel(
        self, bootcamp_id: uuid.UUID, *, actor_id: uuid.UUID
    ) -> CreatedChannel:
        bootcamp = await self._directory.bootcamp(bootcamp_id)
        if bootcamp is None:
            raise NotFoundError("과정을 찾을 수 없습니다.", code="bootcamp_not_found")
        if bootcamp.slack_channel_id:
            raise _already_set()
        slack = self._slack.slack_for_write()
        channel = await self._create(slack, alert_channel_name(bootcamp.code))
        await self._directory.set_bootcamp_channel(bootcamp_id, channel.id, actor_id=actor_id)
        invitees = await self._invite(slack, channel.id, bootcamp_id, actor_id)
        return CreatedChannel(channel_id=channel.id, channel_name=channel.name, invitees=invitees)

    async def create_zep_log_channel(
        self, cohort_id: uuid.UUID, *, revision: int, actor_id: uuid.UUID
    ) -> CreatedChannel:
        cohort = await self._directory.cohort(cohort_id)
        if cohort is None:
            raise NotFoundError("기수를 찾을 수 없습니다.", code="cohort_not_found")
        current = await self._settings.get_by_cohort(cohort_id)
        base = current or AttendanceSettings(cohort_id=cohort_id)
        base.check_revision(revision)  # 채널을 만들기 전에 먼저 본다
        if base.zep_log_channel_id:
            raise _already_set()
        slack = self._slack.slack_for_write()
        channel = await self._create(
            slack, zep_log_channel_name(cohort.bootcamp_code, cohort.cohort_number)
        )
        view = await self._settings_service.save(
            cohort_id, {"zep_log_channel_id": channel.id}, revision=revision, actor_id=actor_id
        )
        invitees = await self._invite(slack, channel.id, cohort.bootcamp_id, actor_id)
        return CreatedChannel(
            channel_id=channel.id,
            channel_name=channel.name,
            invitees=invitees,
            revision=view.settings.revision,
        )

    @staticmethod
    async def _create(slack: SlackDirectory, name: str) -> DirectoryChannel:
        try:
            return await slack.create_private_channel(name)
        except MessagingError as e:
            if e.reason == "name_taken":
                raise ConflictError(
                    f"같은 이름의 Slack 채널(#{name})이 이미 있습니다. 기존 채널을 고르세요.",
                    code="slack_channel_name_taken",
                ) from e
            if e.reason in FORBIDDEN_ERRORS:
                raise BusinessRuleViolation(
                    f"Slack에서 채널을 만들 수 없습니다 ({e.reason}). "
                    "워크스페이스 설정과 봇 권한(groups:write)을 확인하세요.",
                    code=f"slack_{e.reason}",
                ) from e
            if e.reason.startswith("invalid_name"):
                raise BusinessRuleViolation(
                    f"Slack이 채널 이름 #{name}을 받지 않습니다 ({e.reason}).",
                    code="slack_channel_name_invalid",
                ) from e
            raise ServiceUnavailableError(
                "Slack에서 채널을 만들지 못했습니다. 잠시 후 다시 시도해 주세요.",
                code="slack_unavailable",
            ) from e

    async def _invite(
        self,
        slack: SlackDirectory,
        channel_id: str,
        bootcamp_id: uuid.UUID,
        actor_id: uuid.UUID,
    ) -> tuple[Invitee, ...]:
        actor = await self._directory.staff_member(actor_id)
        team = await self._directory.bootcamp_team(bootcamp_id)
        people = list({m.employee_id: m for m in (*([actor] if actor else []), *team)}.values())
        slack_ids = list(dict.fromkeys(m.slack_member_id for m in people if m.slack_member_id))
        failed = await slack.invite(channel_id, slack_ids)
        return tuple(
            Invitee(
                name=m.name,
                slack_member_id=m.slack_member_id,
                error=failed.get(m.slack_member_id) if m.slack_member_id else NO_SLACK_ID,
            )
            for m in people
        )
