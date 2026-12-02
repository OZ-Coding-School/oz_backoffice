"""discord 컨텍스트 Tortoise 모델 (단일 app `models`, decisions B9·G4·G10).

기수 서버는 `cohorts.discord_guild_id`, 과정 연동 값은 `bootcamps` 칸, 운영진은 `users`를 쓴다.
원본의 서버 대상 작업 대상(`guild_bot_tasks`)은 작업 행의 칸으로, 기수·서버 실행 이력 두 테이블은
한 테이블로 합쳤다. CHECK·부분 UNIQUE는 마이그레이션 raw SQL로 건다.
"""

from app.contexts.discord.infrastructure.models.guild import DiscordGuildModel
from app.contexts.discord.infrastructure.models.task import (
    DiscordBotExecutionModel,
    DiscordBotTaskModel,
    DiscordTaskTargetModel,
)
from app.contexts.discord.infrastructure.models.template import (
    DiscordGuildTemplateApplicationModel,
    DiscordGuildTemplateModel,
    DiscordMessageTemplateModel,
)

__all__ = [
    "DiscordBotExecutionModel",
    "DiscordBotTaskModel",
    "DiscordGuildModel",
    "DiscordGuildTemplateApplicationModel",
    "DiscordGuildTemplateModel",
    "DiscordMessageTemplateModel",
    "DiscordTaskTargetModel",
]
