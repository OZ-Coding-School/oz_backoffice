"""수강생 디스코드 연결 도구 (decisions T10·T31, 계획 AT-4b).

- 기수 디스코드 서버 멤버: 수강생 패널에서 Discord ID를 고를 때 쓴다.
  이미 연결된 수강생을 함께 준다.
- 시험 DM: **요청한 운영진 본인의 Discord ID로만** 보낸다. 문구는 고른 고정 문구(T62 ⑥)에
  그 기수 설정 기준 예시 값과 고른 수강생 이름(없으면 운영진 이름)을 넣고 앞에 `[시험]`을 붙인다.
- Discord가 console이면 멤버는 빈 목록이고, 시험 DM은 보내지 않고 `sent=False`로 문구만 돌려준다.
"""

import uuid
from dataclasses import dataclass
from datetime import date
from typing import Protocol

from app.contexts.attendance.application.roster import RosterDirectory
from app.contexts.attendance.application.settings_service import AlertStaffMember
from app.contexts.attendance.domain.enums import DmTemplate
from app.contexts.attendance.domain.messaging import DiscordDirectory, MessagingError
from app.contexts.attendance.domain.repositories import AttendanceSettingsRepository
from app.contexts.attendance.domain.schedule import DaySchedule
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.attendance.domain.student_dm import render, sample_values
from app.shared.errors import (
    BusinessRuleViolation,
    NotFoundError,
    ServiceUnavailableError,
)

TEST_PREFIX = "[시험] "


class DiscordAccess(Protocol):
    """`AttendanceConnectionService`가 구현한다."""

    def discord_for_use(self) -> DiscordDirectory | None: ...


class StaffLookup(Protocol):
    async def staff_member(self, user_id: uuid.UUID) -> AlertStaffMember | None: ...


class DiscordToolsDirectory(RosterDirectory, StaffLookup, Protocol): ...


@dataclass(frozen=True, slots=True)
class GuildMember:
    id: str
    name: str
    username: str
    student_id: uuid.UUID | None
    student_name: str | None


@dataclass(frozen=True, slots=True)
class TestMessage:
    sent: bool
    content: str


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

    async def send_test(
        self,
        cohort_id: uuid.UUID,
        *,
        template: DmTemplate,
        student_id: uuid.UUID | None,
        actor_id: uuid.UUID,
        today: date,
    ) -> TestMessage:
        if await self._directory.cohort(cohort_id) is None:
            raise NotFoundError("기수를 찾을 수 없습니다.", code="cohort_not_found")
        staff = await self._directory.staff_member(actor_id)
        if staff is None or not staff.discord_user_id:
            raise BusinessRuleViolation(
                "내 디스코드 ID가 없습니다. 직원 정보에 디스코드 ID를 먼저 넣어 주세요.",
                code="staff_discord_id_missing",
            )
        name = staff.name
        if student_id is not None:
            students = {s.student_id: s for s in await self._directory.roster(cohort_id)}
            if student_id not in students:
                raise NotFoundError("수강생을 찾을 수 없습니다.", code="student_not_found")
            name = students[student_id].name
        settings = await self._settings.get_by_cohort(cohort_id) or AttendanceSettings(
            cohort_id=cohort_id
        )
        values = sample_values(template, DaySchedule.of(settings, today))
        content = TEST_PREFIX + render(template, {**values, "이름": name})
        discord = self._access.discord_for_use()
        if discord is None:
            return TestMessage(sent=False, content=content)
        try:
            await discord.send_direct_message(staff.discord_user_id, content)
        except MessagingError as e:
            raise _dm_failed(e.reason) from e
        return TestMessage(sent=True, content=content)

    async def _guild_id(self, cohort_id: uuid.UUID) -> str:
        cohort = await self._directory.cohort(cohort_id)
        if cohort is None:
            raise NotFoundError("기수를 찾을 수 없습니다.", code="cohort_not_found")
        if not cohort.discord_guild_id:
            raise BusinessRuleViolation(
                "기수에 디스코드 서버가 연결되지 않았습니다.", code="discord_guild_not_linked"
            )
        return cohort.discord_guild_id


def _dm_failed(reason: str) -> Exception:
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
