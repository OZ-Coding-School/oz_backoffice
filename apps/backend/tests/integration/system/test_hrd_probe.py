"""HRD-Net 연결 점검 대상 고르기 (decisions T66 보완).

진행 중 기수 중 최근에 시작한 기수부터 훈련생 목록을 조회하고, HRD가 그 회차가 없다고 하면
다음 기수로 넘어간다.
"""

import json
from datetime import date
from typing import Any

import httpx
import pytest
import respx
from pydantic import SecretStr

from app.composition.integration_probes import HrdProbe
from app.contexts.academy.domain.enums import CohortStatus
from app.contexts.academy.infrastructure.models import CohortModel
from app.core.config import Settings
from app.integrations.hrd.client import URL
from tests.factories.academy import create_cohort

pytestmark = pytest.mark.integration

NOT_FOUND = {"returnJSON": json.dumps(["해당 회차는 존재하지 않습니다."])}
FOUND = {"returnJSON": json.dumps({"trneList": []})}


async def ongoing(cohort_number: int, start: date) -> None:
    cohort = await create_cohort(cohort_number=cohort_number)
    await CohortModel.filter(id=cohort.id).update(status=CohortStatus.ONGOING, start_date=start)


def degree_of(request: httpx.Request) -> int:
    return int(request.url.params["srchTrprDegr"])


def probe(settings: Settings, http: httpx.AsyncClient) -> HrdProbe:
    keyed = settings.model_copy(update={"hrd_driver": "http", "hrd_api_key": SecretStr("k")})
    return HrdProbe(keyed, http)


def respond(by_degree: dict[int, Any]) -> respx.Route:
    def handler(request: httpx.Request) -> httpx.Response:
        value = by_degree[degree_of(request)]
        if isinstance(value, httpx.Response):
            return value
        return httpx.Response(200, json=value)

    return respx.get(URL).mock(side_effect=handler)


@respx.mock
async def test_skips_cohort_missing_on_hrd(settings: Settings) -> None:
    await ongoing(7, date(2026, 10, 1))
    await ongoing(8, date(2026, 11, 19))
    await ongoing(6, date(2026, 8, 1))
    route = respond({8: NOT_FOUND, 7: FOUND, 6: FOUND})
    async with httpx.AsyncClient() as http:
        result = await probe(settings, http).check()
    assert result.state == "connected"
    assert result.checked_target is not None
    assert result.checked_target.endswith("7기")
    assert [degree_of(c.request) for c in route.calls] == [8, 7]


@respx.mock
async def test_request_failure_stops_at_first_cohort(settings: Settings) -> None:
    await ongoing(8, date(2026, 11, 19))
    await ongoing(7, date(2026, 10, 1))
    route = respond({8: httpx.Response(500), 7: FOUND})
    async with httpx.AsyncClient() as http:
        result = await probe(settings, http).check()
    assert result.state == "error"
    assert result.error == "request_failed"
    assert route.call_count == 1


@respx.mock
async def test_all_cohorts_missing_on_hrd(settings: Settings) -> None:
    await ongoing(8, date(2026, 11, 19))
    await ongoing(7, date(2026, 10, 1))
    respond({8: NOT_FOUND, 7: NOT_FOUND})
    async with httpx.AsyncClient() as http:
        result = await probe(settings, http).check()
    assert result.state == "warning"
    assert result.error == "course_not_found"
    assert result.checked_target is not None
    assert result.checked_target.endswith("8기")


async def test_no_ongoing_cohort(settings: Settings) -> None:
    await create_cohort()
    async with httpx.AsyncClient() as http:
        result = await probe(settings, http).check()
    assert result.state == "warning"
    assert result.error == "no_target"
