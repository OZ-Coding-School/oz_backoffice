"""Slack Events API 수신 (AT-10, decisions T17·T52): 서명·팀·url_verification·저장."""

import hashlib
import hmac
import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fakeredis import FakeAsyncRedis
from fastapi import FastAPI
from httpx import AsyncClient
from pydantic import SecretStr

from app.contexts.academy.domain.entities import StudentAttendanceLink
from app.contexts.academy.domain.enums import CohortStatus, ZepNicknameSource
from app.contexts.academy.infrastructure.models import CohortModel
from app.contexts.academy.infrastructure.repositories import TortoiseStudentRepository
from app.contexts.attendance.domain.enums import HistoryType
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.attendance.infrastructure.models import (
    AttendanceHistoryModel,
    AttendancePresenceModel,
)
from app.contexts.attendance.infrastructure.repositories import (
    TortoiseAttendanceSettingsRepository,
)
from app.core.clock import FixedClock
from app.core.config import Settings
from app.core.dependencies import get_app_settings
from tests.factories.academy import create_cohort, make_student

pytestmark = pytest.mark.api

URL = "/api/v1/integrations/slack/events"
SECRET = "test-signing-secret"
TEAM = "T0OZ"
CHANNEL = "CZEPLOG"
AT = datetime(2026, 12, 14, 1, 20, tzinfo=UTC)  # 월요일 10:20 KST
NICK = "OZ_01_김오즈"


@pytest.fixture(autouse=True)
def configured(app: FastAPI, settings: Settings) -> Iterator[None]:
    values = settings.model_copy(
        update={"slack_signing_secret": SecretStr(SECRET), "slack_workspace_id": TEAM}
    )
    app.dependency_overrides[get_app_settings] = lambda: values
    app.state.clock = FixedClock(AT + timedelta(seconds=3))
    yield
    app.dependency_overrides.pop(get_app_settings)


def signed(
    payload: dict[str, Any], *, secret: str = SECRET, sent_at: datetime = AT
) -> dict[str, Any]:
    body = json.dumps(payload, ensure_ascii=False).encode()
    timestamp = str(int(sent_at.timestamp()))
    digest = hmac.new(secret.encode(), b"v0:" + timestamp.encode() + b":" + body, hashlib.sha256)
    return {
        "content": body,
        "headers": {
            "Content-Type": "application/json",
            "X-Slack-Request-Timestamp": timestamp,
            "X-Slack-Signature": "v0=" + digest.hexdigest(),
        },
    }


def message(text: str, *, at: datetime = AT, team: str = TEAM, **event: Any) -> dict[str, Any]:
    return {
        "type": "event_callback",
        "team_id": team,
        "event_id": "Ev1",
        "event": {
            "type": "message",
            "channel": CHANNEL,
            "ts": f"{at.timestamp():.6f}",
            "text": text,
        }
        | event,
    }


def camera_on(nickname: str = NICK) -> str:
    return f":camera: *{nickname}* 님의 카메라가 on 되었습니다"


async def _watched_student(*, alerts: bool = False) -> None:
    cohort = await create_cohort(code="OZ")
    student = make_student(cohort_id=cohort.id, name="김오즈")
    repo = TortoiseStudentRepository()
    await repo.add(student)
    await repo.save_attendance_link(
        student.id,
        StudentAttendanceLink(zep_nickname=NICK, zep_nickname_source=ZepNicknameSource.MANUAL),
    )
    await CohortModel.filter(id=cohort.id).update(status=CohortStatus.ONGOING)
    await TortoiseAttendanceSettingsRepository().add(
        AttendanceSettings(
            cohort_id=cohort.id, zep_log_channel_id=CHANNEL, slack_alerts_enabled=alerts
        )
    )


async def test_url_verification(client: AsyncClient) -> None:
    res = await client.post(URL, **signed({"type": "url_verification", "challenge": "abc"}))
    assert res.status_code == 200
    assert res.json() == {"ok": True, "challenge": "abc"}


async def test_bad_signature_is_401(client: AsyncClient) -> None:
    res = await client.post(URL, **signed({"type": "url_verification"}, secret="wrong"))
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "slack_signature_invalid"
    old = signed({"type": "url_verification"}, sent_at=AT - timedelta(minutes=10))
    assert (await client.post(URL, **old)).status_code == 401


async def test_other_workspace_is_403(client: AsyncClient) -> None:
    res = await client.post(URL, **signed(message(camera_on(), team="TOTHER")))
    assert res.status_code == 403
    assert res.json()["error"]["code"] == "slack_workspace_mismatch"


async def test_message_is_judged_and_saved(
    app: FastAPI, client: AsyncClient, fake_redis: FakeAsyncRedis
) -> None:
    await _watched_student()
    res = await client.post(URL, **signed(message(camera_on())))
    assert res.status_code == 200
    assert res.json() == {"ok": True}
    presence = await AttendancePresenceModel.get()
    assert (presence.online, presence.camera_on, presence.ready_at) == (True, True, AT)
    histories = await AttendanceHistoryModel.all().order_by("type")
    # 입장 메시지 없이 카메라가 켜져 최초 입실·수강 준비 완료, 10:10 유예 뒤라 ZEP 입실 지연
    assert [h.type for h in histories] == [
        HistoryType.FIRST_ENTRY,
        HistoryType.READY,
        HistoryType.ZEP_LATE_ENTRY,
    ]
    assert await fake_redis.zcard("oz:attendance:due") == 1
    # Slack 재시도(같은 메시지)는 순서 규칙으로 걸러진다
    again = await client.post(URL, **signed(message(camera_on())))
    assert again.status_code == 200
    assert await AttendanceHistoryModel.all().count() == 3
    assert app.state.attendance_alerts.kicks == 0  # Slack 운영진 알림이 꺼져 있음


async def test_check_history_kicks_alert_sender_when_enabled(
    app: FastAPI, client: AsyncClient
) -> None:
    await _watched_student(alerts=True)
    assert (await client.post(URL, **signed(message(camera_on())))).status_code == 200
    assert app.state.attendance_alerts.kicks == 1
    later = AT + timedelta(minutes=1)
    off = f":camera: *{NICK}* 님의 카메라가 off 되었습니다"
    res = await client.post(URL, **signed(message(off, at=later), sent_at=later))
    assert res.status_code == 200
    assert app.state.attendance_alerts.kicks == 1  # 확인 필요 히스토리가 없으면 깨우지 않음


@pytest.mark.parametrize(
    "event",
    [
        {"subtype": "message_changed"},
        {"subtype": "channel_join"},
        {"channel": "COTHER"},
        {"text": "오늘 공지입니다"},
        {"text": camera_on("강사_홍길동")},
    ],
    ids=["changed", "join", "other-channel", "not-zep", "unknown-nickname"],
)
async def test_ignored_messages_are_accepted(client: AsyncClient, event: dict[str, Any]) -> None:
    await _watched_student()
    payload = message(camera_on())
    payload["event"] |= event
    res = await client.post(URL, **signed(payload))
    assert res.status_code == 200
    assert await AttendancePresenceModel.all().count() == 0


async def test_bot_message_subtype_is_accepted(client: AsyncClient) -> None:
    await _watched_student()
    res = await client.post(URL, **signed(message(camera_on(), subtype="bot_message", bot_id="B1")))
    assert res.status_code == 200
    assert await AttendancePresenceModel.all().count() == 1
