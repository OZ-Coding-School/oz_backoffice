"""외부 연결 보고 (decisions T66)."""

from collections.abc import Iterator
from datetime import UTC, datetime

import httpx
import pytest

from app.core.clock import FixedClock
from app.core.integration_status import (
    IntegrationEvent,
    current_activity,
    exception_failure,
    http_failure,
    install_sink,
    integration_activity,
    report_failure,
    report_success,
    with_activity,
)

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 18, 1, 0, tzinfo=UTC)


class ListSink:
    def __init__(self) -> None:
        self.events: list[IntegrationEvent] = []

    def submit(self, event: IntegrationEvent) -> None:
        self.events.append(event)


@pytest.fixture
def sink() -> Iterator[ListSink]:
    s = ListSink()
    install_sink(s, clock=FixedClock(NOW))
    yield s
    install_sink(None)


def test_no_sink_is_noop() -> None:
    install_sink(None)
    report_success("slack", "Slack auth.test")  # 아무 일도 없다
    report_failure("slack", "Slack auth.test", "invalid_auth")


def test_default_detail_and_activity(sink: ListSink) -> None:
    report_success("slack", "Slack auth.test")
    with integration_activity("명단 동기화 · 학사"):
        assert current_activity() == "명단 동기화 · 학사"
        report_failure("airtable", "Airtable 읽기", "http_401")
    assert current_activity() is None
    assert [(e.kind, e.ok, e.detail, e.error, e.at) for e in sink.events] == [
        ("slack", True, "Slack auth.test", None, NOW),
        ("airtable", False, "명단 동기화 · 학사", "http_401", NOW),
    ]


def test_detail_and_error_truncated(sink: ListSink) -> None:
    report_failure("hrd", "가" * 300, "e" * 300)
    assert len(sink.events[0].detail) == 200
    assert len(sink.events[0].error or "") == 100


@pytest.mark.parametrize(
    ("status", "forbidden", "expected"),
    [
        (401, True, "http_401"),
        (403, True, "http_403"),
        (403, False, None),
        (404, True, None),
        (400, True, None),
        (429, True, "rate_limited"),
        (500, True, "http_500"),
        (503, False, "http_503"),
    ],
)
def test_http_failure(status: int, forbidden: bool, expected: str | None) -> None:
    assert http_failure(status, forbidden_is_connection=forbidden) == expected


def test_exception_failure() -> None:
    assert exception_failure(httpx.ReadTimeout("x")) == "timeout"
    assert exception_failure(TimeoutError()) == "timeout"
    assert exception_failure(httpx.ConnectError("x")) == "network_error"


async def test_with_activity(sink: ListSink) -> None:
    @with_activity("명단 동기화 · 학사")
    async def task(value: int) -> int:
        report_success("airtable", "Airtable 읽기")
        return value + 1

    assert task.__name__ == "task"
    assert await task(1) == 2
    assert sink.events[0].detail == "명단 동기화 · 학사"
    assert current_activity() is None
