"""Slack Events API 수신 — ZEP 로그 채널 메시지 (decisions T17·T52, 계획 AT-10).

인증 없이 열려 있고 Slack 서명(±300초)과 워크스페이스(팀) ID로 확인한다.

- `url_verification`: 받은 `challenge`를 돌려준다(앱 설정에서 주소를 등록할 때).
- `event_callback`의 `message` 중 일반 글과 봇 글(ZEP 연동)만 본다. 수정·삭제·입장 같은
  subtype은 버린다(T17). 버리는 글도 200으로 받는다.
- 처리 중 오류면 5xx로 응답해 Slack이 다시 보내게 한다(같은 메시지는 `ts` 순서 규칙으로 걸러짐).
"""

import json
from typing import Annotated, Any, cast

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from redis.asyncio import Redis

from app.contexts.attendance.application.alert_sender import AlertKicker
from app.contexts.attendance.application.zep_ingest import (
    ZepChannelSettings,
    ZepIngestDirectory,
    ZepIngestService,
)
from app.contexts.attendance.infrastructure.deliveries import TortoiseDeliveryStore
from app.contexts.attendance.infrastructure.repositories import (
    TortoiseAttendanceSettingsRepository,
    TortoiseZepRecordStore,
)
from app.contexts.attendance.infrastructure.zep_state import RedisZepCoordinator
from app.core.clock import Clock
from app.core.config import Settings
from app.core.dependencies import get_app_settings, get_clock
from app.core.integration_status import report_success
from app.core.redis import get_redis
from app.core.uow import UnitOfWork
from app.integrations.slack.signature import verify_slack_signature
from app.shared.errors import AuthenticationError, BusinessRuleViolation, PermissionDeniedError

router = APIRouter(tags=["integrations"])

ACCEPTED_SUBTYPES = (None, "bot_message")


class SlackEventAck(BaseModel):
    ok: bool = True
    challenge: str | None = None


def get_ingest_service(
    request: Request, redis: Annotated["Redis", Depends(get_redis)]
) -> ZepIngestService:
    return ZepIngestService(
        settings=cast("ZepChannelSettings", TortoiseAttendanceSettingsRepository()),
        directory=cast("ZepIngestDirectory", request.app.state.attendance_cohorts),
        records=TortoiseZepRecordStore(),
        dms=TortoiseDeliveryStore(),
        coordinator=RedisZepCoordinator(redis),
        uow=UnitOfWork(),
    )


@router.post(
    "/integrations/slack/events",
    response_model=SlackEventAck,
    response_model_exclude_none=True,
)
async def receive_slack_event(
    request: Request,
    settings: Annotated[Settings, Depends(get_app_settings)],
    clock: Annotated[Clock, Depends(get_clock)],
    service: Annotated[ZepIngestService, Depends(get_ingest_service)],
) -> SlackEventAck:
    body = await request.body()
    verified = verify_slack_signature(
        signing_secret=settings.slack_signing_secret.get_secret_value(),
        timestamp=request.headers.get("X-Slack-Request-Timestamp", ""),
        body=body,
        signature=request.headers.get("X-Slack-Signature", ""),
        now_epoch=clock.now().timestamp(),
    )
    if not verified:
        raise AuthenticationError("Slack 서명이 올바르지 않습니다.", code="slack_signature_invalid")
    try:
        payload = json.loads(body)
    except ValueError as exc:
        raise BusinessRuleViolation(
            "Slack 이벤트 형식이 올바르지 않습니다.", code="slack_event_invalid"
        ) from exc
    if not isinstance(payload, dict):
        raise BusinessRuleViolation(
            "Slack 이벤트 형식이 올바르지 않습니다.", code="slack_event_invalid"
        )
    if payload.get("type") == "url_verification":
        return SlackEventAck(challenge=str(payload.get("challenge", "")))
    workspace_id = settings.slack_workspace_id
    if not workspace_id or payload.get("team_id") != workspace_id:
        raise PermissionDeniedError(
            "등록된 Slack 워크스페이스가 아닙니다.", code="slack_workspace_mismatch"
        )
    if payload.get("type") == "event_callback":
        message = _message(payload.get("event"))
        if message is not None:
            report_success("slack", "ZEP 로그 받음 · 출결")  # 외부 연결 최근 성공 (T66)
            result = await service.receive(**message)
            if result.alert:
                await cast("AlertKicker", request.app.state.attendance_alerts).kick()
    return SlackEventAck()


def _message(event: Any) -> dict[str, str] | None:
    """처리할 메시지면 채널·ts·본문."""
    if not isinstance(event, dict) or event.get("type") != "message":
        return None
    if event.get("subtype") not in ACCEPTED_SUBTYPES:
        return None
    channel, ts, text = event.get("channel"), event.get("ts"), event.get("text")
    if not (isinstance(channel, str) and isinstance(ts, str) and isinstance(text, str)):
        return None
    return {"channel_id": channel, "ts": ts, "text": text}
