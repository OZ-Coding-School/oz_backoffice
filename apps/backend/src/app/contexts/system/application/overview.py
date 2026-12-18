"""설정 › 외부 연결: 연결 6개의 상태·최근 성공/실패·환경 변수 (decisions T66).

- 상태는 화면을 열 때와 [다시 점검] 때 연결마다 가벼운 읽기 호출로 바로 확인한다
  (`IntegrationProbe`).
  같은 결과를 1분 동안 다시 쓴다(다시 점검은 새로 확인).
- 점검 호출도 클라이언트가 최근 성공·실패로 보고한다(`연결 점검`).
- 최근 성공·실패는 `integration_statuses`에서 읽는다.
- 환경 변수는 값을 주지 않고, 빠진 이름만 준다.
"""

import asyncio
import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Literal, Protocol

from app.contexts.system.domain.integrations import IntegrationStatus, IntegrationStatusRepository
from app.core.clock import Clock
from app.core.integration_status import integration_activity

logger = logging.getLogger(__name__)

IntegrationState = Literal["connected", "warning", "error", "not_configured", "test_mode"]
CACHE_TTL = timedelta(minutes=1)


@dataclass(frozen=True, slots=True)
class EnvCheck:
    driver: str | None  # 드라이버 환경 변수 값 (드라이버가 없는 연결은 None)
    missing: tuple[str, ...] = ()  # 이 드라이버에 필요한데 비어 있거나 형식이 틀린 이름


@dataclass(frozen=True, slots=True)
class ScopeCheck:
    name: Literal["mail", "meet", "drive"]
    ok: bool


@dataclass(frozen=True, slots=True)
class HolidayYear:
    year: int
    holiday_count: int
    synced_at: datetime


@dataclass(frozen=True, slots=True)
class ProbeResult:
    """점검 결과. 연결마다 쓰는 값만 채운다."""

    state: IntegrationState
    error: str | None = None  # 실패 사유 코드 (예: invalid_auth, http_401, timeout)
    workspace_name: str | None = None  # Slack
    workspace_matches: bool | None = None  # Slack: SLACK_WORKSPACE_ID와 같은지
    bot_name: str | None = None  # Slack·Discord
    guild_count: int | None = None  # Discord
    checked_target: str | None = None  # HRD: 확인에 쓴 기수 (예: "헬스케어 8기")
    scopes: tuple[ScopeCheck, ...] = ()  # Google 위임 범위
    holiday_years: tuple[HolidayYear, ...] = ()  # 공공데이터포털: 받은 해


class IntegrationProbe(Protocol):
    @property
    def kind(self) -> str: ...

    def env(self) -> EnvCheck: ...

    async def check(self) -> ProbeResult: ...


@dataclass(frozen=True, slots=True)
class IntegrationOverviewItem:
    kind: str
    probe: ProbeResult
    env: EnvCheck
    status: IntegrationStatus


@dataclass(frozen=True, slots=True)
class IntegrationOverview:
    checked_at: datetime
    items: list[IntegrationOverviewItem] = field(default_factory=list)


class IntegrationOverviewService:
    def __init__(
        self,
        probes: Sequence[IntegrationProbe],
        statuses: IntegrationStatusRepository,
        clock: Clock,
    ) -> None:
        self._probes = list(probes)
        self._statuses = statuses
        self._clock = clock
        self._cached: tuple[datetime, dict[str, ProbeResult]] | None = None
        self._lock = asyncio.Lock()

    async def overview(self, *, refresh: bool = False) -> IntegrationOverview:
        checked_at, results = await self._results(refresh=refresh)
        stored = {s.kind: s for s in await self._statuses.list_all()}
        return IntegrationOverview(
            checked_at=checked_at,
            items=[
                IntegrationOverviewItem(
                    kind=p.kind,
                    probe=results[p.kind],
                    env=p.env(),
                    status=stored.get(p.kind) or IntegrationStatus(kind=p.kind),
                )
                for p in self._probes
            ],
        )

    async def _results(self, *, refresh: bool) -> tuple[datetime, dict[str, ProbeResult]]:
        async with self._lock:
            now = self._clock.now()
            if not refresh and self._cached and now - self._cached[0] < CACHE_TTL:
                return self._cached
            with integration_activity("연결 점검"):
                found = await asyncio.gather(*(_safe_check(p) for p in self._probes))
            results = {p.kind: r for p, r in zip(self._probes, found, strict=True)}
            self._cached = (now, results)
            return self._cached


async def _safe_check(probe: IntegrationProbe) -> ProbeResult:
    """점검은 화면을 깨뜨리지 않는다. 예상하지 못한 예외도 오류 상태로 보여 준다."""
    try:
        return await probe.check()
    except Exception:
        logger.warning("외부 연결 점검 실패 (%s)", probe.kind, exc_info=True)
        return ProbeResult(state="error", error="check_failed")
