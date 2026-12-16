"""기수 출결 감시 설정 규칙 (decisions T19·T53): 검증 경계값, revision."""

import uuid
from datetime import date
from typing import Any

import pytest

from app.contexts.attendance.domain.enums import (
    DEFAULT_DM_MESSAGES,
    LogCategory,
)
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.shared.errors import BusinessRuleViolation, ConflictError

pytestmark = pytest.mark.unit


def make(**values: Any) -> AttendanceSettings:
    return AttendanceSettings(cohort_id=uuid.uuid4(), **values)


def test_defaults() -> None:
    s = make()
    assert (s.entry_minute, s.exit_minute, s.late_grace_minutes) == (600, 1130, 10)
    assert (s.lunch_start_minute, s.lunch_end_minute) == (710, 770)
    assert (s.break_limit_minutes, s.checkout_deadline_minutes) == (20, 60)
    assert set(s.dm_messages) == {str(c) for c in DEFAULT_DM_MESSAGES}
    assert s.class_days == (1, 2, 3, 4, 5)
    assert not s.is_persisted


def test_normalizes_lists_and_channel() -> None:
    s = make(
        class_days=(5, 1, 1),
        closed_days=(date(2026, 12, 25), date(2026, 12, 24), date(2026, 12, 25)),
        zep_log_channel_id="  ",
    )
    assert s.class_days == (1, 5)
    assert s.closed_days == (date(2026, 12, 24), date(2026, 12, 25))
    assert s.zep_log_channel_id is None


@pytest.mark.parametrize(
    "values",
    [
        {"class_days": ()},
        {"class_days": (0,)},
        {"class_days": (8,)},
        {"exit_minute": 1441},
        {"entry_minute": -1},
        {"entry_minute": 1110, "late_grace_minutes": 10, "exit_minute": 1120},  # 같으면 안 됨
        {"late_grace_minutes": -1},
        {"lunch_start_minute": 770, "lunch_end_minute": 770},
        {"break_limit_minutes": 9},
        {"break_limit_minutes": 31},
        {"checkout_deadline_minutes": -1},
        {"exit_minute": 1400, "checkout_deadline_minutes": 41},  # 24:00을 넘음
        {"closed_days": tuple(date.fromordinal(738000 + i) for i in range(367))},
        {"dm_messages": {LogCategory.LATE_ENTRY.value: "a"}},
        {"dm_messages": {**DEFAULT_DM_MESSAGES, LogCategory.NO_ENTRY.value: "   "}},
        {"dm_messages": {**DEFAULT_DM_MESSAGES, LogCategory.NO_ENTRY.value: "가" * 1001}},
    ],
)
def test_rejects(values: dict[str, Any]) -> None:
    with pytest.raises(BusinessRuleViolation):
        make(**values)


def test_boundaries_allowed() -> None:
    make(entry_minute=0, late_grace_minutes=0, exit_minute=1)
    make(
        exit_minute=1440, lunch_end_minute=1440, break_limit_minutes=10, checkout_deadline_minutes=0
    )
    make(exit_minute=1400, checkout_deadline_minutes=40, break_limit_minutes=30)
    make(dm_messages={**DEFAULT_DM_MESSAGES, LogCategory.NO_ENTRY.value: "가" * 1000})


def test_changed_bumps_revisions() -> None:
    s = make()
    channel_only = s.changed({"zep_log_channel_id": "C0ZEPLOG1"})
    assert (channel_only.revision, channel_only.delivery_revision) == (1, 0)
    assert channel_only.id == s.id
    schedule = channel_only.changed({"entry_minute": 610})
    assert (schedule.revision, schedule.delivery_revision) == (2, 1)
    same = schedule.changed({"entry_minute": 610})
    assert (same.revision, same.delivery_revision) == (3, 1)


def test_changed_rejects_unknown_field() -> None:
    with pytest.raises(BusinessRuleViolation):
        make().changed({"status": "RUNNING"})  # 없앤 운영 상태 (T53)


def test_check_revision() -> None:
    s = make(revision=3)
    s.check_revision(3)
    with pytest.raises(ConflictError):
        s.check_revision(2)


def test_slack_alerts_switch_bumps_delivery_revision() -> None:
    """Slack 운영진 알림은 따로 켠다 (T58 ⑨, 기본 꺼짐)."""
    assert make().slack_alerts_enabled is False
    sending = make().changed({"slack_alerts_enabled": True})
    assert sending.slack_alerts_enabled
    assert sending.delivery_revision == 1
