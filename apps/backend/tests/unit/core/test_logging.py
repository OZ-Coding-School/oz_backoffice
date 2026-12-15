"""httpx 로그의 인증키 가리기 (AT-7b)."""

import logging

import pytest

from app.core.logging import RedactSecretParams, redact_secret_params

pytestmark = pytest.mark.unit


def test_redacts_auth_and_service_keys() -> None:
    record = logging.LogRecord(
        "httpx",
        logging.INFO,
        __file__,
        1,
        'HTTP Request: %s %s "%s"',
        ("GET", "https://x/y?returnType=JSON&authKey=abc123&serviceKey=zz%2B&n=1", "200 OK"),
        None,
    )
    assert RedactSecretParams().filter(record)
    message = record.getMessage()
    assert "abc123" not in message
    assert "zz%2B" not in message
    assert "authKey=***&serviceKey=***&n=1" in message


def test_leaves_other_messages_and_installs_once() -> None:
    record = logging.LogRecord("httpx", logging.INFO, __file__, 1, "plain %s", ("x",), None)
    assert RedactSecretParams().filter(record)
    assert (record.msg, record.args) == ("plain %s", ("x",))
    redact_secret_params()
    redact_secret_params()
    filters = logging.getLogger("httpx").filters
    assert sum(isinstance(f, RedactSecretParams) for f in filters) == 1
