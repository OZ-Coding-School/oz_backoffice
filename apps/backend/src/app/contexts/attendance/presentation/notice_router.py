"""출결 알림·DM 종류별 미리보기와 시험 발송 API (decisions T91, 계획 R-5c).

권한은 모두 지금 기수 `attendance.settings.manage`.
GET  /admin/cohorts/{cohort_id}/attendance/notice-previews   Slack 6종·DM 11종 예시
POST /admin/cohorts/{cohort_id}/attendance/slack/test        과정 알림 채널로 [테스트]
POST /admin/cohorts/{cohort_id}/attendance/discord/test      내 Discord로 [테스트] DM
"""

import uuid
from typing import Annotated, Any, cast

import httpx
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from app.contexts.access.presentation.dependencies import require_permission
from app.contexts.attendance.application.connection import AttendanceConnectionService
from app.contexts.attendance.application.notice_previews import (
    NoticePreviewDirectory,
    NoticePreviewService,
)
from app.contexts.attendance.domain.enums import DmKind, SlackAlertKind
from app.contexts.attendance.infrastructure.messaging import SlackPosterGateway
from app.contexts.attendance.infrastructure.repositories import (
    TortoiseAttendanceSettingsRepository,
)
from app.contexts.attendance.presentation.connection_router import get_connection_service
from app.contexts.identity.domain.entities import User
from app.core.clock import Clock
from app.core.config import Settings
from app.core.dependencies import get_app_settings, get_clock, get_http_client
from app.core.messaging import build_slack

router = APIRouter(prefix="/admin", tags=["admin-attendance"])

SettingsManager = Annotated[
    User, Depends(require_permission("attendance.settings.manage", cohort_param="cohort_id"))
]


def get_notice_preview_service(
    request: Request,
    settings: Annotated[Settings, Depends(get_app_settings)],
    http: Annotated[httpx.AsyncClient, Depends(get_http_client)],
    clock: Annotated[Clock, Depends(get_clock)],
    connection: Annotated[AttendanceConnectionService, Depends(get_connection_service)],
) -> NoticePreviewService:
    slack = build_slack(settings, http)
    return NoticePreviewService(
        settings=TortoiseAttendanceSettingsRepository(),
        directory=cast("NoticePreviewDirectory", request.app.state.attendance_cohorts),
        discord=connection,
        slack=SlackPosterGateway(slack.client) if slack.client else None,
        slack_console=slack.state == "console",
        clock=clock,
        frontend_base_url=settings.frontend_base_url,
    )


ServiceDep = Annotated[NoticePreviewService, Depends(get_notice_preview_service)]


class SlackNoticePreviewResponse(BaseModel):
    kind: SlackAlertKind
    label: str = Field(description="종류 이름 (설정 화면 표시)")
    text: str = Field(description="알림 대체 글")
    blocks: list[dict[str, Any]] = Field(
        description="Slack 블록 (section·actions·context). mrkdwn 문법 그대로"
    )
    color: str | None = Field(description="왼쪽 색 띠 (#RRGGBB)")


class DmNoticePreviewResponse(BaseModel):
    kind: DmKind
    label: str
    content: str = Field(description="Discord 마크다운 문구 (`##` 제목, `-#` 작은 글씨)")


class NoticePreviewsResponse(BaseModel):
    slack: list[SlackNoticePreviewResponse] = Field(description="Slack 6종 (종류 순서)")
    dm: list[DmNoticePreviewResponse] = Field(description="DM 11종 (종류 순서)")
    mention_names: dict[str, str] = Field(
        description="블록의 `<@멤버 ID>` 태그 → 직원 이름 (알림 담당 조교·매니저)"
    )


@router.get(
    "/cohorts/{cohort_id}/attendance/notice-previews", response_model=NoticePreviewsResponse
)
async def get_notice_previews(
    cohort_id: uuid.UUID, _: SettingsManager, service: ServiceDep
) -> NoticePreviewsResponse:
    """실제 발송 코드에 예시 값(수강생 '김오즈', 오늘 날짜, 저장된 설정 — 없으면 기본값)을 넣은
    알림·DM 문구. Slack은 실제처럼 담당자를 태그하고 링크는 출결 실시간 현황이다(T91 ②)."""
    previews = await service.previews(cohort_id)
    return NoticePreviewsResponse(
        slack=[
            SlackNoticePreviewResponse(
                kind=p.kind, label=p.label, text=p.text, blocks=p.blocks, color=p.color
            )
            for p in previews.slack
        ],
        dm=[
            DmNoticePreviewResponse(kind=p.kind, label=p.label, content=p.content)
            for p in previews.dm
        ],
        mention_names=previews.mention_names,
    )


class SlackTestRequest(BaseModel):
    kind: SlackAlertKind


class SlackTestResponse(BaseModel):
    sent: bool = Field(description="실제로 보냈는지 (Slack이 console이면 false)")
    channel_id: str = Field(description="보낸 과정 알림 채널")


@router.post("/cohorts/{cohort_id}/attendance/slack/test", response_model=SlackTestResponse)
async def send_slack_test(
    cohort_id: uuid.UUID, body: SlackTestRequest, _: SettingsManager, service: ServiceDep
) -> SlackTestResponse:
    """그 종류의 예시 알림을 과정 알림 채널로 보낸다(T91 ③). 제목 앞 `[테스트]`, 태그 없음,
    [제재 없음]·[경고 처리]는 눌러도 처리하지 않고 [상세 보기]는 출결 실시간 현황으로 간다.
    과정 알림 채널이 없으면 422 `attendance_slack_channel_missing`, 봇이 채널에 없으면 422
    `slack_bot_not_in_channel`, Slack 설정이 없으면 503 `slack_not_configured`."""
    result = await service.send_slack_test(cohort_id, body.kind)
    return SlackTestResponse(sent=result.sent, channel_id=result.channel_id)


class DiscordTestRequest(BaseModel):
    kind: DmKind


class DiscordTestResponse(BaseModel):
    sent: bool = Field(description="실제로 보냈는지 (Discord가 console이면 false)")
    content: str = Field(description="보낸 문구")


@router.post("/cohorts/{cohort_id}/attendance/discord/test", response_model=DiscordTestResponse)
async def send_discord_test(
    cohort_id: uuid.UUID, body: DiscordTestRequest, admin: SettingsManager, service: ServiceDep
) -> DiscordTestResponse:
    """그 종류의 예시 DM에 `[테스트]`를 붙여 **요청한 운영진 본인**에게 보낸다(T91 ④).
    직원 디스코드 ID가 없으면 422 `staff_discord_id_missing`, DM이 막혔으면 422
    `discord_dm_blocked`."""
    result = await service.send_dm_test(cohort_id, body.kind, actor_id=admin.id)
    return DiscordTestResponse(sent=result.sent, content=result.content)
