"""Slack 인터랙션 수신 — 출결 알림 버튼과 사유 창 (decisions T58 ③, 계획 AT-13b-1).

인증 없이 열려 있고 Slack 서명(±300초)과 워크스페이스(팀) ID로 확인한다. 본문은
`payload=<JSON>` 폼이다.

- `block_actions`: [정정 불필요]·[휴식으로 처리]를 누르면 사유 창을 연다(권한이 없으면
  누른 사람에게만 안내). [정정 처리 ↗]는 링크 버튼이라 받기만 한다.
- `view_submission`: 사유 창을 내면 처리한다. 못 하면 창의 사유 칸에 오류를 보여 준다.
"""

import json
import uuid
from typing import Annotated, Any, Protocol, cast
from urllib.parse import parse_qs

import httpx
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from app.contexts.access.application.permissions import PermissionChecker, PermissionTarget
from app.contexts.access.presentation.dependencies import get_permission_checker
from app.contexts.attendance.application.history_check import HistoryCheckService
from app.contexts.attendance.application.slack_interactions import (
    SlackCheckService,
    SlackRoster,
)
from app.contexts.attendance.domain.alerts import CHECK_CALLBACK, MEMO_BLOCK
from app.contexts.attendance.domain.messaging import SlackInteractor
from app.contexts.attendance.infrastructure.messaging import (
    ConsoleSlackPoster,
    SlackPosterGateway,
)
from app.contexts.attendance.infrastructure.repositories import (
    TortoiseAttendanceSettingsRepository,
    TortoiseHistoryStore,
)
from app.contexts.attendance.presentation.history_router import get_history_service
from app.core.clock import Clock
from app.core.config import Settings
from app.core.dependencies import get_app_settings, get_clock, get_http_client
from app.core.messaging import build_slack
from app.integrations.slack.signature import verify_slack_signature
from app.shared.errors import AuthenticationError, BusinessRuleViolation, PermissionDeniedError

router = APIRouter(tags=["integrations"])

MANAGE_PERMISSION = "attendance.monitor.manage"


class SlackInteractionAck(BaseModel):
    response_action: str | None = None
    errors: dict[str, str] | None = None


class SlackStaffDirectory(Protocol):
    async def staff_user_by_slack(self, slack_member_id: str) -> uuid.UUID | None: ...


class _SlackStaff:
    """Slack 멤버 ID → 그 기수 출결 관리 권한이 있는 직원의 회원 id."""

    def __init__(self, composer: SlackStaffDirectory, permissions: PermissionChecker) -> None:
        self._composer = composer
        self._permissions = permissions

    async def manager_for(self, slack_user_id: str, cohort_id: uuid.UUID) -> uuid.UUID | None:
        user_id = await self._composer.staff_user_by_slack(slack_user_id)
        if user_id is None:
            return None
        allowed = await self._permissions.has(
            user_id, MANAGE_PERMISSION, PermissionTarget.cohort(cohort_id)
        )
        return user_id if allowed else None


def _interactor(settings: Settings, http: httpx.AsyncClient) -> SlackInteractor | None:
    setup = build_slack(settings, http)
    if setup.state == "console":
        return ConsoleSlackPoster()
    if setup.client is None:
        return None
    return SlackPosterGateway(setup.client)


def get_slack_check_service(
    request: Request,
    settings: Annotated[Settings, Depends(get_app_settings)],
    http: Annotated[httpx.AsyncClient, Depends(get_http_client)],
    permissions: Annotated[PermissionChecker, Depends(get_permission_checker)],
    checks: Annotated[HistoryCheckService, Depends(get_history_service)],
) -> SlackCheckService | None:
    interactor = _interactor(settings, http)
    if interactor is None:
        return None
    composer = request.app.state.attendance_cohorts
    return SlackCheckService(
        staff=_SlackStaff(cast("SlackStaffDirectory", composer), permissions),
        roster=cast("SlackRoster", composer),
        histories=TortoiseHistoryStore(),
        settings=TortoiseAttendanceSettingsRepository(),
        checks=checks,
        interactor=interactor,
    )


@router.post(
    "/integrations/slack/interactions",
    response_model=SlackInteractionAck,
    response_model_exclude_none=True,
)
async def receive_slack_interaction(
    request: Request,
    settings: Annotated[Settings, Depends(get_app_settings)],
    clock: Annotated[Clock, Depends(get_clock)],
    service: Annotated[SlackCheckService | None, Depends(get_slack_check_service)],
) -> SlackInteractionAck:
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
    payload = _payload(body)
    workspace_id = settings.slack_workspace_id
    team = payload.get("team")
    team_id = team.get("id") if isinstance(team, dict) else None
    if not workspace_id or team_id != workspace_id:
        raise PermissionDeniedError(
            "등록된 Slack 워크스페이스가 아닙니다.", code="slack_workspace_mismatch"
        )
    if service is None:
        return SlackInteractionAck()
    user = payload.get("user")
    user_id = user.get("id") if isinstance(user, dict) else None
    if not isinstance(user_id, str):
        return SlackInteractionAck()
    kind = payload.get("type")
    if kind == "block_actions":
        await _open(service, payload, user_id)
        return SlackInteractionAck()
    if kind == "view_submission":
        return await _submit(service, payload, user_id)
    return SlackInteractionAck()


def _payload(body: bytes) -> dict[str, Any]:
    values = parse_qs(body.decode("utf-8", errors="replace")).get("payload")
    try:
        payload = json.loads(values[0]) if values else None
    except ValueError:
        payload = None
    if not isinstance(payload, dict):
        raise BusinessRuleViolation(
            "Slack 인터랙션 형식이 올바르지 않습니다.", code="slack_interaction_invalid"
        )
    return payload


async def _open(service: SlackCheckService, payload: dict[str, Any], user_id: str) -> None:
    channel = payload.get("channel")
    channel_id = channel.get("id") if isinstance(channel, dict) else None
    trigger_id = payload.get("trigger_id")
    actions = payload.get("actions")
    if not (isinstance(channel_id, str) and isinstance(trigger_id, str)):
        return
    if not isinstance(actions, list) or not actions or not isinstance(actions[0], dict):
        return
    action, value = actions[0].get("action_id"), actions[0].get("value")
    if not (isinstance(action, str) and isinstance(value, str)):
        return
    await service.open(
        action=action,
        value=value,
        slack_user_id=user_id,
        channel_id=channel_id,
        trigger_id=trigger_id,
    )


async def _submit(
    service: SlackCheckService, payload: dict[str, Any], user_id: str
) -> SlackInteractionAck:
    view = payload.get("view")
    if not isinstance(view, dict) or view.get("callback_id") != CHECK_CALLBACK:
        return SlackInteractionAck()
    memo = _memo(view)
    error = await service.submit(
        metadata=str(view.get("private_metadata", "")), memo=memo, slack_user_id=user_id
    )
    if error is None:
        return SlackInteractionAck()
    return SlackInteractionAck(response_action="errors", errors={MEMO_BLOCK: error})


def _memo(view: dict[str, Any]) -> str:
    state = view.get("state")
    values = state.get("values") if isinstance(state, dict) else None
    block = values.get(MEMO_BLOCK) if isinstance(values, dict) else None
    field = block.get(MEMO_BLOCK) if isinstance(block, dict) else None
    value = field.get("value") if isinstance(field, dict) else None
    return value if isinstance(value, str) else ""
