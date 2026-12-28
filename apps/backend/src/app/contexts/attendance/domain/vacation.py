"""수강생 휴가 신청 규칙 (decisions V1~V12). 순수 규칙만 둔다.

- 단위기간(V5): 달력(역) 기준 1개월. N번째 단위기간의 끝 = 기수 개강일의 일(day)을 N개월 뒤
  달로 옮긴 날의 전날, 그 달에 그 일이 없으면 그 달 말일. 다음 단위기간은 앞 끝 다음 날부터.
  기수 종료일을 넘지 않고, 남은 1개월 미만도 하나의 단위기간이다.
- 휴가 수(V5): 단위기간이 하나 끝날 때마다 1개(= 훈련일 1일). 날짜 `d`에 쓸 수 있는 휴가 수는
  `d` 전에 끝난 단위기간 수이고, `d` 이하의 활성 휴가일(이번 신청 포함)이 그 수를 넘으면 안 된다.
- 날짜(V4): 시작일은 어제(한국 날짜)부터, 기간은 기수 개강일 ~ 종료일 안. 휴가일은 훈련일만
  (출결 설정의 수업 요일, 공휴일·휴강일 제외, 설정이 없으면 기본값 V12). 훈련일은 저장하지 않고
  그때의 설정으로 다시 센다(V12).
- 겹침(V7): 승인 대기·승인인 신청과 기간(달력 날짜)이 겹치면 막는다. 취소·반려와는 겹쳐도 된다.
"""

import calendar
import uuid
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from enum import StrEnum
from typing import Protocol

from app.contexts.attendance.domain.schedule import is_monitoring_day
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.shared.domain import AggregateRoot
from app.shared.errors import BusinessRuleViolation, ConflictError

REASON_MAX_LENGTH = 200
REJECT_REASON_MAX_LENGTH = 300
DEFAULT_REASON = "개인 사정으로 인한 휴가"  # 사유를 비우면 PDF에 넣는 문구 (V6)


class VacationStatus(StrEnum):
    PENDING = "PENDING"  # 승인 대기
    APPROVED = "APPROVED"  # 승인
    REJECTED = "REJECTED"  # 반려
    CANCELED = "CANCELED"  # 수강생 취소


ACTIVE_STATUSES = frozenset({VacationStatus.PENDING, VacationStatus.APPROVED})


@dataclass(frozen=True, slots=True)
class UnitPeriod:
    number: int  # 1부터
    start: date
    end: date  # 마지막 날 (포함)


def _shift_months(day: date, months: int) -> tuple[int, int]:
    index = day.year * 12 + (day.month - 1) + months
    return index // 12, index % 12 + 1


def _period_end(opening: date, number: int) -> date:
    """N번째 단위기간의 끝 (기수 종료일로 자르기 전)."""
    year, month = _shift_months(opening, number)
    last = calendar.monthrange(year, month)[1]
    if opening.day > last:  # 그 달에 그 일이 없으면 그 달 말일
        return date(year, month, last)
    return date(year, month, opening.day) - timedelta(days=1)


def unit_periods(opening: date, closing: date) -> list[UnitPeriod]:
    """기수 개강일 ~ 종료일의 단위기간 목록 (V5)."""
    if closing < opening:
        return []
    periods: list[UnitPeriod] = []
    start = opening
    number = 1
    while start <= closing:
        end = min(_period_end(opening, number), closing)
        periods.append(UnitPeriod(number=number, start=start, end=end))
        start = end + timedelta(days=1)
        number += 1
    return periods


def earned_on(periods: Sequence[UnitPeriod], day: date) -> int:
    """`day`에 쓸 수 있게 생긴 휴가 수 = `day` 전에 끝난 단위기간 수."""
    return sum(1 for p in periods if p.end < day)


def training_days(
    start: date,
    end: date,
    settings: AttendanceSettings,
    public_holidays: Collection[date],
) -> list[date]:
    """[start, end] 안의 훈련일 (수업 요일 − 공휴일 − 휴강일, V4)."""
    days: list[date] = []
    day = start
    while day <= end:
        if is_monitoring_day(settings, day, public_holidays):
            days.append(day)
        day += timedelta(days=1)
    return days


def clean_reason(reason: str | None) -> str | None:
    text = (reason or "").strip()
    if not text:
        return None
    if len(text) > REASON_MAX_LENGTH:
        raise BusinessRuleViolation(
            f"휴가 사유는 {REASON_MAX_LENGTH}자까지 쓸 수 있습니다.",
            code="vacation_reason_too_long",
        )
    return text


@dataclass(kw_only=True, eq=False)
class VacationRequest(AggregateRoot):
    cohort_id: uuid.UUID
    student_id: uuid.UUID
    applicant_id: uuid.UUID  # 신청한 수강생 계정
    status: VacationStatus
    start_date: date
    end_date: date
    reason: str | None
    signature_image_key: str  # S3 서명 이미지 (V3)
    pdf_key: str | None = None  # S3 휴가신청서 PDF (V3)
    decided_at: datetime | None = None
    decided_by: uuid.UUID | None = None
    reject_reason: str | None = None
    canceled_at: datetime | None = None
    hrd_processed_at: datetime | None = None
    hrd_processed_by: uuid.UUID | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None

    @property
    def is_active(self) -> bool:
        return self.status in ACTIVE_STATUSES

    def overlaps(self, start: date, end: date) -> bool:
        return self.start_date <= end and start <= self.end_date


@dataclass(frozen=True, slots=True)
class VacationWindow:
    """한 수강생이 휴가를 고를 수 있는 범위와 기준 (V4·V5)."""

    opening: date  # 기수 개강일
    closing: date  # 기수 종료일
    today: date  # 한국 날짜

    @property
    def first_selectable(self) -> date:
        return max(self.opening, self.today - timedelta(days=1))


def check_new_request(
    *,
    window: VacationWindow,
    start: date,
    end: date,
    settings: AttendanceSettings,
    public_holidays: Collection[date],
    active_requests: Iterable[VacationRequest],
) -> list[date]:
    """새 신청을 검사하고 휴가로 쓰는 훈련일을 돌려준다.

    `active_requests`는 그 수강생의 신청(상태 무관)이다. 활성인 것만 겹침·사용 수에 센다.
    """
    if end < start:
        raise BusinessRuleViolation(
            "휴가 시작일은 종료일보다 늦을 수 없습니다.", code="vacation_range_invalid"
        )
    if start < window.first_selectable:
        raise BusinessRuleViolation(
            "휴가 시작일은 어제부터 고를 수 있습니다.", code="vacation_start_too_early"
        )
    if end > window.closing:
        raise BusinessRuleViolation(
            "휴가는 기수 종료일까지만 신청할 수 있습니다.", code="vacation_after_cohort_end"
        )
    days = training_days(start, end, settings, public_holidays)
    if not days:
        raise BusinessRuleViolation(
            "고른 기간에 훈련일이 없습니다.", code="vacation_no_training_day"
        )
    active = [r for r in active_requests if r.is_active]
    if any(r.overlaps(start, end) for r in active):
        raise ConflictError(
            "같은 날에 승인 대기·승인된 휴가가 있습니다. 기존 신청을 취소한 뒤 다시 신청하세요.",
            code="vacation_overlap",
        )
    used: list[date] = []
    for r in active:
        used.extend(training_days(r.start_date, r.end_date, settings, public_holidays))
    periods = unit_periods(window.opening, window.closing)
    all_days = sorted([*used, *days])
    for day in days:
        taken = sum(1 for d in all_days if d <= day)
        if taken > earned_on(periods, day):
            raise BusinessRuleViolation(
                f"{day.month}월 {day.day}일에 쓸 수 있는 휴가가 없습니다.",
                code="vacation_not_earned",
            )
    return days


class VacationRequestRepository(Protocol):
    async def add(self, request: VacationRequest) -> VacationRequest: ...

    async def get(self, request_id: uuid.UUID, *, lock: bool = False) -> VacationRequest | None: ...

    async def of_student(self, student_id: uuid.UUID) -> list[VacationRequest]:
        """그 수강생의 신청 전부 (시작일 순)."""
        ...
