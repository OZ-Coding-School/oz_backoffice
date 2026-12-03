"""예약 메시지 실행기 (decisions G12·G16, 계획 DB-7b, 원본 봇 `reservation_message.py`).

실행 1건 = 기수 하나에 메시지 하나. 본문은 실행 이력을 만들 때 이미 채웠다(미리보기 = 실제 발송).
- 채널: 직접 고른 채널이면 그 채널만(없으면 실패, 만들지 않음). 아니면 기본 채널 이름으로 찾고
  (Discord처럼 소문자·공백→하이픈으로 비교) 없으면 만들고, 같은 이름이 여럿이면 실패.
- 멘션: `<@&role:이름>`·`<#channel:이름>`을 그 서버에서 이름으로 찾아 ID로 바꾼다
  (없거나 여럿이면 글자).
  알림은 바꾼 역할과 담당자 변수로 들어간 사람만 간다(G16, `allowed_mentions`).
- 자동 재시도는 하지 않는다(중복 발송 방지). 멈춘 실행을 이어서 할 때는 기록(채널·발송 직전 시각·
  메시지 ID)으로 이미 보냈는지 확인하고 보내지 않은 경우에만 보낸다.
"""

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from app.contexts.discord.application.execution_worker import RunInput
from app.contexts.discord.domain.enums import ExecutionFailureReason
from app.contexts.discord.domain.guilds import DiscordCallError, DiscordGuildGateway, GuildChannel
from app.contexts.discord.domain.message_variables import resolve_mentions
from app.contexts.discord.domain.permissions import CHANNEL_TYPE_VALUES, ChannelType
from app.contexts.discord.domain.run import Checkpoint, RunnerError

logger = logging.getLogger(__name__)

STAGE_RESOLVE_CHANNEL = "RESOLVE_CHANNEL"
STAGE_SENDING = "SENDING"
STAGE_SENT = "SENT"
SENT_LOOKUP_LIMIT = 50  # 이미 보냈는지 찾을 최근 메시지 수
SENT_LOOKUP_MARGIN = timedelta(seconds=10)  # 발송 직전 기록보다 앞으로 넉넉히 볼 시간
MESSAGE_CHANNEL_TYPES = (
    CHANNEL_TYPE_VALUES[ChannelType.TEXT],
    CHANNEL_TYPE_VALUES[ChannelType.ANNOUNCEMENT],
)


def channel_name_key(name: str) -> str:
    """Discord는 텍스트 채널 이름을 소문자·공백 → 하이픈으로 저장하므로 같은 규칙으로 비교한다."""
    return name.strip().lower().replace(" ", "-")


def _unique(names: list[tuple[str, str]], key: Any = lambda n: n) -> dict[str, str]:
    """이름 → ID (같은 이름이 둘 이상이면 뺀다 → 글자로 남는다)."""
    counts: dict[str, int] = {}
    for name, _ in names:
        counts[key(name)] = counts.get(key(name), 0) + 1
    return {name: id_ for name, id_ in names if counts[key(name)] == 1}


class ReservationMessageRunner:
    def __init__(self, discord: DiscordGuildGateway, *, now: Any = None) -> None:
        self._discord = discord
        self._now = now or (lambda: datetime.now(UTC))

    async def __call__(self, run: RunInput, checkpoint: Checkpoint) -> dict[str, Any]:
        body = run.execution.message_body
        if not body:
            raise RunnerError(
                "실행 정보에 보낼 메시지가 없습니다.", reason=ExecutionFailureReason.MESSAGE_MISSING
            )
        cohort = run.cohort
        label = cohort.label if cohort else "기수"
        guild_id = cohort.discord_guild_id if cohort else None
        if guild_id is None:
            raise RunnerError(
                f"{label}에 연결된 디스코드 서버가 없습니다.",
                reason=ExecutionFailureReason.GUILD_NOT_LINKED,
            )
        if await self._discord.guild(guild_id) is None:
            raise RunnerError(
                f"{label}에 연결된 서버({guild_id})에 봇이 들어가 있지 않습니다.",
                reason=ExecutionFailureReason.BOT_NOT_IN_GUILD,
            )

        await checkpoint.progress.stage(STAGE_RESOLVE_CHANNEL)
        channels = await self._discord.channels(guild_id)
        channel, created = await self._resolve_channel_once(guild_id, run, channels, checkpoint)
        roles = await self._discord.roles(guild_id)
        role_ids = _unique([(r.name, r.id) for r in roles if r.id != guild_id])
        channel_ids = _unique(
            [(c.name, c.id) for c in channels if c.type in MESSAGE_CHANNEL_TYPES], channel_name_key
        )
        channel_ids = {channel_name_key(k): v for k, v in channel_ids.items()}
        content = resolve_mentions(
            body,
            role_ids,
            _KeyedChannels(channel_ids),
        )
        mentioned_roles = [rid for name, rid in role_ids.items() if f"<@&{rid}>" in content]
        users = [str(u) for u in (run.execution.result or {}).get("mention_user_ids", [])]

        message_id = await self._already_sent(channel, content, checkpoint)
        if message_id is None:
            await checkpoint.progress.stage(STAGE_SENDING)
            message_id = await self._send(channel, content, mentioned_roles, users, checkpoint)
        else:
            logger.info("이전 시도에서 이미 보낸 예약 메시지 - %s message=%s", label, message_id)
        await checkpoint.progress.stage(STAGE_SENT)
        logger.info("예약 메시지 발송 - %s #%s message=%s", label, channel.name, message_id)
        return {
            "guild_id": guild_id,
            "channel_id": channel.id,
            "message_id": message_id,
            "channel_created": created,
        }

    async def _resolve_channel_once(
        self, guild_id: str, run: RunInput, channels: list[GuildChannel], checkpoint: Checkpoint
    ) -> tuple[GuildChannel, bool]:
        """이전 시도에서 정한(만든) 채널이 있으면 다시 쓴다 — 채널을 또 만들지 않는다."""
        texts = [c for c in channels if c.type in MESSAGE_CHANNEL_TYPES]
        recorded = await checkpoint.get("channel_id")
        if recorded is not None:
            found = next((c for c in texts if c.id == recorded), None)
            if found is not None:
                return found, await checkpoint.get("channel_created") == "1"
        channel, created = await self._resolve_channel(guild_id, run, texts)
        await checkpoint.set("channel_id", channel.id)
        await checkpoint.set("channel_created", "1" if created else "0")
        return channel, created

    async def _resolve_channel(
        self, guild_id: str, run: RunInput, texts: list[GuildChannel]
    ) -> tuple[GuildChannel, bool]:
        selected = run.target.target_channel_id if run.target else None
        if selected is not None:
            found = next((c for c in texts if c.id == selected), None)
            if found is None:
                raise RunnerError(
                    f"직접 고른 채널({selected})을 서버에서 찾을 수 없습니다. "
                    "대상 기수의 보낼 채널을 다시 고르세요.",
                    reason=ExecutionFailureReason.CHANNEL_NOT_FOUND,
                )
            return found, False
        name = run.task.target_channel_name or ""
        key = channel_name_key(name)
        matches = [c for c in texts if channel_name_key(c.name) == key]
        if len(matches) > 1:
            raise RunnerError(
                f"이름이 '{name}'인 채널이 {len(matches)}개라 보내지 않았습니다.",
                reason=ExecutionFailureReason.CHANNEL_NAME_DUPLICATED,
            )
        if matches:
            return matches[0], False
        logger.info("서버 %s에 %s 채널이 없어 만듭니다.", guild_id, name)
        try:
            created = await self._discord.create_channel(
                guild_id,
                {"name": name, "type": CHANNEL_TYPE_VALUES[ChannelType.TEXT]},
                reason="[admin] 예약 메시지를 보낼 채널 자동 생성",
            )
        except DiscordCallError as e:
            if e.status == 403:
                raise RunnerError(
                    f"채널 '{name}'이 없어 만들려 했지만 Discord가 거부했습니다(권한 없음). "
                    "봇 역할에 채널 관리 권한을 주거나 채널을 직접 만든 뒤 수동 실행하세요.",
                    reason=ExecutionFailureReason.CHANNEL_CREATE_FORBIDDEN,
                ) from e
            raise
        return created, True

    async def _already_sent(
        self, channel: GuildChannel, content: str, checkpoint: Checkpoint
    ) -> str | None:
        """이전 시도에서 보낸 메시지 ID. 발송 직전 기록만 있으면 채널의 최근 메시지에서 봇이 그 뒤에
        보낸 같은 본문을 찾는다. 확인할 수 없으면 중복 발송을 막기 위해 보내지 않고 실패한다."""
        message_id = await checkpoint.get("message_id")
        if message_id is not None:
            return message_id
        sending_at = await checkpoint.get("sending_at")
        if sending_at is None:
            return None
        after = datetime.fromisoformat(sending_at) - SENT_LOOKUP_MARGIN
        try:
            bot_id = await self._discord.bot_user_id()
            recent = await self._discord.recent_messages(
                channel.id, after=after, limit=SENT_LOOKUP_LIMIT
            )
        except DiscordCallError as e:
            raise RunnerError(
                f"이전 시도에서 메시지를 보냈는지 채널 '{channel.name}'에서 확인하지 못해 보내지 "
                "않았습니다. 채널을 확인한 뒤 필요하면 수동 실행하세요.",
                reason=ExecutionFailureReason.CHANNEL_HISTORY_UNAVAILABLE,
            ) from e
        for sent_id, author_id, sent_content in recent:
            if author_id == bot_id and sent_content == content:
                await checkpoint.set("message_id", sent_id)
                return sent_id
        return None

    async def _send(
        self,
        channel: GuildChannel,
        content: str,
        roles: list[str],
        users: list[str],
        checkpoint: Checkpoint,
    ) -> str:
        await checkpoint.set("sending_at", self._now().isoformat())
        try:
            message_id = await self._discord.send_message(
                channel.id, content, role_ids=roles, user_ids=users
            )
        except DiscordCallError as e:
            if e.status == 403:
                raise RunnerError(
                    f"채널 '{channel.name}'에 메시지를 보낼 권한이 없습니다.",
                    reason=ExecutionFailureReason.MESSAGE_SEND_FORBIDDEN,
                ) from e
            detail = f": {e.message}" if e.message else ""
            raise RunnerError(
                f"Discord가 메시지를 거부했습니다{detail}",
                reason=ExecutionFailureReason.DISCORD_MESSAGE_REJECTED,
            ) from e
        await checkpoint.set("message_id", message_id)
        return message_id


class _KeyedChannels(dict[str, str]):
    """채널 이름을 Discord 비교 규칙(소문자·하이픈)으로 찾는 맵."""

    def __contains__(self, name: object) -> bool:
        return isinstance(name, str) and super().__contains__(channel_name_key(name))

    def __getitem__(self, name: str) -> str:
        return super().__getitem__(channel_name_key(name))
