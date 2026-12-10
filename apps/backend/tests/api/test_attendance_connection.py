"""출결 감시 봇 연결 상태·디렉터리 API (AT-2, decisions T5·T9·T10)."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime

import httpx
import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from app.cli import create_super_admin
from app.contexts.attendance.application.connection import AttendanceConnectionService
from app.contexts.attendance.domain.messaging import (
    DirectoryChannel,
    DirectoryMember,
    SlackIdentity,
)
from app.contexts.attendance.presentation.connection_router import get_connection_service
from app.contexts.identity.domain.entities import User
from app.contexts.identity.infrastructure.repositories import TortoiseUserRepository
from app.core.config import Settings
from app.core.security import JWTService
from tests.factories.academy import create_cohort
from tests.factories.access import give_permissions
from tests.factories.staff_review import create_applicant

pytestmark = pytest.mark.api

API = "/api/v1/admin/attendance"


def bearer(settings: Settings, user: User) -> dict[str, str]:
    token, _ = JWTService(settings).encode(str(user.id), "access", now=datetime.now(UTC))
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
async def http_client(app: FastAPI) -> AsyncIterator[None]:
    """lifespan을 돌리지 않으므로 공유 HTTP 클라이언트를 직접 둔다."""
    app.state.http_client = httpx.AsyncClient()
    yield
    await app.state.http_client.aclose()


@pytest.fixture
async def admin(settings: Settings) -> dict[str, str]:
    result = await create_super_admin("boss@nextrunners.co.kr", settings=settings)
    return bearer(settings, result.user)


async def _staff(settings: Settings, codes: set[str]) -> dict[str, str]:
    user = await create_applicant()
    user.approve(now=datetime.now(UTC))
    await TortoiseUserRepository().save(user)
    await give_permissions(user.id, codes, cohort_ids=((await create_cohort()).id,))
    return bearer(settings, user)


PATHS = ("/connection", "/slack/channels", "/slack/members", "/discord/guilds/10/channels")


@pytest.mark.usefixtures("http_client")
async def test_permissions(client: AsyncClient, settings: Settings) -> None:
    for path in PATHS:
        assert (await client.get(API + path)).status_code == 401
    other = await _staff(settings, {"mentoring.settings.read"})
    reader = await _staff(settings, {"attendance.settings.read"})  # 기수 담당이어도 된다
    for path in PATHS:
        assert (await client.get(API + path, headers=other)).status_code == 403
        assert (await client.get(API + path, headers=reader)).status_code == 200, path


@pytest.mark.usefixtures("http_client")
async def test_console_driver_by_default(client: AsyncClient, admin: dict[str, str]) -> None:
    body = (await client.get(API + "/connection", headers=admin)).json()
    assert body["slack"]["state"] == "console"
    assert body["discord"]["state"] == "console"
    assert "token" not in str(body).lower()
    for path in PATHS[1:]:
        assert (await client.get(API + path, headers=admin)).json() == {"items": []}
    bad = await client.get(API + "/discord/guilds/abc/channels", headers=admin)
    assert bad.status_code == 422


class _Slack:
    async def identity(self) -> SlackIdentity:
        return SlackIdentity(team_id="T1", team_name="오즈", bot_name="zep-bot")

    async def channels(self) -> list[DirectoryChannel]:
        return [DirectoryChannel(id="C1", name="zep-log", is_private=False, is_member=False)]

    async def members(self) -> list[DirectoryMember]:
        return [DirectoryMember(id="U1", name="김조교", real_name="김조교")]

    async def channel(self, channel_id: str) -> DirectoryChannel | None:
        return None

    async def create_private_channel(self, name: str) -> DirectoryChannel:
        return DirectoryChannel(id="C0NEW00001", name=name, is_private=True)

    async def invite(self, channel_id: str, user_ids: list[str]) -> dict[str, str]:
        return {}


class _Discord:
    async def bot_name(self) -> str:
        return "출결 봇"

    async def guild_count(self) -> int:
        return 2

    async def text_channels(self, guild_id: str) -> list[DirectoryChannel]:
        return [DirectoryChannel(id="55", name="출결-안내")]

    async def guild_name(self, guild_id: str) -> str | None:
        return None

    async def guild_members(self, guild_id: str) -> list[DirectoryMember]:
        return []

    async def send_direct_message(self, user_id: str, content: str) -> None:
        return None


async def test_connected_and_directories(
    client: AsyncClient, app: FastAPI, admin: dict[str, str]
) -> None:
    app.dependency_overrides[get_connection_service] = lambda: AttendanceConnectionService(
        slack_state="ready",
        slack=_Slack(),
        expected_team_id="T1",
        discord_state="ready",
        discord=_Discord(),
    )
    body = (await client.get(API + "/connection", headers=admin)).json()
    assert body["slack"] == {
        "state": "connected",
        "team_id": "T1",
        "team_name": "오즈",
        "bot_name": "zep-bot",
        "team_matches": True,
        "error": None,
    }
    assert body["discord"] == {
        "state": "connected",
        "bot_name": "출결 봇",
        "guild_count": 2,
        "error": None,
    }
    channels = (await client.get(API + "/slack/channels", headers=admin)).json()
    assert channels == {
        "items": [{"id": "C1", "name": "zep-log", "is_private": False, "is_member": False}]
    }
    members = (await client.get(API + "/slack/members", headers=admin)).json()
    assert members["items"][0]["id"] == "U1"
    discord = (await client.get(API + "/discord/guilds/10/channels", headers=admin)).json()
    assert discord["items"][0] == {
        "id": "55",
        "name": "출결-안내",
        "is_private": False,
        "is_member": True,
    }


async def test_not_configured_returns_503(
    client: AsyncClient, app: FastAPI, admin: dict[str, str]
) -> None:
    app.dependency_overrides[get_connection_service] = lambda: AttendanceConnectionService(
        slack_state="not_configured",
        slack=None,
        expected_team_id="",
        discord_state="not_configured",
        discord=None,
    )
    status = (await client.get(API + "/connection", headers=admin)).json()
    assert status["slack"]["state"] == status["discord"]["state"] == "not_configured"
    response = await client.get(API + "/slack/channels", headers=admin)
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "slack_not_configured"
    response = await client.get(API + "/discord/guilds/10/channels", headers=admin)
    assert response.json()["error"]["code"] == "discord_not_configured"
