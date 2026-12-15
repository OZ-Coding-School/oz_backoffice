"""기수 출결 감시 설정 규칙 (decisions T15·T19): 검증 경계값, revision, 시작·중지·운영 상태."""

import uuid
from datetime import UTC, date, datetime
from typing import Any

import pytest

from app.contexts.attendance.domain.enums import (
    DEFAULT_DM_MESSAGES,
    AttendanceStatus,
    LogCategory,
)
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.shared.errors import BusinessRuleViolation, ConflictError

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 10, 1, 0, tzinfo=UTC)


def make(**values: Any) -> AttendanceSettings:
    return AttendanceSettings(cohort_id=uuid.uuid4(), **values)


def test_defaults() -> None:
    s = make()
    assert s.status == AttendanceStatus.DRAFT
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
        {"notifications_enabled": True},  # 감시 중이 아님
        {"monitoring_enabled": True, "notifications_enabled": True, "notify_slack": False},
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
        make().changed({"monitoring_enabled": True})


def test_check_revision() -> None:
    s = make(revision=3)
    s.check_revision(3)
    with pytest.raises(ConflictError):
        s.check_revision(2)


def test_start_requires_channel_and_open_status() -> None:
    with pytest.raises(BusinessRuleViolation) as missing:
        make().started(NOW)
    assert missing.value.code == "attendance_zep_channel_missing"
    for status in (AttendanceStatus.COMPLETED, AttendanceStatus.ARCHIVED):
        with pytest.raises(BusinessRuleViolation) as closed:
            make(status=status, zep_log_channel_id="C0ZEPLOG1").started(NOW)
        assert closed.value.code == "attendance_closed"
    started = make(status=AttendanceStatus.PAUSED, zep_log_channel_id="C0ZEPLOG1").started(NOW)
    assert started.status == AttendanceStatus.RUNNING
    assert started.monitoring_enabled
    assert started.activated_at == NOW
    assert started.revision == 1


def test_notifications_only_while_monitoring_then_stop_turns_off() -> None:
    running = make(zep_log_channel_id="C0ZEPLOG1").started(NOW)
    sending = running.changed({"notifications_enabled": True, "notify_discord": True})
    assert sending.notifications_enabled
    assert sending.delivery_revision == 1
    stopped = sending.stopped()
    assert stopped.status == AttendanceStatus.PAUSED
    assert not stopped.monitoring_enabled
    assert not stopped.notifications_enabled
    assert stopped.delivery_revision == 2
    # 발송이 꺼져 있었으면 발송 버전은 그대로
    assert stopped.stopped().delivery_revision == 2


def test_stop_keeps_closed_status() -> None:
    assert make(status=AttendanceStatus.ARCHIVED).stopped().status == AttendanceStatus.ARCHIVED


@pytest.mark.parametrize(
    "status", [AttendanceStatus.DRAFT, AttendanceStatus.COMPLETED, AttendanceStatus.ARCHIVED]
)
def test_with_status_turns_everything_off(status: AttendanceStatus) -> None:
    sending = (
        make(zep_log_channel_id="C0ZEPLOG1").started(NOW).changed({"notifications_enabled": True})
    )
    changed = sending.with_status(status)
    assert changed.status == status
    assert not changed.monitoring_enabled
    assert not changed.notifications_enabled


@pytest.mark.parametrize("status", [AttendanceStatus.RUNNING, AttendanceStatus.PAUSED])
def test_with_status_rejects_running_and_paused(status: AttendanceStatus) -> None:
    with pytest.raises(BusinessRuleViolation):
        make().with_status(status)
