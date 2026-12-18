"""외부 연결 상태 리포지토리.

여러 프로세스(API·워커)가 같은 행을 쓰므로 `INSERT … ON CONFLICT … WHERE`로 더 나중 값만 남긴다.
"""

from datetime import datetime

from tortoise import connections

from app.contexts.system.domain.integrations import IntegrationStatus
from app.contexts.system.infrastructure.models import IntegrationStatusModel

_SUCCESS_SQL = """
INSERT INTO integration_statuses (kind, last_success_at, last_success_detail, updated_at)
VALUES ($1, $2, $3, now())
ON CONFLICT (kind) DO UPDATE
SET last_success_at = EXCLUDED.last_success_at,
    last_success_detail = EXCLUDED.last_success_detail,
    updated_at = now()
WHERE integration_statuses.last_success_at IS NULL
   OR integration_statuses.last_success_at < EXCLUDED.last_success_at
"""

_FAILURE_SQL = """
INSERT INTO integration_statuses
    (kind, last_failure_at, last_failure_detail, last_failure_error, updated_at)
VALUES ($1, $2, $3, $4, now())
ON CONFLICT (kind) DO UPDATE
SET last_failure_at = EXCLUDED.last_failure_at,
    last_failure_detail = EXCLUDED.last_failure_detail,
    last_failure_error = EXCLUDED.last_failure_error,
    updated_at = now()
WHERE integration_statuses.last_failure_at IS NULL
   OR integration_statuses.last_failure_at < EXCLUDED.last_failure_at
"""


class TortoiseIntegrationStatusRepository:
    async def list_all(self) -> list[IntegrationStatus]:
        rows = await IntegrationStatusModel.all()
        return [
            IntegrationStatus(
                kind=r.kind,
                last_success_at=r.last_success_at,
                last_success_detail=r.last_success_detail,
                last_failure_at=r.last_failure_at,
                last_failure_detail=r.last_failure_detail,
                last_failure_error=r.last_failure_error,
            )
            for r in rows
        ]

    async def save_success(self, kind: str, at: datetime, detail: str) -> None:
        await connections.get("default").execute_query(_SUCCESS_SQL, [kind, at, detail])

    async def save_failure(self, kind: str, at: datetime, detail: str, error: str) -> None:
        await connections.get("default").execute_query(_FAILURE_SQL, [kind, at, detail, error])
