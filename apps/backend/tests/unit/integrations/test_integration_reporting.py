"""외부 클라이언트의 최근 성공·실패 보고 — 연결 문제만 실패로 (decisions T66)."""

from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
import requests
import respx
from google.auth import exceptions as auth_exceptions

from app.core.clock import FixedClock
from app.core.integration_status import IntegrationEvent, install_sink
from app.integrations.airtable.client import AirtableClient, AirtableError
from app.integrations.data_go_kr.holidays import URL as HOLIDAY_URL
from app.integrations.data_go_kr.holidays import DataGoKrHolidayClient
from app.integrations.discord.client import BASE_URL as DISCORD_URL
from app.integrations.discord.client import DiscordApiError, DiscordClient
from app.integrations.google.status import ReportingApi, google_failure
from app.integrations.hrd.client import URL as HRD_URL
from app.integrations.hrd.client import HrdClient
from app.integrations.slack.client import BASE_URL as SLACK_URL
from app.integrations.slack.client import SlackApiError, SlackWebClient
from app.shared.errors import ServiceUnavailableError

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 18, 1, 0, tzinfo=UTC)


class ListSink:
    def __init__(self) -> None:
        self.events: list[IntegrationEvent] = []

    def submit(self, event: IntegrationEvent) -> None:
        self.events.append(event)

    def summary(self) -> list[tuple[str, bool, str, str | None]]:
        return [(e.kind, e.ok, e.detail, e.error) for e in self.events]


@pytest.fixture
def sink() -> Iterator[ListSink]:
    s = ListSink()
    install_sink(s, clock=FixedClock(NOW))
    yield s
    install_sink(None)


async def _no_sleep(seconds: float) -> None:
    return None


# Slack


@respx.mock
async def test_slack_success_and_connection_failure(sink: ListSink) -> None:
    respx.post(SLACK_URL + "auth.test").respond(
        json={"ok": True, "team": "W", "team_id": "T1", "user_id": "U1", "user": "bot"}
    )
    async with httpx.AsyncClient() as http:
        client = SlackWebClient("xoxb", http, sleep=_no_sleep)
        await client.auth_test()
        respx.post(SLACK_URL + "auth.test").respond(json={"ok": False, "error": "invalid_auth"})
        with pytest.raises(SlackApiError):
            await client.auth_test()
    assert sink.summary() == [
        ("slack", True, "Slack auth.test", None),
        ("slack", False, "Slack auth.test", "invalid_auth"),
    ]


@respx.mock
async def test_slack_target_error_not_reported(sink: ListSink) -> None:
    respx.post(SLACK_URL + "chat.postMessage").respond(
        json={"ok": False, "error": "channel_not_found"}
    )
    async with httpx.AsyncClient() as http:
        with pytest.raises(SlackApiError):
            await SlackWebClient("xoxb", http, sleep=_no_sleep).call("chat.postMessage")
    assert sink.events == []


@respx.mock
async def test_slack_timeout(sink: ListSink) -> None:
    respx.post(SLACK_URL + "auth.test").mock(side_effect=httpx.ReadTimeout("slow"))
    async with httpx.AsyncClient() as http:
        with pytest.raises(SlackApiError) as info:
            await SlackWebClient("xoxb", http, sleep=_no_sleep).auth_test()
    assert info.value.error == "timeout"
    assert sink.summary() == [("slack", False, "Slack auth.test", "timeout")]


# Discord


@respx.mock
async def test_discord_reports_route_and_skips_target_errors(sink: ListSink) -> None:
    respx.get(DISCORD_URL + "/users/@me").respond(json={"id": "1", "username": "bot"})
    respx.post(DISCORD_URL + "/channels/123/messages").respond(403, json={"message": "Missing"})
    respx.get(DISCORD_URL + "/guilds/9").respond(401, json={"message": "401: Unauthorized"})
    async with httpx.AsyncClient() as http:
        client = DiscordClient("t", http, sleep=_no_sleep)
        await client.get_me()
        with pytest.raises(DiscordApiError):
            await client.request("POST", "/channels/123/messages", json={})
        with pytest.raises(DiscordApiError):
            await client.request("GET", "/guilds/9")
    assert sink.summary() == [
        ("discord", True, "Discord GET /users/@me", None),
        ("discord", False, "Discord GET /guilds/{id}", "http_401"),
    ]


@respx.mock
async def test_discord_network_error_keeps_original_exception(sink: ListSink) -> None:
    respx.get(DISCORD_URL + "/users/@me").mock(side_effect=httpx.ConnectError("down"))
    async with httpx.AsyncClient() as http:
        with pytest.raises(DiscordApiError) as info:
            await DiscordClient("t", http, sleep=_no_sleep).get_me()
    assert info.value.status == 0
    assert isinstance(info.value.__cause__, httpx.ConnectError)
    assert sink.summary() == [("discord", False, "Discord GET /users/@me", "network_error")]


# HRD-Net


@respx.mock
async def test_hrd_failure_codes(sink: ListSink) -> None:
    respx.get(HRD_URL).respond(500)
    async with httpx.AsyncClient() as http:
        with pytest.raises(ServiceUnavailableError):
            await HrdClient("key", http).trainees("AIG001", 1)
        respx.get(HRD_URL).respond(200, text="<html>not json</html>")
        with pytest.raises(ServiceUnavailableError):
            await HrdClient("key", http).trainees("AIG001", 1)
        respx.get(HRD_URL).respond(200, json={"returnJSON": '{"trneList": []}'})
        await HrdClient("key", http).trainees("AIG001", 1)
    assert sink.summary() == [
        ("hrd", False, "HRD-Net 출결 조회", "http_500"),
        ("hrd", False, "HRD-Net 출결 조회", "invalid_response"),
        ("hrd", True, "HRD-Net 출결 조회", None),
    ]


# 공공데이터포털


def _holiday_payload(code: str) -> dict[str, Any]:
    return {
        "response": {
            "header": {"resultCode": code, "resultMsg": "x"},
            "body": {"items": "", "totalCount": 0},
        }
    }


@respx.mock
async def test_data_go_kr_result_code_and_success(sink: ListSink) -> None:
    respx.get(HOLIDAY_URL).respond(200, json=_holiday_payload("30"))
    async with httpx.AsyncClient() as http:
        client = DataGoKrHolidayClient("key", http)
        with pytest.raises(ServiceUnavailableError):
            await client.fetch_year(2027)
        respx.get(HOLIDAY_URL).respond(200, json=_holiday_payload("00"))
        assert await client.fetch_year(2027) == []
    assert sink.summary() == [
        ("data_go_kr", False, "공휴일 조회 (2027년)", "result_30"),
        ("data_go_kr", True, "공휴일 조회 (2027년)", None),
    ]


# Airtable


class _Table:
    def __init__(self, error: Exception | None) -> None:
        self._error = error

    def first(self) -> dict[str, Any] | None:
        if self._error:
            raise self._error
        return {"id": "rec1"}


class _Api:
    def __init__(self, error: Exception | None) -> None:
        self._error = error

    def table(self, base_id: str, name: str) -> _Table:
        return _Table(self._error)


def _http_error(status: int) -> requests.HTTPError:
    response = requests.Response()
    response.status_code = status
    return requests.HTTPError(response=response)


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (None, ("airtable", True, "연결 점검", None)),
        (_http_error(401), ("airtable", False, "연결 점검", "http_401")),
        (_http_error(422), None),
        (requests.ConnectTimeout(), ("airtable", False, "연결 점검", "timeout")),
    ],
)
async def test_airtable_reporting(
    sink: ListSink, error: Exception | None, expected: tuple[str, bool, str, str | None] | None
) -> None:
    client = AirtableClient(token="pat", base_id="appB", api=_Api(error))  # type: ignore[arg-type]
    if error is None:
        assert await client.first_record_id("수강생") == "rec1"
    else:
        with pytest.raises(AirtableError):
            await client.first_record_id("수강생")
    assert sink.summary() == ([expected] if expected else [])


# Google


def test_google_failure_codes() -> None:
    from google.api_core import exceptions as api_exceptions

    # google 라이브러리 예외 생성자는 타입 표시가 없다
    make: Any = lambda cls: cls("x")  # noqa: E731
    assert google_failure(make(auth_exceptions.RefreshError)) == "delegation_failed"
    assert google_failure(make(auth_exceptions.TransportError)) == "network_error"
    assert google_failure(make(api_exceptions.DeadlineExceeded)) == "timeout"
    assert google_failure(make(api_exceptions.Unauthenticated)) == "http_401"
    assert google_failure(make(api_exceptions.NotFound)) is None
    assert google_failure(make(api_exceptions.ServiceUnavailable)) == "http_503"
    assert google_failure(ValueError("x")) is None


class _Spaces:
    async def create_space(self) -> str:
        return "spaces/1"

    async def end_active_conference(self) -> None:
        from google.api_core import exceptions as api_exceptions

        denied: Any = api_exceptions.PermissionDenied
        raise denied("no")


async def test_reporting_api_wraps_calls(sink: ListSink) -> None:
    api: Any = ReportingApi(_Spaces(), "Meet")
    assert await api.create_space() == "spaces/1"
    with pytest.raises(Exception, match="no"):
        await api.end_active_conference()
    assert sink.summary() == [
        ("google", True, "Meet create_space", None),
        ("google", False, "Meet end_active_conference", "http_403"),
    ]
