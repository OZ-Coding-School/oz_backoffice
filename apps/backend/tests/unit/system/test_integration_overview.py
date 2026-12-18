"""설정 › 외부 연결 조회 (decisions T66)."""

from datetime import UTC, datetime, timedelta

import pytest

from app.contexts.system.application.overview import (
    EnvCheck,
    IntegrationOverviewService,
    ProbeResult,
)
from app.contexts.system.domain.integrations import IntegrationStatus
from app.core.clock import FixedClock
from app.core.integration_status import current_activity

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 18, 1, 0, tzinfo=UTC)


class FakeProbe:
    def __init__(self, kind: str, result: ProbeResult | Exception) -> None:
        self.kind = kind
        self.result = result
        self.calls = 0
        self.activities: list[str | None] = []

    def env(self) -> EnvCheck:
        return EnvCheck(driver="real", missing=("X",))

    async def check(self) -> ProbeResult:
        self.calls += 1
        self.activities.append(current_activity())
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


class FakeStatuses:
    async def list_all(self) -> list[IntegrationStatus]:
        return [IntegrationStatus(kind="slack", last_success_at=NOW, last_success_detail="ok")]

    async def save_success(self, kind: str, at: datetime, detail: str) -> None: ...

    async def save_failure(self, kind: str, at: datetime, detail: str, error: str) -> None: ...


async def test_overview_order_status_cache_and_refresh() -> None:
    slack = FakeProbe("slack", ProbeResult(state="connected", workspace_name="W"))
    broken = FakeProbe("discord", RuntimeError("boom"))
    clock = FixedClock(NOW)
    service = IntegrationOverviewService([slack, broken], FakeStatuses(), clock)

    first = await service.overview()
    assert [i.kind for i in first.items] == ["slack", "discord"]
    assert first.items[0].probe.workspace_name == "W"
    assert first.items[0].status.last_success_detail == "ok"
    assert first.items[1].probe == ProbeResult(state="error", error="check_failed")
    assert first.items[1].status == IntegrationStatus(kind="discord")
    assert first.items[1].env.missing == ("X",)
    assert slack.activities == ["연결 점검"]

    clock.set(NOW + timedelta(seconds=59))
    assert (await service.overview()).checked_at == NOW  # 1분 안은 다시 쓴다
    assert slack.calls == 1

    again = await service.overview(refresh=True)
    assert again.checked_at == NOW + timedelta(seconds=59)
    assert slack.calls == 2

    clock.set(NOW + timedelta(minutes=3))
    await service.overview()
    assert slack.calls == 3
