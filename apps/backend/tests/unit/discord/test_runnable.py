from app.contexts.discord.application.executions import RUNNABLE
from app.contexts.discord.domain.enums import BotTaskType, DiscordGuildType


def test_runnable_includes_every_runner() -> None:
    """워커에 실행기가 있는 작업 종류는 모두 수동 실행·정기 실행 대상이다 (역할부여 누락 회귀)."""
    assert {
        (BotTaskType.RESERVATION_MESSAGE, DiscordGuildType.COHORT),
        (BotTaskType.ROLE_AUTOMATION, DiscordGuildType.COHORT),
        (BotTaskType.ROLE_AUTOMATION, DiscordGuildType.ALUMNI),
    } == RUNNABLE
