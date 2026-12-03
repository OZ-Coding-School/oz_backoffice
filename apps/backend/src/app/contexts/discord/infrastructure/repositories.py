"""서버 연결 리포지토리 (decisions G4)."""

import uuid
from typing import cast

from app.contexts.discord.domain.enums import DiscordGuildType
from app.contexts.discord.domain.guilds import ConnectedGuild
from app.contexts.discord.infrastructure.models import (
    DiscordBotTaskModel,
    DiscordGuildModel,
    DiscordTaskTargetModel,
)


def _to_entity(row: DiscordGuildModel) -> ConnectedGuild:
    return ConnectedGuild(
        id=row.id,
        discord_guild_id=row.discord_guild_id,
        guild_type=DiscordGuildType(row.guild_type),
        created_at=row.created_at,
    )


class TortoiseConnectedGuildRepository:
    async def get(self, discord_guild_id: str) -> ConnectedGuild | None:
        row = await DiscordGuildModel.get_or_none(discord_guild_id=discord_guild_id)
        return _to_entity(row) if row else None

    async def list_by_ids(self, ids: list[uuid.UUID]) -> list[ConnectedGuild]:
        if not ids:
            return []
        return [_to_entity(row) for row in await DiscordGuildModel.filter(id__in=ids)]

    async def list_by_discord_ids(self, discord_guild_ids: list[str]) -> list[ConnectedGuild]:
        if not discord_guild_ids:
            return []
        rows = await DiscordGuildModel.filter(discord_guild_id__in=discord_guild_ids)
        return [_to_entity(row) for row in rows]

    async def list_by_type(self, guild_type: DiscordGuildType) -> list[ConnectedGuild]:
        rows = await DiscordGuildModel.filter(guild_type=guild_type).order_by("created_at", "id")
        return [_to_entity(row) for row in rows]

    async def add(self, guild: ConnectedGuild) -> None:
        await DiscordGuildModel.create(
            id=guild.id, discord_guild_id=guild.discord_guild_id, guild_type=guild.guild_type
        )

    async def delete(self, guild: ConnectedGuild) -> None:
        await DiscordGuildModel.filter(id=guild.id).delete()

    async def has_tasks(self, guild: ConnectedGuild) -> bool:
        return await DiscordBotTaskModel.filter(guild_id=guild.id).exists()

    async def result_channel_names(self, cohort_id: uuid.UUID) -> list[str]:
        names = await DiscordTaskTargetModel.filter(
            cohort_id=cohort_id,
            is_active=True,
            bot_task__is_active=True,
            bot_task__result_channel_name__isnull=False,
        ).values_list("bot_task__result_channel_name", flat=True)
        return sorted(set(cast("list[str]", names)))
