"""외부 연결 상태 저장 (decisions T66)."""

from datetime import UTC, datetime, timedelta

import pytest
from tortoise import connections
from tortoise.exceptions import IntegrityError

from app.contexts.system.infrastructure.repositories import TortoiseIntegrationStatusRepository

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 18, 1, 0, tzinfo=UTC)


async def test_upsert_keeps_newer_values_per_column() -> None:
    repo = TortoiseIntegrationStatusRepository()
    await repo.save_success("slack", NOW, "Slack auth.test")
    await repo.save_failure("slack", NOW - timedelta(hours=1), "출결 조회 · 출결", "timeout")
    await repo.save_success("slack", NOW - timedelta(minutes=1), "더 예전")  # 무시
    await repo.save_failure("slack", NOW - timedelta(hours=2), "더 예전", "http_500")  # 무시
    await repo.save_success("hrd", NOW, "HRD-Net 출결 조회")

    rows = {s.kind: s for s in await repo.list_all()}
    assert set(rows) == {"slack", "hrd"}
    slack = rows["slack"]
    assert (slack.last_success_at, slack.last_success_detail) == (NOW, "Slack auth.test")
    assert (slack.last_failure_at, slack.last_failure_detail, slack.last_failure_error) == (
        NOW - timedelta(hours=1),
        "출결 조회 · 출결",
        "timeout",
    )
    assert rows["hrd"].last_failure_at is None

    await repo.save_success("slack", NOW + timedelta(minutes=1), "새 호출")
    rows = {s.kind: s for s in await repo.list_all()}
    assert rows["slack"].last_success_detail == "새 호출"


async def test_kind_check_rejects_unknown() -> None:
    with pytest.raises(IntegrityError):
        await connections.get("default").execute_query(
            "INSERT INTO integration_statuses (kind) VALUES ('s3')"
        )
