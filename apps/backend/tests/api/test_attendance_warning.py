"""1회 휴식 제한 초과 경고 결정 API·Slack 버튼 (재설계 R-3b, decisions T88)."""

import hashlib
import hmac
import json
import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, date, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlencode

import httpx
import pytest
import respx
from fastapi import FastAPI
from httpx import AsyncClient, Response
from pydantic import SecretStr

from app.contexts.academy.domain.entities import Cohort
from app.contexts.academy.infrastructure.repositories import TortoiseStudentRepository
from app.contexts.attendance.domain.alerts import (
    NO_SANCTION_ACTION,
    NO_SANCTION_CALLBACK,
    REASON_BLOCK,
    WARN_ACTION,
)
from app.contexts.attendance.domain.enums import (
    BreakEndReason,
    BreakKind,
    DeliveryKind,
    HistoryType,
    WarningDecision,
)
from app.contexts.attendance.infrastructure.models import (
    AttendanceBreakModel,
    AttendanceDeliveryModel,
    AttendanceHistoryModel,
    AttendanceSettingsModel,
)
from app.contexts.identity.domain.entities import User
from app.contexts.identity.infrastructure.repositories import TortoiseUserRepository
from app.contexts.organization.infrastructure.models import EmployeeModel
from app.core.clock import FixedClock
from app.core.config import Settings
from app.core.dependencies import get_app_settings
from app.core.security import JWTService
from app.integrations.slack.client import BASE_URL
from tests.factories.academy import create_cohort, make_student
from tests.factories.access import give_permissions
from tests.factories.staff_review import create_applicant

pytestmark = pytest.mark.api

DAY = date(2026, 12, 10)
AT = datetime(2026, 12, 10, 6, 0, tzinfo=UTC)  # 15:00 KST
SECRET = "test-signing-secret"
TEAM = "T0OZ"
CHANNEL = "CALERT"
MANAGER = "U0MANAGER"
SLACK_URL = "/api/v1/integrations/slack/interactions"


@pytest.fixture(autouse=True)
def configured(app: FastAPI, settings: Settings) -> Iterator[None]:
    values = settings.model_copy(
        update={
            "slack_signing_secret": SecretStr(SECRET),
            "slack_workspace_id": TEAM,
            "slack_driver": "slack",
            "slack_bot_token": SecretStr("xoxb-test"),
        }
    )
    app.dependency_overrides[get_app_settings] = lambda: values
    app.state.clock = FixedClock(AT)
    yield
    app.dependency_overrides.pop(get_app_settings)


@pytest.fixture
async def slack(app: FastAPI) -> AsyncIterator[respx.MockRouter]:
    app.state.http_client = httpx.AsyncClient()
    with respx.mock(assert_all_called=False) as mock:
        mock.post(BASE_URL + "views.open").mock(return_value=Response(200, json={"ok": True}))
        mock.post(BASE_URL + "chat.postEphemeral").mock(
            return_value=Response(200, json={"ok": True})
        )
        yield mock
    await app.state.http_client.aclose()


def url(cohort: Cohort, break_id: uuid.UUID) -> str:
    return f"/api/v1/admin/cohorts/{cohort.id}/attendance/breaks/{break_id}/warning"


def bearer(settings: Settings, user: User) -> dict[str, str]:
    token, _ = JWTService(settings).encode(str(user.id), "access", now=datetime.now(UTC))
    return {"Authorization": f"Bearer {token}"}


async def _staff(cohort: Cohort, codes: set[str], slack_id: str | None = None) -> User:
    user = await create_applicant()
    user.approve(now=datetime.now(UTC))
    await TortoiseUserRepository().save(user)
    employee = await give_permissions(user.id, codes, cohort_ids=(cohort.id,))
    if slack_id:
        await EmployeeModel.filter(id=employee.id).update(slack_member_id=slack_id)
    return user


async def _over_limit(
    cohort: Cohort,
    *,
    day: date = DAY,
    decision: WarningDecision = WarningDecision.PENDING,
    student_id: uuid.UUID | None = None,
    hours: int = 0,
) -> tuple[uuid.UUID, uuid.UUID]:
    """(휴식 id, 학생 id)"""
    if student_id is None:
        student = make_student(cohort_id=cohort.id, name="김수강")
        await TortoiseStudentRepository().add(student)
        student_id = student.id
    start = datetime.combine(day, AT.timetz()) - timedelta(hours=hours + 1)
    row = await AttendanceBreakModel.create(
        cohort_id=cohort.id,
        student_id=student_id,
        attend_date=day,
        kind=BreakKind.CAMERA_OFF,
        started_at=start,
        ended_at=start + timedelta(minutes=30),
        end_reason=BreakEndReason.RETURNED,
        minutes=30,
        over_limit_at=start + timedelta(minutes=15),
        warning_decision=decision,
    )
    await AttendanceHistoryModel.create(
        cohort_id=cohort.id,
        student_id=student_id,
        attend_date=day,
        type=HistoryType.BREAK_OVER_LIMIT,
        occurred_at=start + timedelta(minutes=15),
        attendance_break_id=row.id,
    )
    return row.id, student_id


# ---------------------------------------------------------------- 화면 API
async def test_decide_needs_login_and_manage_permission(
    client: AsyncClient, settings: Settings
) -> None:
    cohort = await create_cohort("WA", cohort_number=1)
    break_id, _ = await _over_limit(cohort)
    body = {"decision": "WARNED"}
    assert (await client.post(url(cohort, break_id), json=body)).status_code == 401
    reader = await _staff(cohort, {"attendance.monitor.read"})
    res = await client.post(url(cohort, break_id), json=body, headers=bearer(settings, reader))
    assert res.status_code == 403


async def test_second_warning_in_month_becomes_outing_target(
    client: AsyncClient, settings: Settings
) -> None:
    cohort = await create_cohort("WA", cohort_number=1)
    await AttendanceSettingsModel.create(cohort_id=cohort.id, slack_alerts_enabled=True)
    manager = bearer(settings, await _staff(cohort, {"attendance.monitor.manage"}))
    earlier, student_id = await _over_limit(cohort, day=DAY - timedelta(days=2))
    await AttendanceBreakModel.filter(id=earlier).update(
        warning_decision=WarningDecision.WARNED, decided_at=AT - timedelta(days=2)
    )
    break_id, _ = await _over_limit(cohort, student_id=student_id)

    res = await client.post(url(cohort, break_id), json={"decision": "WARNED"}, headers=manager)
    assert res.status_code == 200
    body = res.json()
    assert (body["decision"], body["monthly_warnings"], body["outing_target"]) == (
        "WARNED",
        2,
        True,
    )
    assert body["reason"].startswith("운영진에게 사전 공유 없이 휴식 제한 기준")
    row = await AttendanceBreakModel.get(id=break_id)
    assert row.decided_by_id is not None  # type: ignore[attr-defined]
    # 외출 처리 대상은 히스토리를 따로 만들지 않는다 (T94)
    assert (
        not await AttendanceHistoryModel.filter(attendance_break_id=break_id)
        .exclude(type=HistoryType.BREAK_OVER_LIMIT)
        .exists()
    )

    again = await client.post(
        url(cohort, break_id), json={"decision": "NO_SANCTION", "reason": "x"}, headers=manager
    )
    assert (again.status_code, again.json()["error"]["code"]) == (409, "warning_already_decided")


async def test_no_sanction_rules(client: AsyncClient, settings: Settings) -> None:
    cohort = await create_cohort("WA", cohort_number=1)
    manager = bearer(settings, await _staff(cohort, {"attendance.monitor.manage"}))
    break_id, _ = await _over_limit(cohort)
    past_id, _ = await _over_limit(cohort, day=DAY - timedelta(days=1))

    empty = await client.post(
        url(cohort, break_id), json={"decision": "NO_SANCTION", "reason": " "}, headers=manager
    )
    assert (empty.status_code, empty.json()["error"]["code"]) == (422, "warning_reason_required")
    long = await client.post(
        url(cohort, break_id),
        json={"decision": "NO_SANCTION", "reason": "가" * 1001},
        headers=manager,
    )
    assert long.status_code == 422
    past = await client.post(
        url(cohort, past_id), json={"decision": "NO_SANCTION", "reason": "공유"}, headers=manager
    )
    assert (past.status_code, past.json()["error"]["code"]) == (422, "warning_decision_closed")
    missing = await client.post(
        url(cohort, uuid.uuid4()), json={"decision": "WARNED"}, headers=manager
    )
    assert (missing.status_code, missing.json()["error"]["code"]) == (404, "warning_not_found")

    ok = await client.post(
        url(cohort, break_id),
        json={"decision": "NO_SANCTION", "reason": "사전 공유"},
        headers=manager,
    )
    assert ok.status_code == 200
    assert (ok.json()["reason"], ok.json()["outing_target"]) == ("사전 공유", False)


async def test_decision_requests_alert_update(client: AsyncClient, settings: Settings) -> None:
    cohort = await create_cohort("WA", cohort_number=1)
    await AttendanceSettingsModel.create(cohort_id=cohort.id, slack_alerts_enabled=True)
    manager = bearer(settings, await _staff(cohort, {"attendance.monitor.manage"}))
    break_id, _ = await _over_limit(cohort)
    history = await AttendanceHistoryModel.get(attendance_break_id=break_id)
    await AttendanceDeliveryModel.create(
        id="alert-1",
        cohort_id=cohort.id,
        kind=DeliveryKind.HISTORY_ALERT,
        channel="SLACK",
        history_id=history.id,
        delivery_revision=0,
        message={"notice": "BREAK_OVER_LIMIT"},
        status="SENT",
        due_at=AT,
        attempts=1,
        transitions=[],
        provider_channel_id=CHANNEL,
        provider_message_id="1.1",
    )
    res = await client.post(url(cohort, break_id), json={"decision": "WARNED"}, headers=manager)
    assert res.status_code == 200
    row = await AttendanceDeliveryModel.get(id="alert-1")
    assert row.update_due_at == AT


# ---------------------------------------------------------------- Slack 버튼
def signed(payload: dict[str, Any], *, secret: str = SECRET) -> dict[str, Any]:
    body = urlencode({"payload": json.dumps(payload, ensure_ascii=False)}).encode()
    timestamp = str(int(AT.timestamp()))
    digest = hmac.new(secret.encode(), b"v0:" + timestamp.encode() + b":" + body, hashlib.sha256)
    return {
        "content": body,
        "headers": {
            "Content-Type": "application/x-www-form-urlencoded",
            "X-Slack-Request-Timestamp": timestamp,
            "X-Slack-Signature": "v0=" + digest.hexdigest(),
        },
    }


def click(
    action: str, cohort: Cohort, break_id: uuid.UUID, *, user: str = MANAGER, team: str = TEAM
) -> dict[str, Any]:
    return {
        "type": "block_actions",
        "team": {"id": team},
        "user": {"id": user},
        "channel": {"id": CHANNEL},
        "trigger_id": "trigger-1",
        "actions": [{"action_id": action, "value": f"{cohort.id}:{break_id}"}],
    }


def submit(metadata: str, reason: str | None, *, user: str = MANAGER) -> dict[str, Any]:
    field = {"type": "plain_text_input", "value": reason}
    return {
        "type": "view_submission",
        "team": {"id": TEAM},
        "user": {"id": user},
        "view": {
            "callback_id": NO_SANCTION_CALLBACK,
            "private_metadata": metadata,
            "state": {"values": {REASON_BLOCK: {REASON_BLOCK: field}}},
        },
    }


def ephemeral_text(slack: respx.MockRouter, index: int = 0) -> str:
    text: str = parse_qs(slack.routes[1].calls[index].request.content.decode())["text"][0]
    return text


async def test_slack_rejects_bad_signature_and_other_team(
    client: AsyncClient, slack: respx.MockRouter
) -> None:
    cohort = await create_cohort("WA", cohort_number=1)
    payload = click(WARN_ACTION, cohort, uuid.uuid4())
    assert (await client.post(SLACK_URL, **signed(payload, secret="x"))).status_code == 401
    other = click(WARN_ACTION, cohort, uuid.uuid4(), team="T9")
    assert (await client.post(SLACK_URL, **signed(other))).status_code == 403
    assert not slack.calls


async def test_slack_warn_button_decides(client: AsyncClient, slack: respx.MockRouter) -> None:
    cohort = await create_cohort("WA", cohort_number=1)
    await _staff(cohort, {"attendance.monitor.manage"}, MANAGER)
    break_id, _ = await _over_limit(cohort)

    res = await client.post(SLACK_URL, **signed(click(WARN_ACTION, cohort, break_id)))
    assert (res.status_code, res.json()) == (200, {})
    row = await AttendanceBreakModel.get(id=break_id)
    assert row.warning_decision is WarningDecision.WARNED
    assert not slack.calls

    await client.post(SLACK_URL, **signed(click(NO_SANCTION_ACTION, cohort, break_id)))
    assert not slack.routes[0].called
    assert "이미 처리" in ephemeral_text(slack)


async def test_slack_without_permission_posts_ephemeral(
    client: AsyncClient, slack: respx.MockRouter
) -> None:
    cohort = await create_cohort("WA", cohort_number=1)
    await _staff(cohort, {"attendance.monitor.read"}, MANAGER)
    break_id, _ = await _over_limit(cohort)
    res = await client.post(SLACK_URL, **signed(click(WARN_ACTION, cohort, break_id)))
    assert res.status_code == 200
    assert "권한" in ephemeral_text(slack)
    row = await AttendanceBreakModel.get(id=break_id)
    assert row.warning_decision is WarningDecision.PENDING


async def test_slack_no_sanction_modal_then_submit(
    client: AsyncClient, slack: respx.MockRouter
) -> None:
    cohort = await create_cohort("WA", cohort_number=1)
    await _staff(cohort, {"attendance.monitor.manage"}, MANAGER)
    break_id, _ = await _over_limit(cohort)

    res = await client.post(SLACK_URL, **signed(click(NO_SANCTION_ACTION, cohort, break_id)))
    assert res.status_code == 200
    sent = parse_qs(slack.routes[0].calls[0].request.content.decode())
    view = json.loads(sent["view"][0])
    assert view["callback_id"] == NO_SANCTION_CALLBACK
    metadata = view["private_metadata"]

    empty = await client.post(SLACK_URL, **signed(submit(metadata, "  ")))
    assert empty.json()["response_action"] == "errors"
    assert empty.json()["errors"][REASON_BLOCK]
    other = await client.post(SLACK_URL, **signed(submit(metadata, "공유", user="U0X")))
    assert other.json()["response_action"] == "errors"
    broken = await client.post(SLACK_URL, **signed(submit("not-json", "공유")))
    assert broken.json()["response_action"] == "errors"

    done = await client.post(SLACK_URL, **signed(submit(metadata, "사전 공유")))
    assert (done.status_code, done.json()) == (200, {})
    row = await AttendanceBreakModel.get(id=break_id)
    assert (row.warning_decision, row.warning_reason) == (WarningDecision.NO_SANCTION, "사전 공유")
