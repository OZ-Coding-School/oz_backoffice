"""기수 출결 감시 설정 점검 (decisions T29, 계획 AT-3b, 원본 `/api/setup/check`).

저장된 설정 기준으로 감시·발송에 필요한 연결을 하나씩 확인한다. 아무것도 바꾸지 않는다.

1. Slack 봇 연결 (워크스페이스 일치)
2. ZEP 로그 채널: 지정했는지, 봇이 볼 수 있고 들어가 있는지
3. 과정 알림 채널: 같은 기준
4. 알림 담당: 기수 담당 조교가 있는지, 알림 담당 모두 Slack 멤버 ID가 있는지
5. 수강생 Discord 서버: Discord DM을 켰을 때만, 기수 서버가 연결돼 있고 봇이 들어가 있는지

결과는 항목마다 `ok`·`error`·`skipped`(확인하지 않음)와 설명이다.
"""

import uuid
from dataclasses import dataclass
from typing import Literal, Protocol

from app.contexts.attendance.application.connection import DriverState, SlackStatus
from app.contexts.attendance.application.settings_service import AttendanceDirectory
from app.contexts.attendance.domain.messaging import DirectoryChannel, MessagingError
from app.contexts.attendance.domain.repositories import AttendanceSettingsRepository
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.shared.errors import NotFoundError

CheckState = Literal["ok", "error", "skipped"]
CheckKey = Literal["slack", "zep_log_channel", "alert_channel", "alert_staff", "discord_guild"]


@dataclass(frozen=True, slots=True)
class SetupCheck:
    key: CheckKey
    label: str
    state: CheckState
    detail: str


class SetupProbe(Protocol):
    """`AttendanceConnectionService`가 구현한다."""

    async def slack_status(self) -> SlackStatus: ...

    @property
    def discord_state(self) -> DriverState: ...

    async def slack_channel(self, channel_id: str) -> DirectoryChannel | None: ...

    async def discord_guild_name(self, guild_id: str) -> str | None: ...


class AttendanceSetupChecker:
    def __init__(
        self,
        *,
        settings: AttendanceSettingsRepository,
        directory: AttendanceDirectory,
        probe: SetupProbe,
    ) -> None:
        self._settings = settings
        self._directory = directory
        self._probe = probe

    async def check(self, cohort_id: uuid.UUID) -> list[SetupCheck]:
        cohort = await self._directory.cohort(cohort_id)
        if cohort is None:
            raise NotFoundError("기수를 찾을 수 없습니다.", code="cohort_not_found")
        settings = await self._settings.get_by_cohort(cohort_id) or AttendanceSettings(
            cohort_id=cohort_id
        )
        slack, slack_ok = await self._slack()
        return [
            slack,
            await self._channel(
                "zep_log_channel", "ZEP 로그 채널", settings.zep_log_channel_id, slack_ok
            ),
            await self._channel(
                "alert_channel", "과정 알림 채널", cohort.slack_channel_id, slack_ok
            ),
            await self._staff(cohort_id),
            await self._discord(settings, cohort.discord_guild_id),
        ]

    async def _slack(self) -> tuple[SetupCheck, bool]:
        label = "Slack 봇 연결"
        status = await self._probe.slack_status()
        if status.state == "console":
            return SetupCheck(
                "slack", label, "skipped", "개발용 설정(console)이라 Slack을 확인하지 않습니다."
            ), False
        if status.state == "not_configured":
            return SetupCheck(
                "slack", label, "error", "Slack 봇 토큰이 설정되어 있지 않습니다."
            ), False
        if status.state == "error":
            return SetupCheck(
                "slack", label, "error", f"Slack에 연결하지 못했습니다 ({status.error})."
            ), False
        if status.team_matches is False:
            return SetupCheck(
                "slack",
                label,
                "error",
                f"다른 워크스페이스({status.team_name})의 봇입니다. 봇 토큰을 확인하세요.",
            ), False
        return SetupCheck("slack", label, "ok", f"{status.bot_name} · {status.team_name}"), True

    async def _channel(
        self, key: CheckKey, label: str, channel_id: str | None, slack_ok: bool
    ) -> SetupCheck:
        if channel_id is None:
            return SetupCheck(key, label, "error", "채널을 지정하지 않았습니다.")
        if not slack_ok:
            return SetupCheck(key, label, "skipped", "Slack 봇 연결을 먼저 확인하세요.")
        try:
            channel = await self._probe.slack_channel(channel_id)
        except MessagingError as e:
            return SetupCheck(key, label, "error", f"채널을 확인하지 못했습니다 ({e.reason}).")
        if channel is None:
            return SetupCheck(
                key,
                label,
                "error",
                "채널을 찾을 수 없습니다. 비공개 채널이면 봇을 먼저 초대하세요.",
            )
        if not channel.is_member:
            return SetupCheck(
                key, label, "error", f"#{channel.name}에 봇이 없습니다. 채널에 봇을 초대하세요."
            )
        return SetupCheck(key, label, "ok", f"#{channel.name}")

    async def _staff(self, cohort_id: uuid.UUID) -> SetupCheck:
        label = "알림 담당 Slack ID"
        staff = await self._directory.alert_staff(cohort_id)
        if not staff.assistants:
            return SetupCheck(
                "alert_staff", label, "error", "기수 담당 조교가 없습니다. 담당자를 지정하세요."
            )
        members = {m.employee_id: m for m in (*staff.assistants, *staff.managers)}
        missing = [m.name for m in members.values() if not m.slack_member_id]
        if missing:
            return SetupCheck(
                "alert_staff",
                label,
                "error",
                f"Slack 멤버 ID가 없는 담당: {', '.join(missing)}",
            )
        return SetupCheck(
            "alert_staff",
            label,
            "ok",
            f"조교 {len(staff.assistants)}명 · 매니저 {len(staff.managers)}명",
        )

    async def _discord(self, settings: AttendanceSettings, guild_id: str | None) -> SetupCheck:
        label = "수강생 Discord 서버"
        if not settings.student_dm_enabled:
            return SetupCheck("discord_guild", label, "skipped", "Discord DM 발송을 쓰지 않습니다.")
        if guild_id is None:
            return SetupCheck(
                "discord_guild", label, "error", "기수 디스코드 서버가 연결되어 있지 않습니다."
            )
        state = self._probe.discord_state
        if state == "console":
            return SetupCheck(
                "discord_guild",
                label,
                "skipped",
                "개발용 설정(console)이라 Discord를 확인하지 않습니다.",
            )
        if state == "not_configured":
            return SetupCheck(
                "discord_guild", label, "error", "Discord 봇 토큰이 설정되어 있지 않습니다."
            )
        try:
            name = await self._probe.discord_guild_name(guild_id)
        except MessagingError as e:
            return SetupCheck(
                "discord_guild", label, "error", f"서버를 확인하지 못했습니다 ({e.reason})."
            )
        if name is None:
            return SetupCheck("discord_guild", label, "error", "봇이 기수 서버에 없습니다.")
        return SetupCheck("discord_guild", label, "ok", name)
