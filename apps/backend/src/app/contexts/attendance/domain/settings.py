"""기수 출결 설정 (decisions T19·T37·T53).

- 설정 한 문서를 통째로 저장한다. 저장마다 `revision` +1(낙관적 잠금).
- 발송 조건(발송 켜기·채널·수업 일정·휴식 기준)이 바뀌면 `delivery_revision` +1.
- 발송을 켤 때 Slack·Discord 중 하나 이상을 고른다(감시와의 관계는 AT-13에서 정한다).
- 감시 켜기·끄기는 없다. ZEP 로그 채널이 있는 진행 중 기수의 감시일이면 ZEP 이벤트를
  받을 때마다 감시한다(T53, ZEP 수신이 확인한다).
"""

import dataclasses
import uuid
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from app.contexts.attendance.domain.enums import (
    DEFAULT_BREAK_LIMIT_MINUTES,
    DEFAULT_CLASS_DAYS,
    DEFAULT_ENTRY_MINUTE,
    DEFAULT_EXIT_MINUTE,
    DEFAULT_LUNCH_END_MINUTE,
    DEFAULT_LUNCH_START_MINUTE,
    MAX_BREAK_LIMIT_MINUTES,
    MAX_CLOSED_DAYS,
    MIN_BREAK_LIMIT_MINUTES,
    QR_GRACE_MINUTES,
    DmKind,
    SlackAlertKind,
)
from app.shared.domain import AggregateRoot
from app.shared.errors import BusinessRuleViolation, ConflictError

MINUTES_PER_DAY = 24 * 60

# 운영진이 설정 화면에서 바꾸는 항목
EDITABLE_FIELDS = frozenset(
    {
        "slack_alerts_enabled",
        "student_dm_enabled",
        "slack_alert_kinds_off",
        "dm_kinds_off",
        "zep_log_channel_id",
        "class_days",
        "entry_minute",
        "exit_minute",
        "lunch_start_minute",
        "lunch_end_minute",
        "closed_days",
        "break_limit_minutes",
    }
)
# 바뀌면 이미 만든 발송이 무효가 되는 항목 (§2.6)
DELIVERY_FIELDS = EDITABLE_FIELDS - {"zep_log_channel_id"}


def _rule(condition: bool, message: str, code: str = "invalid_attendance_settings") -> None:
    if not condition:
        raise BusinessRuleViolation(message, code=code)


@dataclass(kw_only=True, eq=False)
class AttendanceSettings(AggregateRoot):
    cohort_id: uuid.UUID
    slack_alerts_enabled: bool = False  # 과정 Slack 알림 채널로 운영진 알림 (T58 ⑨)
    student_dm_enabled: bool = False  # 수강생 Discord DM (고정 문구, T58 ⑧⑨·T62 ⑥)
    # 종류별로 끈 알림·DM (전체 스위치를 켜도 여기 있는 종류는 보내지 않는다, T87 ①)
    slack_alert_kinds_off: tuple[SlackAlertKind, ...] = ()
    dm_kinds_off: tuple[DmKind, ...] = ()
    zep_log_channel_id: str | None = None
    class_days: tuple[int, ...] = DEFAULT_CLASS_DAYS
    entry_minute: int = DEFAULT_ENTRY_MINUTE  # 정규 일정 시작 (T37)
    exit_minute: int = DEFAULT_EXIT_MINUTE  # 정규 일정 종료
    lunch_start_minute: int = DEFAULT_LUNCH_START_MINUTE
    lunch_end_minute: int = DEFAULT_LUNCH_END_MINUTE
    closed_days: tuple[date, ...] = ()
    break_limit_minutes: int = DEFAULT_BREAK_LIMIT_MINUTES  # 1회 휴식 제한
    revision: int = 0
    delivery_revision: int = 0
    created_at: datetime | None = None
    updated_at: datetime | None = None

    def __post_init__(self) -> None:
        self.zep_log_channel_id = (self.zep_log_channel_id or "").strip() or None
        self.class_days = tuple(sorted(set(self.class_days)))
        self.closed_days = tuple(sorted(set(self.closed_days)))
        self.slack_alert_kinds_off = tuple(
            sorted({SlackAlertKind(k) for k in self.slack_alert_kinds_off})
        )
        self.dm_kinds_off = tuple(sorted({DmKind(k) for k in self.dm_kinds_off}))
        self._validate()

    @property
    def is_persisted(self) -> bool:
        return self.created_at is not None

    def slack_alert_on(self, kind: SlackAlertKind) -> bool:
        return self.slack_alerts_enabled and kind not in self.slack_alert_kinds_off

    def dm_on(self, kind: DmKind) -> bool:
        return self.student_dm_enabled and kind not in self.dm_kinds_off

    def _validate(self) -> None:
        _rule(
            bool(self.class_days) and all(1 <= d <= 7 for d in self.class_days),
            "수업 요일을 하나 이상 고르세요.",
        )
        for name in ("entry_minute", "exit_minute", "lunch_start_minute", "lunch_end_minute"):
            _rule(0 <= getattr(self, name) <= MINUTES_PER_DAY, "시각은 00:00~24:00입니다.")
        _rule(
            self.entry_minute + QR_GRACE_MINUTES < self.exit_minute,
            "일정 종료는 정상 입실 마감(시작 + 10분)보다 늦어야 합니다.",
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
