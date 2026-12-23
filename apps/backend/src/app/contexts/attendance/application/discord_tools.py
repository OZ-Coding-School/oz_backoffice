"""수강생 디스코드 연결 도구 (decisions T10·T31, 계획 AT-4b).

- 기수 디스코드 서버 멤버: 수강생 패널에서 Discord ID를 고를 때 쓴다.
  이미 연결된 수강생을 함께 준다.
- 시험 DM은 종류별 문구로 바꿔 `notice_previews`로 옮겼다(T91).
  DM 실패 변환(`dm_failed`)은 함께 쓴다.
- Discord가 console이면 멤버는 빈 목록이다.
"""

import uuid
from dataclasses import dataclass
from typing import Protocol

from app.contexts.attendance.application.roster import RosterDirectory
from app.contexts.attendance.domain.messaging import DiscordDirectory, MessagingError
from app.contexts.attendance.domain.repositories import AttendanceSettingsRepository
from app.shared.errors import (
    BusinessRuleViolation,
    NotFoundError,
    ServiceUnavailableError,
)


class DiscordAccess(Protocol):
    """`AttendanceConnectionService`가 구현한다."""

    def discord_for_use(self) -> DiscordDirectory | None: ...


class DiscordToolsDirectory(RosterDirectory, Protocol): ...


@dataclass(frozen=True, slots=True)
class GuildMember:
    id: str
    name: str
    username: str
    student_id: uuid.UUID | None
    student_name: str | None


class AttendanceDiscordService:
    def __init__(
        self,
        *,
        directory: DiscordToolsDirectory,
        settings: AttendanceSettingsRepository,
        access: DiscordAccess,
    ) -> None:
        self._directory = directory
        self._settings = settings
        self._access = access

    async def members(self, cohort_id: uuid.UUID) -> list[GuildMember]:
        guild_id = await self._guild_id(cohort_id)
        discord = self._access.discord_for_use()
        if discord is None:
            return []
        try:
            if await discord.guild_name(guild_id) is None:
                raise BusinessRuleViolation(
                    "봇이 기수 디스코드 서버에 들어가 있지 않습니다.",
                    code="discord_bot_not_in_guild",
                )
            members = await discord.guild_members(guild_id)
        except MessagingError as e:
            raise ServiceUnavailableError(
                "Discord에서 서버 멤버를 가져오지 못했습니다. 잠시 후 다시 시도해 주세요.",
                code="discord_unavailable",
            ) from e
        linked = {
            s.link.discord_user_id: s
            for s in await self._directory.roster(cohort_id)
            if s.link.discord_user_id
        }
        return sorted(
            (
                GuildMember(
                    id=m.id,
                    name=m.name,
                    username=m.real_name,
                    student_id=linked[m.id].student_id if m.id in linked else None,
                    student_name=linked[m.id].name if m.id in linked else None,
                )
                for m in members
            ),
            key=lambda m: (m.name, m.id),
        )

    async def _guild_id(self, cohort_id: uuid.UUID) -> str:
        cohort = await self._directory.cohort(cohort_id)
        if cohort is None:
            raise NotFoundError("기수를 찾을 수 없습니다.", code="cohort_not_found")
        if not cohort.discord_guild_id:
            raise BusinessRuleViolation(
                "기수에 디스코드 서버가 연결되지 않았습니다.", code="discord_guild_not_linked"
            )
        return cohort.discord_guild_id


def dm_failed(reason: str) -> Exception:
    if reason == "dm_blocked":
        return BusinessRuleViolation(
            "디스코드 DM을 받을 수 없는 계정입니다. 봇과 같은 서버에 있고 "
            "서버 멤버의 DM을 허용했는지 확인해 주세요.",
            code="discord_dm_blocked",
        )
    if reason == "unknown_user":
        return BusinessRuleViolation(
            "디스코드 ID에 해당하는 사용자가 없습니다.", code="discord_unknown_user"
        )
    return ServiceUnavailableError(
        "Discord로 DM을 보내지 못했습니다. 잠시 후 다시 시도해 주세요.",
        code="discord_unavailable",
    )
