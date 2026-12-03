"""역할부여 실행기 공통: 5개씩 동시 실행과 결과 채널 (원본 봇 `role_automation/guild.py`).

기수 서버(DB-11a)·수료생 서버(DB-11b) 실행기가 함께 쓴다.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from app.contexts.discord.application.reservation_runner import (
    MESSAGE_CHANNEL_TYPES,
    channel_name_key,
)
from app.contexts.discord.domain.guilds import DiscordCallError, DiscordGuildGateway, GuildChannel
from app.contexts.discord.domain.permissions import (
    CHANNEL_TYPE_VALUES,
    PERMISSION_BITS,
    ChannelType,
)
from app.contexts.discord.domain.role_automation import (
    LOG_MESSAGE_ID,
    STAGE_RESULT_LOG,
    split_message,
)
from app.contexts.discord.domain.run import Checkpoint, ProgressReporter

logger = logging.getLogger(__name__)

CONCURRENCY = 5
AUDIT_REASON = "[admin] 역할부여 자동화"
_VIEW = PERMISSION_BITS["VIEW_CHANNEL"]
_SEND = PERMISSION_BITS["SEND_MESSAGES"]

Sleep = Callable[[float], Awaitable[None]]


class GuildWriter:
    def __init__(self, discord: DiscordGuildGateway, *, sleep: Sleep = asyncio.sleep) -> None:
        self._discord = discord
        self._sleep = sleep
        self._semaphore = asyncio.Semaphore(CONCURRENCY)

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
    async def send_log_once(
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
