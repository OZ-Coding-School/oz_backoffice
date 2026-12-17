"""Slack 인터랙션 수신 (AT-13b-1, decisions T58 ③): 서명·팀·버튼 → 사유 창 → 처리."""

import hashlib
import hmac
import json
import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, date, datetime
from typing import Any
from urllib.parse import parse_qs, urlencode

import httpx
import pytest
import respx
from fastapi import FastAPI
from httpx import AsyncClient, Response
from pydantic import SecretStr

from app.contexts.academy.domain.entities import Cohort, Student
from app.contexts.academy.infrastructure.repositories import TortoiseStudentRepository
from app.contexts.attendance.domain.alerts import (
    ACTION_BREAK,
    ACTION_NO_CORRECTION,
    CHECK_CALLBACK,
)
from app.contexts.attendance.domain.enums import BreakKind, HistoryType
from app.contexts.attendance.domain.state import HistoryDraft, IntervalRow, Presence, SlackRef
from app.contexts.attendance.infrastructure.models import (
    AttendanceBreakModel,
    AttendanceHistoryModel,
)
from app.contexts.attendance.infrastructure.repositories import TortoiseZepRecordStore
from app.contexts.identity.infrastructure.repositories import TortoiseUserRepository
from app.contexts.organization.infrastructure.models import EmployeeModel
from app.core.clock import FixedClock
from app.core.config import Settings
from app.core.dependencies import get_app_settings
from app.integrations.slack.client import BASE_URL
from app.shared.time import KST
from tests.factories.academy import create_cohort, make_student
from tests.factories.access import give_permissions
from tests.factories.staff_review import create_applicant

pytestmark = pytest.mark.api

URL = "/api/v1/integrations/slack/interactions"
SECRET = "test-signing-secret"
TEAM = "T0OZ"
CHANNEL = "CALERT"
MANAGER = "U0MANAGER"
DAY = date(2026, 12, 10)
AT = datetime(2026, 12, 10, 6, 0, tzinfo=UTC)  # 15:00 KST


def kst(hour: int, minute: int = 0) -> datetime:
    return datetime(DAY.year, DAY.month, DAY.day, hour, minute, tzinfo=KST)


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
    action: str, cohort: Cohort, history_id: uuid.UUID, *, user: str = MANAGER, team: str = TEAM
) -> dict[str, Any]:
    return {
        "type": "block_actions",
        "team": {"id": team},
        "user": {"id": user},
        "channel": {"id": CHANNEL},
        "trigger_id": "trigger-1",
        "actions": [{"action_id": action, "value": f"{cohort.id}:{history_id}"}],
    }


def submit(metadata: str, memo: str | None, *, user: str = MANAGER) -> dict[str, Any]:
    return {
        "type": "view_submission",
        "team": {"id": TEAM},
        "user": {"id": user},
        "view": {
            "callback_id": CHECK_CALLBACK,
            "private_metadata": metadata,
            "state": {"values": {"memo": {"memo": {"type": "plain_text_input", "value": memo}}}},
        },
    }


async def _manager(cohort: Cohort, codes: set[str] | None = None) -> None:
    user = await create_applicant()
    user.approve(now=datetime.now(UTC))
    await TortoiseUserRepository().save(user)
    employee = await give_permissions(
        user.id, codes or {"attendance.monitor.manage"}, cohort_ids=(cohort.id,)
    )
    await EmployeeModel.filter(id=employee.id).update(slack_member_id=MANAGER)


async def _reentry(cohort: Cohort) -> tuple[Student, uuid.UUID]:
    student = make_student(cohort_id=cohort.id, name="김수강")
    await TortoiseStudentRepository().add(student)
    exit_ = IntervalRow(
        id=uuid.uuid4(),
        kind=BreakKind.ZEP_EXIT,
        started_at=kst(14),
        start=SlackRef("1.1", "퇴장"),
        ended_at=kst(14, 30),
        end=SlackRef("2.2", "입장"),
        minutes=30,
    )
    await TortoiseZepRecordStore().save_zep(
        cohort.id,
        student.id,
        DAY,
        presence=Presence(online=True, online_at=kst(14, 30), ready_at=kst(9, 55)),
        breaks=[exit_],
        histories=[
            HistoryDraft(HistoryType.READY, kst(9, 55), False),
            HistoryDraft(HistoryType.REENTRY, kst(14, 30), False, exit_.id, SlackRef("3.3", "재")),
            HistoryDraft(HistoryType.EXIT_OVER_LIMIT, kst(14, 20), True, exit_.id),
        ],
    )
    history = await AttendanceHistoryModel.get(
        student_id=student.id, type=HistoryType.EXIT_OVER_LIMIT
    )
    return student, history.id


async def test_rejects_bad_signature_and_other_team(
    client: AsyncClient, slack: respx.MockRouter
) -> None:
    cohort = await create_cohort("SI", cohort_number=1)
    payload = click(ACTION_NO_CORRECTION, cohort, uuid.uuid4())
    res = await client.post(URL, **signed(payload, secret="wrong"))
    assert res.status_code == 401
    other = click(ACTION_NO_CORRECTION, cohort, uuid.uuid4(), team="T9")
    res = await client.post(URL, **signed(other))
    assert res.status_code == 403
    assert not slack.calls


async def test_button_without_permission_posts_ephemeral(
    client: AsyncClient, slack: respx.MockRouter
) -> None:
    cohort = await create_cohort("SI", cohort_number=1)
    _, history_id = await _reentry(cohort)
    await _manager(cohort, {"attendance.monitor.read"})

    res = await client.post(URL, **signed(click(ACTION_NO_CORRECTION, cohort, history_id)))
    assert (res.status_code, res.json()) == (200, {})
    assert not slack.routes[0].called
    note = parse_qs(slack.routes[1].calls[0].request.content.decode())
    assert note["user"] == [MANAGER]
    assert "권한" in note["text"][0]


async def test_break_button_opens_modal_and_submit_checks(
    client: AsyncClient, slack: respx.MockRouter
) -> None:
    cohort = await create_cohort("SI", cohort_number=1)
    _, history_id = await _reentry(cohort)
    await _manager(cohort)

    res = await client.post(URL, **signed(click(ACTION_BREAK, cohort, history_id)))
    assert res.status_code == 200
    sent = parse_qs(slack.routes[0].calls[0].request.content.decode())
    view = json.loads(sent["view"][0])
    assert view["callback_id"] == CHECK_CALLBACK
    assert "김수강" in json.dumps(view, ensure_ascii=False)

    empty = await client.post(URL, **signed(submit(view["private_metadata"], "  ")))
    assert empty.json()["response_action"] == "errors"
    assert empty.json()["errors"]["memo"]

    done = await client.post(URL, **signed(submit(view["private_metadata"], "화장실")))
    assert (done.status_code, done.json()) == (200, {})
    row = await AttendanceHistoryModel.get(id=history_id)
    assert (row.check_status, row.check_result, row.memo) == ("DONE", "NO_CORRECTION", "화장실")
    assert await AttendanceBreakModel.filter(counted_as_break=True).count() == 1

    again = await client.post(URL, **signed(click(ACTION_NO_CORRECTION, cohort, history_id)))
    assert again.status_code == 200
    assert len(slack.routes[0].calls) == 1  # 이미 처리했으면 창을 열지 않는다
    assert "이미 처리" in parse_qs(slack.routes[1].calls[0].request.content.decode())["text"][0]


async def test_action_not_allowed_for_type(client: AsyncClient, slack: respx.MockRouter) -> None:
    cohort = await create_cohort("SI", cohort_number=1)
    _, history_id = await _reentry(cohort)
    await _manager(cohort)

    res = await client.post(URL, **signed(click(ACTION_NO_CORRECTION, cohort, history_id)))
    assert res.status_code == 200
    assert not slack.routes[0].called
    text = parse_qs(slack.routes[1].calls[0].request.content.decode())["text"][0]
    assert "고를 수 없는" in text


async def test_submit_rechecks_permission(client: AsyncClient, slack: respx.MockRouter) -> None:
    cohort = await create_cohort("SI", cohort_number=1)
    _, history_id = await _reentry(cohort)
    await _manager(cohort)
    await client.post(URL, **signed(click(ACTION_BREAK, cohort, history_id)))
    view = json.loads(parse_qs(slack.routes[0].calls[0].request.content.decode())["view"][0])

    other = await client.post(URL, **signed(submit(view["private_metadata"], "확인", user="U0X")))
    assert other.json()["response_action"] == "errors"
    broken = await client.post(URL, **signed(submit("not-json", "확인")))
    assert broken.json()["response_action"] == "errors"
    row = await AttendanceHistoryModel.get(id=history_id)
    assert row.check_status == "PENDING"
