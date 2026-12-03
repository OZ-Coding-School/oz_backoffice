"""디스코드 서버 조회·연결·해제·봇 점검 (decisions G4·G9, 계획 DB-3, 원본 GuildService).

- 서버 정보는 Discord에서 읽어 5분 캐시한다(`refresh`면 새로 읽음). 연결 정보는 DB가 기준이다.
- 권한(G9): 기수 서버는 `discord.guild.*`의 담당 범위, 수료생·취업지원 서버와 미연결 서버는
  데이터 범위 전체인 직위만 본다·바꾼다.
- 연결: 기수 서버는 `cohorts.discord_guild_id`(학사 서비스로 바꿔 감사 로그도 학사 규칙대로),
  수료생·취업지원 서버는 `discord_guilds`. 해제는 서버 대상 봇 작업이 있으면 409.
"""

import logging
import uuid
from collections.abc import Awaitable
from dataclasses import dataclass
from typing import Protocol
from urllib.parse import urlencode

from app.contexts.access.application.permissions import (
    PermissionChecker,
    PermissionScope,
    PermissionTarget,
)
from app.contexts.audit.application.recorder import AuditRecorder
from app.contexts.discord.domain.enums import DiscordGuildType
from app.contexts.discord.domain.guilds import (
    BASECAMP_ROLE,
    BOT_REQUIRED_PERMISSIONS,
    NICKNAME_CHANGE_REQUIRED_ROLE,
    ConnectedGuild,
    ConnectedGuildRepository,
    DiscordCallError,
    DiscordGuildGateway,
    GuildCache,
    GuildInfo,
    cohort_role_name,
)
from app.core.uow import UnitOfWork
from app.shared.errors import (
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    ServiceUnavailableError,
)

logger = logging.getLogger(__name__)

READ = "discord.guild.read"
MANAGE = "discord.guild.manage"
OAUTH_AUTHORIZE_URL = "https://discord.com/oauth2/authorize"


@dataclass(frozen=True, slots=True)
class GuildCohort:
    id: uuid.UUID
    bootcamp_id: uuid.UUID
    bootcamp_name: str
    bootcamp_code: str
    cohort_number: int
    discord_guild_id: str | None


class CohortGuildLinks(Protocol):
    """기수 서버 연결 (`cohorts.discord_guild_id`, composition이 학사 서비스로 구현)."""

    async def by_guild_ids(self, guild_ids: list[str]) -> dict[str, GuildCohort]: ...
    async def get(self, cohort_id: uuid.UUID) -> GuildCohort | None: ...
    async def set_guild(
        self, cohort_id: uuid.UUID, guild_id: str | None, *, actor_id: uuid.UUID
    ) -> None: ...


@dataclass(frozen=True, slots=True)
class BotInvite:
    url: str
    permissions: list[str]


@dataclass(frozen=True, slots=True)
class GuildView:
    guild: GuildInfo
    guild_type: DiscordGuildType | None  # 미연결이면 None
    cohort: GuildCohort | None


@dataclass(frozen=True, slots=True)
class PermissionCheck:
    permission: str
    granted: bool


@dataclass(frozen=True, slots=True)
class RoleOrderCheck:
    role_name: str
    exists: bool
    below_bot: bool | None  # 역할이 없으면 None (봇이 만들 수 있음)


@dataclass(frozen=True, slots=True)
class ChannelCheck:
    channel_name: str
    exists: bool


@dataclass(frozen=True, slots=True)
class BotHealth:
    guild_id: str
    healthy: bool
    permissions: list[PermissionCheck]
    bot_top_role: str | None
    role_checks: list[RoleOrderCheck]
    channel_checks: list[ChannelCheck]


@dataclass(frozen=True, slots=True)
class _Connection:
    guild_type: DiscordGuildType | None
    cohort: GuildCohort | None = None
    record: ConnectedGuild | None = None


def _not_found() -> NotFoundError:
    return NotFoundError("봇이 참여한 서버가 아니거나 없는 서버입니다.", code="guild_not_found")


def _unavailable(e: DiscordCallError) -> ServiceUnavailableError:
    logger.warning("Discord API 호출 실패 - status=%s", e.status)
    return ServiceUnavailableError("Discord API 호출에 실패했습니다.", code="discord_api_error")


def require_gateway(gateway: DiscordGuildGateway | None) -> DiscordGuildGateway:
    if gateway is None:
        raise ServiceUnavailableError(
            "Discord 봇 토큰이 설정되지 않았습니다.", code="discord_not_configured"
        )
    return gateway


async def discord_read[T](call: Awaitable[T]) -> T:
    """조회: 봇이 없거나 없는 서버(403·404)는 404 `guild_not_found`, 그 밖은 503."""
    try:
        return await call
    except DiscordCallError as e:
        if e.status in (403, 404):
            raise _not_found() from e
        raise _unavailable(e) from e


class GuildService:
    def __init__(
        self,
        *,
        discord: DiscordGuildGateway | None,
        cache: GuildCache,
        guilds: ConnectedGuildRepository,
        cohorts: CohortGuildLinks,
        permissions: PermissionChecker,
        audit: AuditRecorder,
        uow: UnitOfWork,
    ) -> None:
        self._discord_gateway = discord
        self._cache = cache
        self._guilds = guilds
        self._cohorts = cohorts
        self._permissions = permissions
        self._audit = audit
        self._uow = uow

    @property
    def gateway(self) -> DiscordGuildGateway | None:
        return self._discord_gateway

    # ------------------------------------------------------------------ 조회
    async def bot_guilds(self) -> list[GuildInfo]:
        """봇이 들어간 서버 (서버 목록과 같은 5분 캐시, 권한 검사 없음 — 대시보드용)."""
        return await self._bot_guilds(refresh=False)

    async def bot_invite(self) -> BotInvite:
        """봇 초대 링크. 서버 고르기와 서버 관리 권한 확인은 Discord가 한다."""
        application_id = await self._read(self._discord.application_id())
        bits = 0
        for bit in BOT_REQUIRED_PERMISSIONS.values():
            bits |= bit
        query = urlencode({"client_id": application_id, "permissions": bits, "scope": "bot"})
        return BotInvite(
            url=f"{OAUTH_AUTHORIZE_URL}?{query}", permissions=list(BOT_REQUIRED_PERMISSIONS)
        )

    async def list_guilds(
        self,
        user_id: uuid.UUID,
        *,
        linked: bool | None = None,
        guild_type: DiscordGuildType | None = None,
        refresh: bool = False,
    ) -> list[GuildView]:
        """봇이 들어간 서버 중 볼 수 있는 것 (이름순)."""
        guilds = await self._bot_guilds(refresh=refresh)
        connections = await self._connections([g.id for g in guilds])
        scope = await self._permissions.scope_of(user_id, READ)
        items: list[GuildView] = []
        for guild in sorted(guilds, key=lambda g: g.name):
            connection = connections.get(guild.id, _Connection(None))
            if linked is not None and (connection.guild_type is not None) != linked:
                continue
            if guild_type is not None and connection.guild_type != guild_type:
                continue
            if _visible(scope, connection):
                items.append(GuildView(guild, connection.guild_type, connection.cohort))
        return items

    async def get_guild(
        self, user_id: uuid.UUID, guild_id: str, *, refresh: bool = False
    ) -> GuildView:
        connection = await self._connection(guild_id)
        await self._require(user_id, READ, connection)
        guild = await self._cached_guild(guild_id, refresh=refresh)
        if guild is None:
            raise _not_found()
        return GuildView(guild, connection.guild_type, connection.cohort)

    async def require_access(
        self, user_id: uuid.UUID, guild_id: str, *, manage: bool = False
    ) -> None:
        """서버별 범위 확인 (G9): 기수 서버는 담당 범위, 그 밖은 전체 범위만."""
        await self._require(user_id, MANAGE if manage else READ, await self._connection(guild_id))

    async def bot_health(self, user_id: uuid.UUID, guild_id: str) -> BotHealth:
        """봇 권한(관리자)과 봇이 관리할 역할의 순서를 캐시 없이 점검한다."""
        connection = await self._connection(guild_id)
        await self._require(user_id, READ, connection)
        roles = await self._read(self._discord.roles(guild_id))
        bot_role_ids = set(await self._read(self._discord.bot_role_ids(guild_id)))
        by_id = {role.id: role for role in roles}
        bot_roles = [by_id[i] for i in bot_role_ids if i in by_id]
        everyone = by_id.get(guild_id)  # @everyone 역할 ID = 서버 ID
        bits = everyone.permissions if everyone else 0
        for role in bot_roles:
            bits |= role.permissions
        permissions = [
            PermissionCheck(name, bool(bits & bit))
            for name, bit in BOT_REQUIRED_PERMISSIONS.items()
        ]
        bot_top = max(bot_roles, key=lambda r: r.position, default=None)
        role_checks: list[RoleOrderCheck] = []
        for name in _managed_role_names(connection.cohort):
            managed = next((r for r in roles if r.name == name), None)
            below = (
                None
                if managed is None
                else bot_top is not None and managed.position < bot_top.position
            )
            role_checks.append(RoleOrderCheck(name, managed is not None, below))
        healthy = all(p.granted for p in permissions) and all(
            c.below_bot is not False for c in role_checks
        )
        return BotHealth(
            guild_id=guild_id,
            healthy=healthy,
            permissions=permissions,
            bot_top_role=bot_top.name if bot_top else None,
            role_checks=role_checks,
            channel_checks=await self._channel_checks(guild_id, connection.cohort),
        )

    # ------------------------------------------------------------------ 연결
    async def connect(
        self,
        user_id: uuid.UUID,
        guild_id: str,
        guild_type: DiscordGuildType,
        cohort_id: uuid.UUID | None,
    ) -> GuildView:
        cohort: GuildCohort | None = None
        if guild_type is DiscordGuildType.COHORT:
            if cohort_id is None:  # 요청 스키마가 막지만 서비스도 지킨다
                raise NotFoundError("기수를 찾을 수 없습니다.", code="cohort_not_found")
            await self._require_target(user_id, MANAGE, PermissionTarget.cohort(cohort_id))
            cohort = await self._cohorts.get(cohort_id)
            if cohort is None:
                raise NotFoundError("기수를 찾을 수 없습니다.", code="cohort_not_found")
        else:
            await self._require_target(user_id, MANAGE, PermissionTarget.global_())
        if (await self._connection(guild_id)).guild_type is not None:
            raise ConflictError("이미 연결된 서버입니다.", code="guild_already_connected")
        if cohort is not None and cohort.discord_guild_id is not None:
            raise ConflictError(
                "이미 서버가 연결된 기수입니다.", code="cohort_guild_already_linked"
            )
        # 봇이 들어간 서버인지 캐시가 아닌 최신 정보로 확인한다
        guild = await self._read(self._discord.guild(guild_id))
        if guild is None:
            raise _not_found()
        if cohort is not None:
            await self._cohorts.set_guild(cohort.id, guild_id, actor_id=user_id)
            cohort = await self._cohorts.get(cohort.id)
        else:
            record = ConnectedGuild(discord_guild_id=guild_id, guild_type=guild_type)
            async with self._uow:
                await self._guilds.add(record)
                await self._record(user_id, "discord.guild.connect", record)
        await self._cache.invalidate(guild_id)
        await self._cache.set_guild(guild)
        return GuildView(guild, guild_type, cohort)

    async def disconnect(self, user_id: uuid.UUID, guild_id: str) -> None:
        connection = await self._connection(guild_id)
        if connection.guild_type is None:
            raise NotFoundError("연결되지 않은 서버입니다.", code="guild_not_connected")
        await self._require(user_id, MANAGE, connection)
        if connection.cohort is not None:
            await self._cohorts.set_guild(connection.cohort.id, None, actor_id=user_id)
        elif connection.record is not None:
            if await self._guilds.has_tasks(connection.record):
                raise ConflictError(
                    "이 서버를 대상으로 하는 봇 작업이 있어 연결을 해제할 수 없습니다. "
                    "작업을 먼저 삭제하세요.",
                    code="guild_in_use",
                )
            async with self._uow:
                await self._guilds.delete(connection.record)
                await self._record(user_id, "discord.guild.disconnect", connection.record)
        await self._cache.invalidate(guild_id)

    # ------------------------------------------------------------------ 내부
    @property
    def _discord(self) -> DiscordGuildGateway:
        return require_gateway(self._discord_gateway)

    async def _read[T](self, call: Awaitable[T]) -> T:
        return await discord_read(call)

    async def _bot_guilds(self, *, refresh: bool) -> list[GuildInfo]:
        if not refresh and (cached := await self._cache.get_guilds()) is not None:
            return cached
        guilds = await self._read(self._discord.bot_guilds())
        await self._cache.set_guilds(guilds)
        return guilds

    async def _cached_guild(self, guild_id: str, *, refresh: bool) -> GuildInfo | None:
        if not refresh and (cached := await self._cache.get_guild(guild_id)) is not None:
            return cached
        guild = await self._read(self._discord.guild(guild_id))
        if guild is not None:
            await self._cache.set_guild(guild)
        return guild

    async def _connections(self, guild_ids: list[str]) -> dict[str, _Connection]:
        cohorts = await self._cohorts.by_guild_ids(guild_ids)
        result = {gid: _Connection(DiscordGuildType.COHORT, cohort=c) for gid, c in cohorts.items()}
        for record in await self._guilds.list_by_discord_ids(guild_ids):
            result.setdefault(
                record.discord_guild_id, _Connection(record.guild_type, record=record)
            )
        return result

    async def _connection(self, guild_id: str) -> _Connection:
        return (await self._connections([guild_id])).get(guild_id, _Connection(None))

    async def _require(self, user_id: uuid.UUID, code: str, connection: _Connection) -> None:
        target = (
            PermissionTarget.cohort(connection.cohort.id)
            if connection.cohort is not None
            else PermissionTarget.global_()
        )
        await self._require_target(user_id, code, target)

    async def _require_target(
        self, user_id: uuid.UUID, code: str, target: PermissionTarget
    ) -> None:
        if not await self._permissions.has(user_id, code, target):
            raise PermissionDeniedError("이 작업을 할 권한이 없습니다.", code="permission_denied")

    async def _channel_checks(
        self, guild_id: str, cohort: GuildCohort | None
    ) -> list[ChannelCheck]:
        """연결 기수의 켜진 작업이 결과를 남길 채널이 있는지 (없으면 봇이 만든다)."""
        if cohort is None:
            return []
        names = await self._guilds.result_channel_names(cohort.id)
        if not names:
            return []
        existing = {c.name for c in await self._read(self._discord.channels(guild_id))}
        return [ChannelCheck(name, name in existing) for name in names]

    async def _record(self, actor_id: uuid.UUID, action: str, record: ConnectedGuild) -> None:
        state = {"discord_guild_id": record.discord_guild_id, "guild_type": str(record.guild_type)}
        connect = action.endswith("connect") and not action.endswith("disconnect")
        await self._audit.record(
            actor_user_id=actor_id,
            action=action,
            target_type="discord_guild",
            target_id=record.id,
            before=None if connect else state,
            after=state if connect else None,
        )


def _visible(scope: PermissionScope, connection: _Connection) -> bool:
    if scope.is_global:
        return True
    cohort = connection.cohort
    return cohort is not None and (
        cohort.id in scope.cohort_ids or cohort.bootcamp_id in scope.bootcamp_ids
    )


def _managed_role_names(cohort: GuildCohort | None) -> list[str]:
    if cohort is None:
        return []
    return [
        cohort_role_name(cohort.bootcamp_code, cohort.cohort_number),
        BASECAMP_ROLE,
        NICKNAME_CHANGE_REQUIRED_ROLE,
    ]
