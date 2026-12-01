"""기수 멘토링 설정·금지 시간대·추가 휴일 (decisions A34).

- 설정 값: 진행 단위 30·60분, 신청 마감 6·12·24시간, 대기 신청 1~3건,
  팀·1:1 중 하나 이상 허용.
- 운영시간은 없앴다(A131): 신청 가능 시간은 하루 24시간에서 금지 시간대 등을 뺀다.
- 금지 시간대(A131): 기간(시작일~종료일) 안에서 적용 날(매일·평일·주말/공휴일)의 시간대
  (한국 시각, 30분 단위, 00:00~24:00)를 막는다. 금지 시간대끼리 겹쳐도 된다.
"""

import dataclasses
import uuid
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from typing import Any

from app.shared.domain import AggregateRoot, Entity
from app.shared.errors import BusinessRuleViolation

ALLOWED_DURATIONS = (30, 60)
LEAD_HOURS_CHOICES = (6, 12, 24)
MAX_PENDING_RANGE = (1, 3)
REASON_MAX_LENGTH = 200
HOLIDAY_NAME_MAX_LENGTH = 50

SETTINGS_FIELDS = frozenset(
    {
        "allow_team_mentoring",
        "allow_1_on_1",
        "min_lead_hours",
        "allowed_duration",
        "max_pending_requests",
    }
)
MINUTES_PER_DAY = 24 * 60


def _rule(condition: bool, message: str, code: str) -> None:
    if not condition:
        raise BusinessRuleViolation(message, code=code)


class BlockDays(StrEnum):
    """금지 시간대를 적용하는 날 (A131). 평일 = 법정공휴일·추가 휴일을 뺀 월~금."""

    EVERYDAY = "EVERYDAY"
    WEEKDAY = "WEEKDAY"
    WEEKEND_HOLIDAY = "WEEKEND_HOLIDAY"


def minute_of(text: str) -> int:
    """ "HH:MM" → 자정부터 지난 분 ("24:00" = 1440)."""
    hour, _, minute = text.partition(":")
    _rule(
        hour.isdigit() and minute.isdigit() and len(minute) == 2,
        "시각은 HH:MM 형식입니다.",
        "invalid_block_time",
    )
    return int(hour) * 60 + int(minute)


def minute_label(minute: int) -> str:
    return f"{minute // 60:02d}:{minute % 60:02d}"


@dataclass(kw_only=True, eq=False)
class CohortMentoringSettings(AggregateRoot):
    cohort_id: uuid.UUID
    allow_team_mentoring: bool = False
    allow_1_on_1: bool = False
    min_lead_hours: int = 24
    allowed_duration: int = 30
    max_pending_requests: int = 1
    created_at: datetime | None = None
    updated_at: datetime | None = None

    def __post_init__(self) -> None:
        _rule(
            self.allow_team_mentoring or self.allow_1_on_1,
            "팀 멘토링과 1:1 멘토링 중 하나 이상을 허용해야 합니다.",
            "mentoring_mode_required",
        )
        _rule(
            self.allowed_duration in ALLOWED_DURATIONS,
            "진행 단위는 30분 또는 60분입니다.",
            "invalid_allowed_duration",
        )
        _rule(
            self.min_lead_hours in LEAD_HOURS_CHOICES,
            "신청 마감은 6·12·24시간 중에서 고릅니다.",
            "invalid_min_lead_hours",
        )
        low, high = MAX_PENDING_RANGE
        _rule(
            low <= self.max_pending_requests <= high,
            f"대기 중 신청은 {low}~{high}건입니다.",
            "invalid_max_pending_requests",
        )

    def changed(self, values: dict[str, Any]) -> "CohortMentoringSettings":
        """설정 값을 바꾼 새 설정(같은 검증). 진행 중인 신청에는 소급하지 않는다."""
        _rule(set(values) <= SETTINGS_FIELDS, "바꿀 수 없는 항목입니다.", "invalid_settings_field")
        return dataclasses.replace(self, **values)


@dataclass(kw_only=True, eq=False)
class MentoringBlockTime(Entity):
    cohort_id: uuid.UUID
    period_start: date
    period_end: date
    start_minute: int  # 자정부터 지난 분, 30분 단위
    end_minute: int  # 1440 = 24:00
    days: BlockDays = BlockDays.EVERYDAY
    reason: str | None = None

    def __post_init__(self) -> None:
        _rule(
            self.period_start <= self.period_end,
            "금지 기간의 시작일이 종료일보다 늦습니다.",
            "invalid_block_period",
        )
        _rule(
            0 <= self.start_minute < self.end_minute <= MINUTES_PER_DAY
            and self.start_minute % 30 == 0
            and self.end_minute % 30 == 0,
            "금지 시간대는 00:00~24:00 안에서 30분 단위로, 시작이 끝보다 빨라야 합니다.",
            "invalid_block_time",
        )
        reason = (self.reason or "").strip()
        _rule(
            len(reason) <= REASON_MAX_LENGTH,
            f"사유는 {REASON_MAX_LENGTH}자 이하여야 합니다.",
            "invalid_block_reason",
        )
        self.reason = reason or None

    def applies_on(self, day: date, *, is_business_day: bool) -> bool:
        """그날 이 금지 시간대가 적용되는지: 기간 안이고 적용 날이 맞을 때 (A131)."""
        if not self.period_start <= day <= self.period_end:
            return False
        if self.days is BlockDays.WEEKDAY:
            return is_business_day
        if self.days is BlockDays.WEEKEND_HOLIDAY:
            return not is_business_day
        return True

    def revised(self, values: dict[str, Any]) -> "MentoringBlockTime":
        allowed = {"period_start", "period_end", "start_minute", "end_minute", "days", "reason"}
        _rule(set(values) <= allowed, "바꿀 수 없는 항목입니다.", "invalid_block_field")
        return dataclasses.replace(self, **values)


@dataclass(kw_only=True, eq=False)
class MentoringHoliday(Entity):
    """운영진이 등록하는 전사 공통 추가 휴일 (임시공휴일·휴무일)."""

    holiday_date: date
    name: str

    def __post_init__(self) -> None:
        name = self.name.strip()
        _rule(
            0 < len(name) <= HOLIDAY_NAME_MAX_LENGTH,
            f"휴일 이름은 1~{HOLIDAY_NAME_MAX_LENGTH}자여야 합니다.",
            "invalid_holiday_name",
        )
        self.name = name


@dataclass(frozen=True, slots=True)
class PublicHoliday:
    """법정공휴일 (특일 정보 API에서 받아 저장, decisions A95·B16)."""

    holiday_date: date
    name: str


@dataclass(frozen=True, slots=True)
class PublicHolidaySync:
    """그해 마지막 동기화 결과."""

    year: int
    synced_at: datetime
    holiday_count: int
