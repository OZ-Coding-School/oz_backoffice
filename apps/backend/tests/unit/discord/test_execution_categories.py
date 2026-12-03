"""실패 사유 분류 (DB-7a, 원본 규칙): 모든 코드는 하나의 분류에 속한다."""

import pytest

from app.contexts.discord.domain.enums import ExecutionFailureReason
from app.contexts.discord.domain.executions import (
    FailureCategory,
    failure_category,
    reasons_of,
    without_members,
)

pytestmark = pytest.mark.unit


def test_every_reason_has_category() -> None:
    assert {r for c in FailureCategory for r in reasons_of(c)} == set(ExecutionFailureReason)
    assert failure_category(None) is None
    assert failure_category(ExecutionFailureReason.QUEUE_PUBLISH_FAILED) is FailureCategory.EXTERNAL


def test_without_members() -> None:
    assert without_members({"granted": 1, "members": [], "members_truncated": True}) == {
        "granted": 1
    }
    assert without_members(None) is None
