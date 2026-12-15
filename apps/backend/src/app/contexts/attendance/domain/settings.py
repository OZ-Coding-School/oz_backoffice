"""기수 출결 설정 (decisions T19·T37·T53).

- 설정 한 문서를 통째로 저장한다. 저장마다 `revision` +1(낙관적 잠금).
- 발송 조건(발송 켜기·채널·DM 문구·수업 일정·휴식 기준)이 바뀌면 `delivery_revision` +1.
- 발송을 켤 때 Slack·Discord 중 하나 이상을 고른다(감시와의 관계는 AT-13에서 정한다).
- 감시 켜기·끄기는 없다. ZEP 로그 채널이 있는 진행 중 기수의 감시일이면 ZEP 이벤트를
  받을 때마다 감시한다(T53, ZEP 수신이 확인한다).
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
)
from app.shared.domain import AggregateRoot
from app.shared.errors import BusinessRuleViolation, ConflictError

MINUTES_PER_DAY = 24 * 60

# 운영진이 설정 화면에서 바꾸는 항목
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


def _rule(condition: bool, message: str, code: str = "invalid_attendance_settings") -> None:
    if not condition:
        raise BusinessRuleViolation(message, code=code)


def _default_dm_messages() -> dict[str, str]:
    return {str(k): v for k, v in DEFAULT_DM_MESSAGES.items()}


@dataclass(kw_only=True, eq=False)
class AttendanceSettings(AggregateRoot):
    cohort_id: uuid.UUID
    notifications_enabled: bool = False
    notify_slack: bool = True
    notify_discord: bool = False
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
