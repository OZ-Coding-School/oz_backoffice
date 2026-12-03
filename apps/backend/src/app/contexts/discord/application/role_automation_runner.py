"""기수 서버 역할부여 실행기 (decisions G15·G16·G21, 계획 DB-11a, 원본 봇 `role_automation/`).

실행 1건 = 기수 하나. 단계는 실행할 때 기수 일정으로 정한다(G14: 모집/베이스캠프 · 과정-기수).
명단 조회(FETCH_ROSTER) → 역할 변경(APPLY_ROLES) → '디코' 체크(UPDATE_AIRTABLE, 베이스캠프)
→ 닉네임 안내 DM(NOTIFY_DM, 정기 10시 회차·수동 옵션) → 결과 채널(RESULT_LOG).
- dry run은 명단 조회·대조만 하고 Discord·Airtable에 쓰지 않는다.
- 멈춘 실행을 이어서 하면 이전 시도에서 역할을 바꾼 멤버를 결과에 합치고,
  DM을 보낸 멤버·이미 보낸 결과 메시지는 건너뛴다.
- 역할 변경·DM은 5개씩 동시에, 하나 끝날 때마다 잠깐 쉰다(원본 간격, 429는 클라이언트가 기다림).
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any

from app.contexts.discord.application.execution_worker import RunInput
from app.contexts.discord.application.reservation_runner import (
    MESSAGE_CHANNEL_TYPES,
    channel_name_key,
)
from app.contexts.discord.domain.enums import ExecutionFailureReason
from app.contexts.discord.domain.guilds import (
    NICKNAME_CHANGE_REQUIRED_ROLE,
    DiscordCallError,
    DiscordGuildGateway,
    GuildChannel,
    GuildMember,
    GuildRole,
)
from app.contexts.discord.domain.permissions import (
    CHANNEL_TYPE_VALUES,
    PERMISSION_BITS,
    ChannelType,
)
from app.contexts.discord.domain.role_automation import (
    DM_SENT,
    GRANTED,
    LOG_MESSAGE_ID,
    PHASE_LABELS,
    STAGE_APPLY_ROLES,
    STAGE_FETCH_ROSTER,
    STAGE_NOTIFY_DM,
    STAGE_RESULT_LOG,
    STAGE_UPDATE_AIRTABLE,
    MemberGateway,
    MemberRef,
    RoleRoster,
    RoleUpdateResult,
    RosterUnavailableError,
    build_log_message,
    classify_members,
    find_role,
    grant_failure_reason,
    grant_role_name,
    is_non_target,
    merge_previous_granted,
    nickname_message,
    record_ids,
    split_message,
)
from app.contexts.discord.domain.run import Checkpoint, ProgressReporter, RunnerError
from app.contexts.discord.domain.schedule import RolePhase, role_phase
from app.shared.time import KST

logger = logging.getLogger(__name__)

CONCURRENCY = 5
ROLE_GAP_SECONDS = 0.2
DM_GAP_SECONDS = 0.3
AUDIT_REASON = "[admin] 역할부여 자동화"
_VIEW = PERMISSION_BITS["VIEW_CHANNEL"]
_SEND = PERMISSION_BITS["SEND_MESSAGES"]

Sleep = Callable[[float], Awaitable[None]]


class RoleAutomationRunner:
    def __init__(
        self,
        discord: DiscordGuildGateway,
        members: MemberGateway,
        roster: RoleRoster,
        *,
        now: Callable[[], datetime],
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        self._discord = discord
        self._members = members
        self._roster = roster
        self._now = now
        self._sleep = sleep
        self._semaphore = asyncio.Semaphore(CONCURRENCY)

    @property
    def discord(self) -> DiscordGuildGateway:
        return self._discord

    @property
    def member_gateway(self) -> MemberGateway:
        return self._members

    @property
    def roster(self) -> RoleRoster:
        return self._roster

    async def __call__(self, run: RunInput, checkpoint: Checkpoint) -> dict[str, Any]:
        cohort = run.cohort
        if cohort is None:
            raise RunnerError("대상 기수를 찾을 수 없습니다.")
        phase = role_phase(cohort.schedule, self._now().astimezone(KST).date())
        if phase is None:
            return {"skipped": "out_of_period"}
        if phase is RolePhase.BASECAMP and not cohort.crm_base_id:
            raise RunnerError(
                f"{cohort.bootcamp_code} 과정에 CRM 모집 Base ID가 없습니다.",
                reason=ExecutionFailureReason.CRM_BASE_ID_MISSING,
            )
        guild_id = cohort.discord_guild_id
        if guild_id is None:
            raise RunnerError(
                f"{cohort.label} 기수에 연결된 디스코드 서버가 없습니다.",
                reason=ExecutionFailureReason.GUILD_NOT_LINKED,
            )
        guild = await self._discord.guild(guild_id)
        if guild is None:
            raise RunnerError(
                f"{cohort.label} 기수에 연결된 서버({guild_id})에 봇이 들어가 있지 않습니다.",
                reason=ExecutionFailureReason.BOT_NOT_IN_GUILD,
            )

        dry_run = run.execution.dry_run
        target = run.target
        channel_id = target.target_channel_id if target else None
        channel_name = run.task.result_channel_name
        disabled = target.result_disabled if target else False
        log_to_channel = not dry_run and not disabled and bool(channel_id or channel_name)
        update = _GuildUpdate(
            self,
            run,
            phase,
            guild_id,
            owner_id=guild.owner_id,
            notify=run.execution.notify_nickname and not dry_run,
            checkpoint=checkpoint,
        )
        try:
            result = await update.run()
        except Exception as e:
            if log_to_channel:
                await self.send_log(
                    guild_id,
                    f"{cohort.label} {PHASE_LABELS[phase]} 역할부여 중 예외가 발생해 작업이 "
                    f"중단되었습니다.\n- 에러: `{e!r}`",
                    channel_id=channel_id,
                    channel_name=channel_name,
                )
            raise
        if log_to_channel and result.target_count:
            message = build_log_message(
                cohort.label, phase, update.role_name, result, self._now().astimezone(KST)
            )
            await self._send_log_once(guild_id, message, checkpoint, channel_id, channel_name)
        return {
            "phase": phase.value,
            "guild_id": guild_id,
            "grant_role": update.role_name,
            "dry_run": dry_run,
            **result.summary(),
        }

    # ------------------------------------------------------------------ 동시 실행
    async def gather(
        self,
        items: list[Any],
        call: Callable[[Any], Awaitable[None]],
        progress: ProgressReporter | None,
        *,
        gap: float,
        total: int | None = None,
        start: int = 0,
    ) -> list[BaseException | None]:
        """5개씩 동시에 부르고 끝날 때마다 진행을 보고한다. 항목별 예외(없으면 None)."""
        done = start
        lock = asyncio.Lock()

        async def one(item: Any) -> BaseException | None:
            nonlocal done
            async with self._semaphore:
                try:
                    await call(item)
                    error: BaseException | None = None
                except Exception as e:
                    error = e
                await self._sleep(gap)
            async with lock:
                done += 1
                if progress is not None:
                    await progress.advance(done, total)
            return error

        return list(await asyncio.gather(*(one(item) for item in items)))

    # ------------------------------------------------------------------ 결과 채널
    async def _send_log_once(
        self,
        guild_id: str,
        message: str,
        checkpoint: Checkpoint,
        channel_id: str | None,
        channel_name: str | None,
    ) -> None:
        await checkpoint.progress.stage(STAGE_RESULT_LOG)
        if await checkpoint.get(LOG_MESSAGE_ID) is not None:
            logger.info("결과 채널 메시지는 이전 시도에서 보냈습니다 - 서버 %s", guild_id)
            return
        sent = await self.send_log(
            guild_id, message, channel_id=channel_id, channel_name=channel_name
        )
        if sent:
            await checkpoint.set(LOG_MESSAGE_ID, sent[0])

    async def send_log(
        self,
        guild_id: str,
        message: str,
        *,
        channel_id: str | None,
        channel_name: str | None,
    ) -> list[str]:
        """결과 채널에 남긴다. 직접 고른 채널이면 그 채널만(없으면 건너뜀), 아니면 이름으로 찾고
        없으면 일반 멤버에게 보이지 않는 채널로 만든다. 실패는 기록만 한다(역할 변경은 유지)."""
        try:
            channel = await self._log_channel(guild_id, channel_id, channel_name)
        except DiscordCallError as e:
            logger.warning("서버 %s 결과 채널을 준비하지 못했습니다 - %s", guild_id, e.status)
            return []
        if channel is None:
            return []
        sent: list[str] = []
        try:
            for chunk in split_message(message):
                sent.append(
                    await self._discord.send_message(channel.id, chunk, role_ids=[], user_ids=[])
                )
        except DiscordCallError as e:
            logger.warning("서버 %s 결과 채널 전송 실패 - %s", guild_id, e.status)
        return sent

    async def _log_channel(
        self, guild_id: str, channel_id: str | None, channel_name: str | None
    ) -> GuildChannel | None:
        texts = [
            c for c in await self._discord.channels(guild_id) if c.type in MESSAGE_CHANNEL_TYPES
        ]
        if channel_id is not None:
            found = next((c for c in texts if c.id == channel_id), None)
            if found is None:
                logger.warning(
                    "서버 %s에 결과 채널(%s)이 없어 남기지 않았습니다.", guild_id, channel_id
                )
            return found
        if not channel_name:
            return None
        key = channel_name_key(channel_name)
        found = next((c for c in texts if channel_name_key(c.name) == key), None)
        if found is not None:
            return found
        logger.info("서버 %s에 %s 채널이 없어 만듭니다.", guild_id, channel_name)
        bot_id = await self._discord.bot_user_id()
        return await self._discord.create_channel(
            guild_id,
            {
                "name": channel_name,
                "type": CHANNEL_TYPE_VALUES[ChannelType.TEXT],
                # 수강생 이름이 들어가므로 일반 멤버에게 보이지 않게 (관리자는 권한으로 본다)
                "permission_overwrites": [
                    {"id": guild_id, "type": 0, "allow": "0", "deny": str(_VIEW)},
                    {"id": bot_id, "type": 1, "allow": str(_VIEW | _SEND), "deny": "0"},
                ],
            },
            reason=f"{AUDIT_REASON} 결과 채널 생성",
        )


class _GuildUpdate:
    """서버 하나의 역할 변경 (원본 run_guild_role_update)."""

    def __init__(
        self,
        runner: RoleAutomationRunner,
        run: RunInput,
        phase: RolePhase,
        guild_id: str,
        *,
        owner_id: str | None,
        notify: bool,
        checkpoint: Checkpoint,
    ) -> None:
        cohort = run.cohort
        if cohort is None:  # __call__이 먼저 검사한다
            raise RunnerError("대상 기수를 찾을 수 없습니다.")
        self._r = runner
        self._cohort = cohort
        self._phase = phase
        self._guild_id = guild_id
        self._owner_id = owner_id
        self._notify = notify
        self._dry_run = run.execution.dry_run
        self._checkpoint = checkpoint
        self.role_name = grant_role_name(phase, cohort.bootcamp_code, cohort.cohort_number)
        self._roles: list[GuildRole] = []
        self._bot_top: int | None = None

    async def run(self) -> RoleUpdateResult:
        checkpoint = self._checkpoint
        await checkpoint.progress.stage(STAGE_FETCH_ROSTER)
        result = RoleUpdateResult()
        discord = self._r.discord
        self._roles = await discord.roles(self._guild_id)
        grant_role = (
            find_role(self._roles, self.role_name)
            if self._dry_run
            else await self._role(self.role_name)
        )
        by_id = {r.id: r for r in self._roles}
        everyone = await self._r.member_gateway.members(self._guild_id)
        members = [
            m
            for m in everyone
            if not is_non_target(m, by_id, guild_id=self._guild_id, owner_id=self._owner_id)
            and (grant_role is None or grant_role.id not in m.role_ids)
        ]
        result.target_count = len(members)
        cohort = self._cohort
        parsed, invalid = classify_members(
            members, cohort.bootcamp_code, cohort.cohort_number, result
        )
        result.invalid_nickname = [MemberRef.of(m) for m in invalid]
        previous: dict[str, str] = {}
        if not self._dry_run:
            previous = merge_previous_granted(
                result, await checkpoint.members(GRANTED), {m.id for m in members}
            )
        students = await self._students() if parsed or previous else {}
        matched = [(m, name) for m, name in parsed if name in students]
        result.matched += [m.name for m, _ in matched]
        result.unmatched = [MemberRef.of(m) for m, name in parsed if name not in students]

        if self._dry_run or grant_role is None or not members:
            if previous:
                await self._update_airtable(record_ids(previous.values(), students), result)
            return result

        nickname_role = await self._role(NICKNAME_CHANGE_REQUIRED_ROLE)
        await checkpoint.progress.stage(STAGE_APPLY_ROLES, total=len(matched))
        await self._add_nickname_role(invalid, nickname_role)
        granted = await self._grant(matched, grant_role, nickname_role, result)
        await self._update_airtable(record_ids([*previous.values(), *granted], students), result)
        if self._notify and invalid:
            await self._notify_members(invalid, result)
        return result

    async def _role(self, name: str) -> GuildRole:
        role = find_role(self._roles, name)
        if role is None:
            logger.info("서버 %s에 %s 역할이 없어 만듭니다.", self._guild_id, name)
            role = await self._r.discord.create_role(
                self._guild_id, {"name": name}, reason=f"{AUDIT_REASON} 역할 생성"
            )
            self._roles.append(role)
        return role

    async def _students(self) -> dict[str, list[str]]:
        roster = self._r.roster
        try:
            if self._phase is RolePhase.BASECAMP:
                crm_base_id = self._cohort.crm_base_id or ""
                return await roster.basecamp_students(crm_base_id, self._cohort.cohort_number)
            return await roster.course_students(self._cohort.id)
        except RosterUnavailableError as e:
            raise RunnerError(
                f"명단을 가져오지 못했습니다: {e}", reason=ExecutionFailureReason.AIRTABLE_API_ERROR
            ) from e

    async def _add_nickname_role(self, members: list[GuildMember], role: GuildRole) -> None:
        """닉네임 규칙 미준수 멤버에게 별명 수정 요청 역할 (실패는 무시)."""
        gateway = self._r.member_gateway

        async def add(member: GuildMember) -> None:
            await gateway.add_member_role(self._guild_id, member.id, role.id, reason=AUDIT_REASON)

        pending = [m for m in members if role.id not in m.role_ids]
        await self._r.gather(pending, add, None, gap=ROLE_GAP_SECONDS)

    async def _grant(
        self,
        matched: list[tuple[GuildMember, str]],
        grant_role: GuildRole,
        nickname_role: GuildRole,
        result: RoleUpdateResult,
    ) -> list[str]:
        gateway = self._r.member_gateway
        checkpoint = self._checkpoint

        async def grant(member: GuildMember) -> None:
            await gateway.add_member_role(
                self._guild_id, member.id, grant_role.id, reason=AUDIT_REASON
            )
            if nickname_role.id in member.role_ids:
                await gateway.remove_member_role(
                    self._guild_id, member.id, nickname_role.id, reason=AUDIT_REASON
                )
            await checkpoint.add(GRANTED, member.id, member.name)

        targets = [m for m, _ in matched]
        errors = await self._r.gather(
            targets, grant, checkpoint.progress, gap=ROLE_GAP_SECONDS, total=len(targets)
        )
        granted: list[str] = []
        for member, error in zip(targets, errors, strict=True):
            if error is None:
                granted.append(member.name)
                continue
            if not isinstance(error, DiscordCallError):
                logger.warning("멤버 %s 역할 변경 실패: %r", member.id, error)
            reason = await self._failure_reason(error, grant_role)
            result.grant_failed.append(MemberRef.of(member, reason))
        result.granted += granted
        return granted

    async def _failure_reason(self, error: BaseException, role: GuildRole) -> str:
        if not isinstance(error, DiscordCallError):
            return grant_failure_reason(None, None, bot_top_position=None, role_position=0)
        if error.status == 403 and self._bot_top is None:
            self._bot_top = await self._bot_top_position()
        return grant_failure_reason(
            error.status, error.code, bot_top_position=self._bot_top, role_position=role.position
        )

    async def _bot_top_position(self) -> int | None:
        try:
            ids = set(await self._r.discord.bot_role_ids(self._guild_id))
        except DiscordCallError:
            return None
        positions = [r.position for r in self._roles if r.id in ids]
        return max(positions) if positions else 0

    async def _update_airtable(self, ids: list[str], result: RoleUpdateResult) -> None:
        """베이스캠프만: 역할을 받은 대상자의 '디코' 체크 (실패해도 실행은 성공)."""
        if not ids or self._phase is not RolePhase.BASECAMP:
            return
        await self._checkpoint.progress.stage(STAGE_UPDATE_AIRTABLE, total=len(ids))
        try:
            await self._r.roster.mark_discord_joined(self._cohort.crm_base_id or "", ids)
            result.airtable_updated = len(ids)
        except Exception:
            logger.exception("%s 최종선발 '디코' 체크 실패", self._cohort.label)
            result.airtable_failed = len(ids)

    async def _notify_members(self, members: list[GuildMember], result: RoleUpdateResult) -> None:
        """닉네임 안내 DM — 이전 시도에서 보낸 멤버는 건너뛰고 보낸 수에 넣는다."""
        checkpoint = self._checkpoint
        already = set(await checkpoint.members(DM_SENT))
        pending = [m for m in members if m.id not in already]
        await checkpoint.progress.stage(STAGE_NOTIFY_DM, total=len(members))
        message = nickname_message(self._cohort.bootcamp_code, self._cohort.cohort_number)
        gateway = self._r.member_gateway

        async def send(member: GuildMember) -> None:
            await gateway.send_direct_message(member.id, message)
            await checkpoint.add(DM_SENT, member.id)

        errors = await self._r.gather(
            pending,
            send,
            checkpoint.progress,
            gap=DM_GAP_SECONDS,
            total=len(members),
            start=len(members) - len(pending),
        )
        result.dm_failed = [
            MemberRef.of(m) for m, e in zip(pending, errors, strict=True) if e is not None
        ]
        result.dm_sent = len(members) - len(result.dm_failed)
