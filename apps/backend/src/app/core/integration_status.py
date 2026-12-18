"""외부 연결의 최근 성공·실패 보고 (decisions T66).

외부 API 클라이언트(Slack·Discord·HRD-Net·Google·Airtable·공공데이터포털)가 호출 결과를
`report_success`·`report_failure`로 알린다. 받는 쪽(`IntegrationSink`)은 앱·워커가 시작할 때
`install_sink`로 끼우고, 끼우지 않으면(테스트·CLI) 아무것도 하지 않는다.

- 실패는 **연결 문제만** 보고한다: 인증 실패·네트워크·시간 초과·서버 오류(5xx)·호출 한도.
  대상 하나의 문제(DM 차단, 채널에 봇 없음, 파일 없음 등)는 보고하지 않는다.
- 무엇을 하다가였는지(`detail`)는 호출한 쪽이 `integration_activity("명단 동기화 · 학사")`로
  정하고, 없으면 클라이언트가 넘긴 기본 설명을 쓴다.
- 보고는 호출을 막거나 실패시키지 않는다(받는 쪽이 메모리에 모았다가 따로 저장한다).
"""

import functools
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol

from app.core.clock import Clock, SystemClock

IntegrationKind = Literal["slack", "discord", "hrd", "google", "airtable", "data_go_kr"]
INTEGRATION_KINDS: tuple[IntegrationKind, ...] = (
    "slack",
    "discord",
    "hrd",
    "google",
    "airtable",
    "data_go_kr",
)

DETAIL_MAX = 200
ERROR_MAX = 100


@dataclass(frozen=True, slots=True)
class IntegrationEvent:
    kind: IntegrationKind
    ok: bool
    at: datetime
    detail: str
    error: str | None = None  # 실패 사유 코드 (예: http_401, timeout, invalid_auth)


class IntegrationSink(Protocol):
    def submit(self, event: IntegrationEvent) -> None: ...


_sink: IntegrationSink | None = None
_clock: Clock = SystemClock()
_activity: ContextVar[str | None] = ContextVar("integration_activity", default=None)


def install_sink(sink: IntegrationSink | None, *, clock: Clock | None = None) -> None:
    """받는 쪽을 끼운다(None이면 뺀다)."""
    global _sink, _clock
    _sink = sink
    _clock = clock or SystemClock()


@contextmanager
def integration_activity(detail: str) -> Iterator[None]:
    """이 블록 안의 외부 호출이 무엇을 하다가였는지 (예: `명단 동기화 · 학사`)."""
    token = _activity.set(detail)
    try:
        yield
    finally:
        _activity.reset(token)


def current_activity() -> str | None:
    return _activity.get()


def report_success(kind: IntegrationKind, default_detail: str) -> None:
    _submit(kind, ok=True, default_detail=default_detail, error=None)


def report_failure(kind: IntegrationKind, default_detail: str, error: str) -> None:
    _submit(kind, ok=False, default_detail=default_detail, error=error)


def _submit(kind: IntegrationKind, *, ok: bool, default_detail: str, error: str | None) -> None:
    sink = _sink
    if sink is None:
        return
    detail = (_activity.get() or default_detail)[:DETAIL_MAX]
    sink.submit(
        IntegrationEvent(
            kind=kind,
            ok=ok,
            at=_clock.now(),
            detail=detail,
            error=error[:ERROR_MAX] if error else None,
        )
    )


def http_failure(status: int, *, forbidden_is_connection: bool = True) -> str | None:
    """HTTP 상태 → 연결 문제 사유 코드. 연결 문제가 아니면 None.

    401(인증)·403(권한, Discord처럼 대상 권한이면 `forbidden_is_connection=False`)·429·5xx.
    """
    if status == 401 or (status == 403 and forbidden_is_connection):
        return f"http_{status}"
    if status == 429:
        return "rate_limited"
    if status >= 500:
        return f"http_{status}"
    return None


def exception_failure(exc: BaseException) -> str:
    """네트워크·시간 초과 예외 → 사유 코드 (httpx·requests·그 밖)."""
    name = type(exc).__name__.lower()
    if "timeout" in name:
        return "timeout"
    return "network_error"


def with_activity[**P, R](
    detail: str,
) -> Callable[[Callable[P, Awaitable[R]]], Callable[P, Awaitable[R]]]:
    """작업 함수 전체를 `integration_activity(detail)` 안에서 실행한다 (taskiq 작업용)."""

    def decorate(func: Callable[P, Awaitable[R]]) -> Callable[P, Awaitable[R]]:
        @functools.wraps(func)
        async def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            with integration_activity(detail):
                return await func(*args, **kwargs)

        return wrapper

    return decorate
