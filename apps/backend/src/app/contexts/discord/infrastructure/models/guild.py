"""수료생·취업지원 서버 연결 (decisions G4). 기수 서버는 `cohorts.discord_guild_id`에 둔다."""

from tortoise import fields, models

from app.contexts.discord.domain.enums import DiscordGuildType
from app.shared.ids import new_id


class DiscordGuildModel(models.Model):
    id = fields.UUIDField(primary_key=True, default=new_id)
    discord_guild_id = fields.CharField(max_length=32, unique=True)  # snowflake 문자열 (C4)
    guild_type = fields.CharEnumField(DiscordGuildType, max_length=20)  # ALUMNI·INTERNSHIP만
    created_at = fields.DatetimeField(auto_now_add=True)

    class Meta:
        table = "discord_guilds"
