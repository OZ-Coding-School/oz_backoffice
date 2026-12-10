"""출결 감시 봇 연결 상태·디렉터리 API (decisions T5·T9·T10, 계획 AT-2).

GET /admin/attendance/connection        Slack·Discord 연결 상태 (토큰은 주지 않음)
GET /admin/attendance/slack/channels    봇이 볼 수 있는 Slack 채널 (설정 화면 고르기용)
GET /admin/attendance/slack/members     Slack 사람 멤버 (직원 Slack ID 고르기용)
GET /admin/attendance/discord/guilds/{guild_id}/channels  Discord 서버 텍스트 채널

모두 `attendance.settings.read`(어느 기수 범위든). 외부 목록이라 페이지 없이 한 번에 준다.
"""

from typing import Annotated, Literal

import httpx
from fastapi import APIRouter, Depends, Path
from pydantic import BaseModel, Field

from app.contexts.access.presentation.dependencies import require_permission
from app.contexts.attendance.application.connection import AttendanceConnectionService
from app.contexts.attendance.domain.messaging import DirectoryChannel, DirectoryMember
from app.contexts.attendance.infrastructure.messaging import DiscordGateway, SlackGateway
from app.contexts.identity.domain.entities import User
from app.core.config import Settings
from app.core.dependencies import get_app_settings, get_http_client
from app.core.messaging import build_discord, build_slack

router = APIRouter(prefix="/admin/attendance", tags=["admin-attendance"])

Reader = Annotated[User, Depends(require_permission("attendance.settings.read", any_scope=True))]

State = Literal["console", "not_configured", "connected", "error"]


def get_connection_service(
    settings: Annotated[Settings, Depends(get_app_settings)],
    http: Annotated[httpx.AsyncClient, Depends(get_http_client)],
) -> AttendanceConnectionService:
    slack, discord = build_slack(settings, http), build_discord(settings, http)
    return AttendanceConnectionService(
        slack_state=slack.state,
        slack=SlackGateway(slack.client) if slack.client else None,
        expected_team_id=slack.team_id,
        discord_state=discord.state,
        discord=DiscordGateway(discord.client) if discord.client else None,
    )


ServiceDep = Annotated[AttendanceConnectionService, Depends(get_connection_service)]


class AttendanceSlackStatusResponse(BaseModel):
    state: State = Field(
        description="console: 개발용(호출 안 함) · not_configured: 토큰 없음 · connected · error"
    )
    team_id: str | None = None
    team_name: str | None = None
    bot_name: str | None = None
    team_matches: bool | None = Field(
        default=None, description="SLACK_WORKSPACE_ID와 같은 워크스페이스인지 (설정이 없으면 null)"
    )
    error: str | None = Field(default=None, description="Slack 오류 코드 (예: invalid_auth)")


class AttendanceDiscordStatusResponse(BaseModel):
    state: State
    bot_name: str | None = None
    guild_count: int | None = Field(default=None, description="봇이 들어간 서버 수")
    error: str | None = Field(default=None, description="실패 사유 (예: http_401)")


class AttendanceConnectionResponse(BaseModel):
    slack: AttendanceSlackStatusResponse
    discord: AttendanceDiscordStatusResponse


class AttendanceChannelResponse(BaseModel):
    id: str
    name: str
    is_private: bool
    is_member: bool = Field(description="봇이 채널에 들어가 있는지")


class AttendanceMemberResponse(BaseModel):
    id: str
    name: str = Field(description="표시 이름")
    real_name: str


class AttendanceChannelListResponse(BaseModel):
    items: list[AttendanceChannelResponse]


class AttendanceMemberListResponse(BaseModel):
    items: list[AttendanceMemberResponse]


def _channels(rows: list[DirectoryChannel]) -> AttendanceChannelListResponse:
    return AttendanceChannelListResponse(
        items=[
            AttendanceChannelResponse(
                id=c.id, name=c.name, is_private=c.is_private, is_member=c.is_member
            )
            for c in rows
        ]
    )


def _members(rows: list[DirectoryMember]) -> AttendanceMemberListResponse:
    return AttendanceMemberListResponse(
        items=[AttendanceMemberResponse(id=m.id, name=m.name, real_name=m.real_name) for m in rows]
    )


@router.get("/connection", response_model=AttendanceConnectionResponse)
async def get_connection(_: Reader, service: ServiceDep) -> AttendanceConnectionResponse:
    status = await service.status()
    return AttendanceConnectionResponse(
        slack=AttendanceSlackStatusResponse(
            state=status.slack.state,
            team_id=status.slack.team_id,
            team_name=status.slack.team_name,
            bot_name=status.slack.bot_name,
            team_matches=status.slack.team_matches,
            error=status.slack.error,
        ),
        discord=AttendanceDiscordStatusResponse(
            state=status.discord.state,
            bot_name=status.discord.bot_name,
            guild_count=status.discord.guild_count,
            error=status.discord.error,
        ),
    )


@router.get("/slack/channels", response_model=AttendanceChannelListResponse)
async def list_slack_channels(_: Reader, service: ServiceDep) -> AttendanceChannelListResponse:
    return _channels(await service.slack_channels())


@router.get("/slack/members", response_model=AttendanceMemberListResponse)
async def list_slack_members(_: Reader, service: ServiceDep) -> AttendanceMemberListResponse:
    return _members(await service.slack_members())


@router.get("/discord/guilds/{guild_id}/channels", response_model=AttendanceChannelListResponse)
async def list_discord_channels(
    _: Reader,
    service: ServiceDep,
    guild_id: Annotated[str, Path(pattern=r"^\d{1,32}$", description="Discord 서버 ID")],
) -> AttendanceChannelListResponse:
    return _channels(await service.discord_channels(guild_id))
