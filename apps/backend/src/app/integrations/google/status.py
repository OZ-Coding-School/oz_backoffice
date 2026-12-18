"""Google 호출의 최근 성공·실패 보고 (decisions T66).

Gmail·Meet·Drive·Workspace Events는 같은 서비스 계정 위임을 쓰므로 한 연결(`google`)로 본다.
연결 문제(위임 토큰 실패·인증·권한·호출 한도·5xx·네트워크)만 실패로 보고하고,
대상 하나의 문제(404 없는 공간·파일, 이미 등록된 공동 주최자 등)는 보고하지 않는다.
"""

from collections.abc import Awaitable
from typing import Any

from app.core.integration_status import (
    exception_failure,
    http_failure,
    report_failure,
    report_success,
)


def google_failure(exc: BaseException) -> str | None:
    """Google 라이브러리 예외 → 연결 문제 사유 코드 (연결 문제가 아니면 None)."""
    from google.api_core import exceptions as api_exceptions
    from google.auth import exceptions as auth_exceptions
    from googleapiclient.errors import HttpError

    if isinstance(exc, auth_exceptions.RefreshError):
        return "delegation_failed"  # 위임 토큰을 받지 못함 (범위 미허용·키 폐기)
    if isinstance(exc, auth_exceptions.TransportError):
        return "network_error"
    if isinstance(exc, HttpError):
        return http_failure(int(exc.resp.status))
    if isinstance(exc, api_exceptions.DeadlineExceeded | api_exceptions.RetryError):
        return "timeout"
    if isinstance(exc, api_exceptions.GoogleAPICallError):
        return http_failure(int(exc.code)) if exc.code else "network_error"
    if isinstance(exc, OSError | TimeoutError):
        return exception_failure(exc)
    return None


def report_google(detail: str, exc: BaseException | None) -> None:
    """성공이면 `exc=None`. 실패는 연결 문제일 때만 보고한다."""
    if exc is None:
        report_success("google", detail)
        return
    failure = google_failure(exc)
    if failure:
        report_failure("google", detail, failure)


class ReportingApi:
    """Google 비동기 API 객체의 모든 메서드 호출을 보고한다 (Meet·Workspace Events).

    `detail`은 `"Meet create_space"`처럼 접두어 + 메서드 이름.
    """

    def __init__(self, inner: Any, prefix: str) -> None:
        self._inner = inner
        self._prefix = prefix

    def __getattr__(self, name: str) -> Any:
        target = getattr(self._inner, name)
        if not callable(target):
            return target
        detail = f"{self._prefix} {name}"

        async def call(*args: Any, **kwargs: Any) -> Any:
            try:
                result = await _await(target(*args, **kwargs))
            except Exception as exc:
                report_google(detail, exc)
                raise
            report_google(detail, None)
            return result

        return call


async def _await(value: Awaitable[Any] | Any) -> Any:
    # 페이지 목록(list_*)은 코루틴이 아니라 비동기 이터러블을 돌려줄 수도 있다
    if isinstance(value, Awaitable):
        return await value
    return value
