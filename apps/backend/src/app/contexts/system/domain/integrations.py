"""외부 연결의 최근 성공·실패 (decisions T66).

연결마다 한 행에 마지막 성공·마지막 실패만 덮어쓴다. 자세한 내역은 각 메뉴의 작업 기록이 맡는다.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

INTEGRATION_KINDS = ("slack", "discord", "hrd", "google", "airtable", "data_go_kr")


@dataclass(frozen=True, slots=True)
class IntegrationStatus:
    kind: str
    last_success_at: datetime | None = None
    last_success_detail: str | None = None
    last_failure_at: datetime | None = None
    last_failure_detail: str | None = None
    last_failure_error: str | None = None


class IntegrationStatusRepository(Protocol):
    async def list_all(self) -> list[IntegrationStatus]: ...

    async def save_success(self, kind: str, at: datetime, detail: str) -> None:
        """저장된 성공보다 나중일 때만 바꾼다."""
        ...

    async def save_failure(self, kind: str, at: datetime, detail: str, error: str) -> None:
        """저장된 실패보다 나중일 때만 바꾼다."""
        ...
