"""설정으로 출결 감시의 Slack·Discord 클라이언트를 고른다 (decisions T5·T10).

상태:
- console: 개발용(외부 호출 없음). 운영(environment=production)에서는 not_configured로 본다.
- not_configured: 드라이버는 slack/discord인데 토큰이 없다.
- ready: 클라이언트를 만든다.
"""

import logging
from dataclasses import dataclass
from typing import Literal

import httpx

from app.core.config import Settings
from app.integrations.discord.client import DiscordClient
from app.integrations.slack.client import SlackWebClient

logger = logging.getLogger(__name__)

DriverState = Literal["console", "not_configured", "ready"]


@dataclass(frozen=True, slots=True)
class SlackSetup:
    state: DriverState
    client: SlackWebClient | None
    team_id: str  # 기대하는 워크스페이스 ID (비어 있으면 검사하지 않음)


@dataclass(frozen=True, slots=True)
class DiscordSetup:
    state: DriverState
    client: DiscordClient | None


def build_slack(settings: Settings, http: httpx.AsyncClient) -> SlackSetup:
    if settings.slack_driver == "console":
        state: DriverState = "not_configured" if settings.environment == "production" else "console"
        return SlackSetup(state=state, client=None, team_id=settings.slack_workspace_id)
    token = settings.slack_bot_token.get_secret_value()
    if not token:
        logger.warning("Slack 비활성: SLACK_DRIVER=slack에는 SLACK_BOT_TOKEN이 필요합니다.")
        return SlackSetup(state="not_configured", client=None, team_id=settings.slack_workspace_id)
    return SlackSetup(
        state="ready", client=SlackWebClient(token, http), team_id=settings.slack_workspace_id
    )


def build_discord(settings: Settings, http: httpx.AsyncClient) -> DiscordSetup:
    if settings.discord_driver == "console":
        state: DriverState = "not_configured" if settings.environment == "production" else "console"
        return DiscordSetup(state=state, client=None)
    token = settings.discord_bot_token.get_secret_value()
    if not token:
        logger.warning("Discord 비활성: DISCORD_DRIVER=discord에는 DISCORD_BOT_TOKEN이 필요합니다.")
        return DiscordSetup(state="not_configured", client=None)
    return DiscordSetup(state="ready", client=DiscordClient(token, http))
