"""발송 큐 결과 분류 (AT-13a, decisions T21·T58, 원본 outbox)."""

from datetime import UTC, datetime

import pytest

from app.contexts.attendance.domain.delivery import (
    MAX_SEND_ATTEMPTS,
    MAX_UPDATE_ATTEMPTS,
    RETRY_AFTER,
    SendOutcome,
    failure_outcome,
    update_retry,
)
from app.contexts.attendance.domain.enums import DeliveryStatus

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 10, 5, 0, tzinfo=UTC)


@pytest.mark.parametrize("reason", ["ratelimited", "http_429"])
def test_rate_limit_retries_until_max(reason: str) -> None:
    assert failure_outcome(reason, attempts=1, now=NOW) == SendOutcome(
        DeliveryStatus.PENDING, reason, NOW + RETRY_AFTER
    )
    assert failure_outcome(reason, attempts=MAX_SEND_ATTEMPTS - 1, now=NOW).status is (
        DeliveryStatus.PENDING
    )
    assert failure_outcome(reason, attempts=MAX_SEND_ATTEMPTS, now=NOW) == SendOutcome(
        DeliveryStatus.FAILED, reason
    )


@pytest.mark.parametrize(
    "reason", ["network_error", "timeout", "invalid_response", "http_500", "http_503"]
)
def test_no_response_is_failed(reason: str) -> None:
    """응답을 못 받은 요청도 실패다. 확인 필요(UNCERTAIN)는 lease가 지났을 때만 (T97)."""
    assert failure_outcome(reason, attempts=1, now=NOW) == SendOutcome(
        DeliveryStatus.FAILED, reason
    )


@pytest.mark.parametrize(
    "reason", ["channel_not_found", "not_in_channel", "invalid_auth", "http_404", "no_channel"]
)
def test_other_errors_fail(reason: str) -> None:
    assert failure_outcome(reason, attempts=1, now=NOW) == SendOutcome(
        DeliveryStatus.FAILED, reason
    )


def test_update_retry_until_max() -> None:
    assert update_retry(attempts=1, now=NOW) == NOW + RETRY_AFTER
    assert update_retry(attempts=MAX_UPDATE_ATTEMPTS - 1, now=NOW) == NOW + RETRY_AFTER
    assert update_retry(attempts=MAX_UPDATE_ATTEMPTS, now=NOW) is None
