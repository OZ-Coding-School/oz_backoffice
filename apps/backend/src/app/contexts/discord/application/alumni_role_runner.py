"""수료생 서버 역할부여 실행기 (decisions G11·G22, 계획 DB-11b).

원본 봇 `alumni_role_automation.py`를 옮겼다.

실행 1건 = 수료생 서버 하나. 명단 조회(FETCH_ROSTER, 우리 수강생 명단) → 역할 변경(APPLY_ROLES)
→ 닉네임 안내 DM(NOTIFY_DM) → 결과 채널(RESULT_LOG). 결과에는 대시보드 수료생 현황용 역할별·
과정별 인원(role_counts·course_counts, 실행 후 예상 상태)을 함께 남긴다.
dry run·이어서 실행·5개씩 동시 실행은 기수 서버 역할부여와 같다.
"""

import asyncio
import logging
from collections.abc import Callable
from datetime import datetime
from typing import Any

from app.contexts.discord.application.execution_worker import RunInput
from app.contexts.discord.application.role_writer import AUDIT_REASON, GuildWriter, Sleep
from app.contexts.discord.domain.alumni_roles import (
    GRADUATE_ROLE,
    NICKNAME_NOTIFICATION_MESSAGE,
    NON_TARGET_ROLES,
    Graduate,
    GraduateRoster,
    build_log_message,
    count_alumni_roles,
    graduates_by_nickname,
    role_changes,
)
from app.contexts.discord.domain.enums import ExecutionFailureReason
from app.contexts.discord.domain.guilds import (
    DiscordCallError,
    DiscordGuildGateway,
    GuildMember,
    GuildRole,
)
from app.contexts.discord.domain.role_automation import (
    DM_SENT,
    GRANTED,
    NICKNAME_REGEX,
    STAGE_APPLY_ROLES,
    STAGE_FETCH_ROSTER,
    STAGE_NOTIFY_DM,
    MemberGateway,
    MemberRef,
    RoleUpdateResult,
    grant_failure_reason,
    is_non_target,
    merge_previous_granted,
)
from app.contexts.discord.domain.run import Checkpoint, RunnerError
from app.shared.time import KST

logger = logging.getLogger(__name__)

ROLE_GAP_SECONDS = 0.2
DM_GAP_SECONDS = 0.3

# (멤버, 붙일 역할 이름, 뗄 역할 ID)
Plan = tuple[GuildMember, list[str], list[str]]


class AlumniRoleAutomationRunner:
    def __init__(
        self,
        discord: DiscordGuildGateway,
        members: MemberGateway,
        roster: GraduateRoster,
        *,
        now: Callable[[], datetime],
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        self._discord = discord
        self._members = members
        self._roster = roster
        self._now = now
        self._writer = GuildWriter(discord, sleep=sleep)

    async def __call__(self, run: RunInput, checkpoint: Checkpoint) -> dict[str, Any]:
        guild_id = run.guild_id
        if guild_id is None:
            raise RunnerError(
                "대상 수료생 서버를 찾을 수 없습니다.",
                reason=ExecutionFailureReason.GUILD_NOT_LINKED,
            )
        guild = await self._discord.guild(guild_id)
        if guild is None:
            raise RunnerError(
                f"대상 서버({guild_id})에 봇이 들어가 있지 않습니다.",
                reason=ExecutionFailureReason.BOT_NOT_IN_GUILD,
            )
        now = self._now().astimezone(KST)
        await checkpoint.progress.stage(STAGE_FETCH_ROSTER)
        graduates = graduates_by_nickname(await self._roster.graduates(), now.date())

        task = run.task
        dry_run = run.execution.dry_run
        channel_id, channel_name = task.guild_target_channel_id, task.result_channel_name
        log_to_channel = (
            not dry_run and not task.guild_result_disabled and bool(channel_id or channel_name)
        )
        update = _AlumniUpdate(
            self._discord,
            self._members,
            self._writer,
            guild_id,
            owner_id=guild.owner_id,
            dry_run=dry_run,
            notify=run.execution.notify_nickname and not dry_run,
            checkpoint=checkpoint,
        )
        try:
            result, counts = await update.run(graduates)
        except Exception as e:
            if log_to_channel:
                await self._writer.send_log(
                    guild_id,
                    "수료생 역할 업데이트 중 예외가 발생해 작업이 중단되었습니다."
                    f"\n- 에러: `{e!r}`",
                    channel_id=channel_id,
                    channel_name=channel_name,
                )
            raise
        if log_to_channel and result.target_count:
            await self._writer.send_log_once(
                guild_id, build_log_message(result, now), checkpoint, channel_id, channel_name
            )
        return {
            "guild_id": guild_id,
            "dry_run": dry_run,
            "roster_count": len(graduates),
            **result.summary(),
            **counts,
        }


class _AlumniUpdate:
    def __init__(
        self,
        discord: DiscordGuildGateway,
        members: MemberGateway,
        writer: GuildWriter,
        guild_id: str,
        *,
        owner_id: str | None,
        dry_run: bool,
        notify: bool,
        checkpoint: Checkpoint,
    ) -> None:
        self._discord = discord
        self._members = members
        self._writer = writer
        self._guild_id = guild_id
        self._owner_id = owner_id
        self._dry_run = dry_run
        self._notify = notify
        self._checkpoint = checkpoint
        self._roles: list[GuildRole] = []

    async def run(self, graduates: dict[str, Graduate]) -> tuple[RoleUpdateResult, dict[str, Any]]:
        result = RoleUpdateResult()
        self._roles = await self._discord.roles(self._guild_id)
        by_id = {r.id: r for r in self._roles}
        role_names: dict[str, set[str]] = {}  # 제외 대상을 뺀 멤버의 역할 이름 (실행 후 예상)
        plans: list[Plan] = []
        invalid: list[GuildMember] = []
        for member in await self._members.members(self._guild_id):
            if is_non_target(
                member,
                by_id,
                guild_id=self._guild_id,
                owner_id=self._owner_id,
                excluded_roles=NON_TARGET_ROLES,
            ):
                continue
            current = {rid: by_id[rid].name for rid in member.role_ids if rid in by_id}
            names = set(current.values())
            role_names[member.id] = names
            graduate = graduates.get(member.name)
            if graduate is None:
                if GRADUATE_ROLE in names:
                    continue  # 이미 수료생으로 처리된 멤버
                result.target_count += 1
                if NICKNAME_REGEX.fullmatch(member.name):
                    result.unmatched.append(MemberRef.of(member))
                else:
                    invalid.append(member)
                continue
            add, remove = role_changes(current, graduate)
            if add or remove:
                result.target_count += 1
                result.matched.append(member.name)
                plans.append((member, add, remove))
                role_names[member.id] = (names - {current[r] for r in remove}) | set(add)
        result.invalid_nickname = [MemberRef.of(m) for m in invalid]
        if not self._dry_run:
            previous = await self._checkpoint.members(GRANTED)
            merge_previous_granted(result, previous, {m.id for m, _, _ in plans})
            await self._checkpoint.progress.stage(STAGE_APPLY_ROLES, total=len(plans))
            await self._apply(plans, result)
            failed = {ref.user_id for ref in result.grant_failed}
            for member, _, _ in plans:  # 바꾸지 못한 멤버는 원래 역할로 센다
                if member.id in failed:
                    role_names[member.id] = {by_id[r].name for r in member.role_ids if r in by_id}
            if self._notify and invalid:
                await self._notify_members(invalid, result)
        return result, count_alumni_roles(role_names.values())

    async def _apply(self, plans: list[Plan], result: RoleUpdateResult) -> None:
        # 없는 역할은 동시에 바꾸기 전에 한 번씩만 만든다
        roles = {r.name: r for r in reversed(self._roles)}
        for name in dict.fromkeys(n for _, add, _ in plans for n in add):
            if name not in roles:
                logger.info("서버 %s에 %s 역할이 없어 만듭니다.", self._guild_id, name)
                roles[name] = await self._discord.create_role(
                    self._guild_id, {"name": name}, reason=f"{AUDIT_REASON} 역할 생성"
                )
                self._roles.append(roles[name])
        by_id = {r.id: r for r in self._roles}
        gateway, checkpoint = self._members, self._checkpoint

        async def change(plan: Plan) -> None:
            member, add, remove = plan
            for name in add:
                await gateway.add_member_role(
                    self._guild_id, member.id, roles[name].id, reason=AUDIT_REASON
                )
            for role_id in remove:
                await gateway.remove_member_role(
                    self._guild_id, member.id, role_id, reason=AUDIT_REASON
                )
            await checkpoint.add(GRANTED, member.id, member.name)

        errors = await self._writer.gather(
            plans, change, checkpoint.progress, gap=ROLE_GAP_SECONDS, total=len(plans)
        )
        bot_top: int | None = None
        for (member, add, remove), error in zip(plans, errors, strict=True):
            if error is None:
                result.granted.append(member.name)
                continue
            first = roles[add[0]] if add else by_id.get(remove[0])
            position = first.position if first else 0
            if isinstance(error, DiscordCallError):
                if error.status == 403 and bot_top is None:
                    bot_top = await self._bot_top_position()
                reason = grant_failure_reason(
                    error.status, error.code, bot_top_position=bot_top, role_position=position
                )
            else:
                logger.warning("멤버 %s 역할 변경 실패: %r", member.id, error)
                reason = grant_failure_reason(
                    None, None, bot_top_position=None, role_position=position
                )
            result.grant_failed.append(MemberRef.of(member, reason))

    async def _bot_top_position(self) -> int | None:
        try:
            ids = set(await self._discord.bot_role_ids(self._guild_id))
        except DiscordCallError:
            return None
        positions = [r.position for r in self._roles if r.id in ids]
        return max(positions) if positions else 0

    async def _notify_members(self, members: list[GuildMember], result: RoleUpdateResult) -> None:
        checkpoint = self._checkpoint
        already = set(await checkpoint.members(DM_SENT))
        pending = [m for m in members if m.id not in already]
        await checkpoint.progress.stage(STAGE_NOTIFY_DM, total=len(members))
        gateway = self._members

        async def send(member: GuildMember) -> None:
            await gateway.send_direct_message(member.id, NICKNAME_NOTIFICATION_MESSAGE)
            await checkpoint.add(DM_SENT, member.id)

        errors = await self._writer.gather(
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
