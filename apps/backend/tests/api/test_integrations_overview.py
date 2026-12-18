"""설정 › 외부 연결 API (decisions T66). 최고 관리자만."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime

import httpx
import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from app.cli import create_super_admin
from app.contexts.identity.domain.entities import User
from app.contexts.identity.infrastructure.repositories import TortoiseUserRepository
from app.contexts.system.application.overview import (
    EnvCheck,
    HolidayYear,
    IntegrationProbe,
    ProbeResult,
    ScopeCheck,
)
from app.contexts.system.infrastructure.repositories import TortoiseIntegrationStatusRepository
from app.core.config import Settings
from app.core.security import JWTService
from tests.factories.access import give_permissions
from tests.factories.staff_review import create_applicant

pytestmark = pytest.mark.api

API = "/api/v1/admin/integrations"
SYNCED = datetime(2026, 12, 17, 18, 0, tzinfo=UTC)


def bearer(settings: Settings, user: User) -> dict[str, str]:
    token, _ = JWTService(settings).encode(str(user.id), "access", now=datetime.now(UTC))
    return {"Authorization": f"Bearer {token}"}


class FakeProbe:
    def __init__(self, kind: str, result: ProbeResult, env: EnvCheck) -> None:
        self.kind = kind
        self._result = result
        self._env = env
        self.calls = 0

    def env(self) -> EnvCheck:
        return self._env

    async def check(self) -> ProbeResult:
        self.calls += 1
        return self._result


@pytest.fixture
async def probes(app: FastAPI) -> AsyncIterator[list[FakeProbe]]:
    """lifespan을 돌리지 않으므로 공유 HTTP 클라이언트와 점검 목록을 직접 둔다."""
    app.state.http_client = httpx.AsyncClient()
    items = [
        FakeProbe(
            "slack",
            ProbeResult(
                state="connected", workspace_name="W", workspace_matches=True, bot_name="bot"
            ),
            EnvCheck(driver="slack"),
        ),
        FakeProbe(
            "google",
            ProbeResult(
                state="error",
                error="delegation_failed",
                scopes=(ScopeCheck("mail", True), ScopeCheck("drive", False)),
            ),
            EnvCheck(driver="gmail · google", missing=("MEET_RECORDINGS_FOLDER_ID",)),
        ),
        FakeProbe(
            "data_go_kr",
            ProbeResult(state="test_mode", holiday_years=(HolidayYear(2026, 15, SYNCED),)),
            EnvCheck(driver="fixed"),
        ),
    ]

    def factory(http: httpx.AsyncClient) -> list[IntegrationProbe]:
        return list(items)

    app.state.integration_probe_factory = factory
    yield items
    await app.state.http_client.aclose()


async def test_permissions(
    client: AsyncClient, settings: Settings, probes: list[FakeProbe]
) -> None:
    assert (await client.get(API)).status_code == 401
    staff = await create_applicant()
    staff.approve(now=datetime.now(UTC))
    await TortoiseUserRepository().save(staff)
    await give_permissions(staff.id, {"attendance.settings.manage", "org.manage"})
    headers = bearer(settings, staff)
    assert (await client.get(API, headers=headers)).status_code == 403
    assert (await client.post(API + "/check", headers=headers)).status_code == 403
    assert probes[0].calls == 0


async def test_overview_and_check(
    client: AsyncClient, settings: Settings, probes: list[FakeProbe]
) -> None:
    admin = bearer(
        settings, (await create_super_admin("boss@nextrunners.co.kr", settings=settings)).user
    )
    repo = TortoiseIntegrationStatusRepository()
    await repo.save_failure("google", SYNCED, "녹화·전사 정리 · 멘토링", "delegation_failed")

    body = (await client.get(API, headers=admin)).json()
    assert [i["kind"] for i in body["items"]] == ["slack", "google", "data_go_kr"]
    slack, google, holidays = body["items"]
    assert slack["state"] == "connected"
    assert slack["details"]["workspace_name"] == "W"
    assert slack["last_success"] is None
    assert slack["last_failure"] is None
    assert google["error"] == "delegation_failed"
    assert google["details"]["scopes"] == [
        {"name": "mail", "ok": True},
        {"name": "drive", "ok": False},
    ]
    assert google["env"] == {"driver": "gmail · google", "missing": ["MEET_RECORDINGS_FOLDER_ID"]}
    assert google["last_failure"]["detail"] == "녹화·전사 정리 · 멘토링"
    assert google["last_failure"]["error"] == "delegation_failed"
    assert holidays["details"]["holiday_years"][0]["holiday_count"] == 15

    await client.get(API, headers=admin)  # 1분 안은 다시 점검하지 않는다
    assert probes[0].calls == 1
    assert (await client.post(API + "/check", headers=admin)).status_code == 200
    assert probes[0].calls == 2
