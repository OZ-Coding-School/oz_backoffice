"""기수 출결 설정과 운영 상태 (decisions T15·T19·T37).

- 설정 한 문서를 통째로 저장한다. 저장·시작·중지·운영 상태 전환마다 `revision` +1(낙관적 잠금).
- 발송 조건(발송 켜기·채널·DM 문구·수업 일정·휴식 기준)이 바뀌면 `delivery_revision` +1.
- 발송은 감시 중일 때만 켤 수 있고, 켤 때 Slack·Discord 중 하나 이상을 고른다.
- 감시를 중지하거나 운영 상태를 바꾸면 감시·발송을 모두 끈다(T15).
- 감시 시작 조건 중 기수 밖의 것(과정 알림 채널, Slack 봇 연결)은 서비스가 확인한다.
"""

import dataclasses
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from app.contexts.attendance.domain.enums import (
    DEFAULT_BREAK_LIMIT_MINUTES,
    DEFAULT_CHECKOUT_DEADLINE_MINUTES,
    DEFAULT_CLASS_DAYS,
    DEFAULT_DM_MESSAGES,
    DEFAULT_ENTRY_MINUTE,
    DEFAULT_EXIT_MINUTE,
    DEFAULT_LATE_GRACE_MINUTES,
    DEFAULT_LUNCH_END_MINUTE,
    DEFAULT_LUNCH_START_MINUTE,
    DM_CATEGORIES,
    DM_MESSAGE_MAX_LENGTH,
    MAX_BREAK_LIMIT_MINUTES,
    MAX_CLOSED_DAYS,
    MIN_BREAK_LIMIT_MINUTES,
    AttendanceStatus,
)
from app.shared.domain import AggregateRoot
from app.shared.errors import BusinessRuleViolation, ConflictError

MINUTES_PER_DAY = 24 * 60

# 운영진이 설정 화면에서 바꾸는 항목 (감시 켜기·운영 상태는 따로)
EDITABLE_FIELDS = frozenset(
    {
        "notifications_enabled",
        "notify_slack",
        "notify_discord",
        "zep_log_channel_id",
        "class_days",
        "entry_minute",
        "exit_minute",
        "late_grace_minutes",
        "lunch_start_minute",
        "lunch_end_minute",
        "closed_days",
        "checkout_deadline_minutes",
        "break_limit_minutes",
        "dm_messages",
    }
)
# 바뀌면 이미 만든 발송이 무효가 되는 항목 (§2.6)
DELIVERY_FIELDS = EDITABLE_FIELDS - {"zep_log_channel_id"}
# 운영진이 고르는 운영 상태 (감시 중·중지는 시작·중지로만)
SELECTABLE_STATUSES = frozenset(
    {AttendanceStatus.DRAFT, AttendanceStatus.COMPLETED, AttendanceStatus.ARCHIVED}
)
CLOSED_STATUSES = frozenset({AttendanceStatus.COMPLETED, AttendanceStatus.ARCHIVED})


def _rule(condition: bool, message: str, code: str = "invalid_attendance_settings") -> None:
    if not condition:
        raise BusinessRuleViolation(message, code=code)


def _default_dm_messages() -> dict[str, str]:
    return {str(k): v for k, v in DEFAULT_DM_MESSAGES.items()}


@dataclass(kw_only=True, eq=False)
class AttendanceSettings(AggregateRoot):
    cohort_id: uuid.UUID
    status: AttendanceStatus = AttendanceStatus.DRAFT
    monitoring_enabled: bool = False
    notifications_enabled: bool = False
    notify_slack: bool = True
    notify_discord: bool = False
    activated_at: datetime | None = None
    zep_log_channel_id: str | None = None
    class_days: tuple[int, ...] = DEFAULT_CLASS_DAYS
    entry_minute: int = DEFAULT_ENTRY_MINUTE  # 정규 일정 시작 (T37)
    exit_minute: int = DEFAULT_EXIT_MINUTE  # 정규 일정 종료
    late_grace_minutes: int = DEFAULT_LATE_GRACE_MINUTES  # ZEP 미입실 유예
    checkout_deadline_minutes: int = DEFAULT_CHECKOUT_DEADLINE_MINUTES  # 퇴실 마감 = 종료 + 이 분
    lunch_start_minute: int = DEFAULT_LUNCH_START_MINUTE
    lunch_end_minute: int = DEFAULT_LUNCH_END_MINUTE
    closed_days: tuple[date, ...] = ()
    break_limit_minutes: int = DEFAULT_BREAK_LIMIT_MINUTES  # 1회 휴식 제한
    dm_messages: dict[str, str] = field(default_factory=_default_dm_messages)
    revision: int = 0
    delivery_revision: int = 0
    created_at: datetime | None = None
    updated_at: datetime | None = None

    def __post_init__(self) -> None:
        self.zep_log_channel_id = (self.zep_log_channel_id or "").strip() or None
        self.class_days = tuple(sorted(set(self.class_days)))
        self.closed_days = tuple(sorted(set(self.closed_days)))
        self.dm_messages = {k: v.strip() for k, v in self.dm_messages.items()}
        self._validate()

    @property
    def is_persisted(self) -> bool:
        return self.created_at is not None

    @property
    def is_closed(self) -> bool:
        return self.status in CLOSED_STATUSES

    def _validate(self) -> None:
        _rule(
            bool(self.class_days) and all(1 <= d <= 7 for d in self.class_days),
            "수업 요일을 하나 이상 고르세요.",
        )
        for name in ("entry_minute", "exit_minute", "lunch_start_minute", "lunch_end_minute"):
            _rule(0 <= getattr(self, name) <= MINUTES_PER_DAY, "시각은 00:00~24:00입니다.")
        _rule(self.late_grace_minutes >= 0, "ZEP 미입실 유예는 0분 이상입니다.")
        _rule(
            self.entry_minute + self.late_grace_minutes < self.exit_minute,
            "일정 종료는 일정 시작 + ZEP 미입실 유예보다 늦어야 합니다.",
        )
        _rule(
            self.checkout_deadline_minutes >= 0
            and self.exit_minute + self.checkout_deadline_minutes <= MINUTES_PER_DAY,
            "퇴실 마감은 일정 종료 이후 24:00 안이어야 합니다.",
        )
        _rule(
            self.lunch_start_minute < self.lunch_end_minute,
            "점심 끝 시각은 시작 시각보다 늦어야 합니다.",
        )
        _rule(
            MIN_BREAK_LIMIT_MINUTES <= self.break_limit_minutes <= MAX_BREAK_LIMIT_MINUTES,
            f"1회 휴식 제한은 {MIN_BREAK_LIMIT_MINUTES}~{MAX_BREAK_LIMIT_MINUTES}분입니다.",
        )
        _rule(len(self.closed_days) <= MAX_CLOSED_DAYS, "휴강일이 너무 많습니다.")
        _rule(
            set(self.dm_messages) == {str(c) for c in DM_CATEGORIES},
            "DM 문구는 구분 5개를 모두 채워야 합니다.",
        )
        _rule(
            all(0 < len(v) <= DM_MESSAGE_MAX_LENGTH for v in self.dm_messages.values()),
            f"DM 문구는 1~{DM_MESSAGE_MAX_LENGTH}자입니다.",
        )
        if self.notifications_enabled:
            _rule(
                self.monitoring_enabled,
                "발송은 감시 중일 때만 켤 수 있습니다.",
                "attendance_not_monitoring",
            )
            _rule(
                self.notify_slack or self.notify_discord,
                "발송을 켜려면 Slack·Discord 중 하나 이상을 고르세요.",
            )

    # ------------------------------------------------------------------ 변경
    def check_revision(self, revision: int) -> None:
        if revision != self.revision:
            raise ConflictError(
                "다른 사람이 먼저 설정을 바꿨습니다. 새로 불러온 뒤 다시 저장하세요.",
                code="attendance_settings_conflict",
            )

    def changed(self, values: dict[str, Any]) -> "AttendanceSettings":
        """설정 항목을 바꾼 새 설정 (같은 검증)."""
        _rule(set(values) <= EDITABLE_FIELDS, "바꿀 수 없는 항목입니다.")
        updated = dataclasses.replace(self, **values)
        delivery_changed = any(
            getattr(updated, name) != getattr(self, name) for name in DELIVERY_FIELDS
        )
        return dataclasses.replace(
            updated,
            revision=self.revision + 1,
            delivery_revision=self.delivery_revision + (1 if delivery_changed else 0),
        )

    def started(self, now: datetime) -> "AttendanceSettings":
        _rule(
            not self.is_closed,
            "종료·보관된 기수는 감시를 시작할 수 없습니다.",
            "attendance_closed",
        )
        _rule(
            self.zep_log_channel_id is not None,
            "ZEP 로그 채널을 먼저 지정하세요.",
            "attendance_zep_channel_missing",
        )
        return dataclasses.replace(
            self,
            status=AttendanceStatus.RUNNING,
            monitoring_enabled=True,
            activated_at=now,
            revision=self.revision + 1,
        )

    def stopped(self) -> "AttendanceSettings":
        """감시·발송을 끄고 운영 상태를 '중지'로 (종료·보관은 그대로, 원본 stop)."""
        return dataclasses.replace(
            self,
            status=self.status if self.is_closed else AttendanceStatus.PAUSED,
            monitoring_enabled=False,
            notifications_enabled=False,
            revision=self.revision + 1,
            delivery_revision=self.delivery_revision + (1 if self.notifications_enabled else 0),
        )

    def with_status(self, status: AttendanceStatus) -> "AttendanceSettings":
        """운영 상태 전환 (준비 중·종료·보관). 감시·발송을 모두 끈다 (원본 lifecycle)."""
        _rule(
            status in SELECTABLE_STATUSES,
            "운영 상태는 준비 중·종료·보관 중에서 고릅니다. 감시는 시작·중지로 바꿉니다.",
            "invalid_attendance_status",
        )
        return dataclasses.replace(
            self,
            status=status,
            monitoring_enabled=False,
            notifications_enabled=False,
            revision=self.revision + 1,
            delivery_revision=self.delivery_revision + (1 if self.notifications_enabled else 0),
        )
