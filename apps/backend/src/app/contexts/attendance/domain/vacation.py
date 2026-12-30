"""수강생 휴가 신청 규칙 (decisions V1~V14). 순수 규칙만 둔다.

- 단위기간(V5): 달력(역) 기준 1개월. N번째 단위기간의 끝 = 기수 개강일의 일(day)을 N개월 뒤
  달로 옮긴 날의 전날, 그 달에 그 일이 없으면 그 달 말일. 다음 단위기간은 앞 끝 다음 날부터.
  기수 종료일을 넘지 않고, 남은 1개월 미만도 하나의 단위기간이다.
- 저장(V13): 신청 한 건(신청 묶음) 안에 훈련일마다 하루 휴가를 하나씩 둔다. 승인·반려는 신청
  묶음 단위, 취소는 날짜를 골라 하고 같이 취소한 날이 취소 묶음 하나가 된다.
- 휴가 수(V5·V6·V13): 날짜 `d`에 쓸 수 있는 휴가 수는 `d` 전에 끝난 단위기간 수다. 차감되는 날
  = 사용 중인 날(승인 대기·승인) + 반납 대기인 취소한 날(HRD에 반영된 뒤 취소해 운영진의 HRD
  처리 완료를 기다리는 날). 모든 날짜 `d`에서 `d` 이하의 차감되는 날 수가 그 수를 넘으면 안 된다.
- 날짜(V4): 시작일은 어제(한국 날짜)부터, 종료일은 기수 종료일까지. 휴가일은 훈련일만(출결 설정의
  수업 요일, 공휴일·휴강일 제외, 설정이 없으면 기본값). 신청할 때 센 훈련일을 저장한다(V13).
- 겹침(V7·V13): 같은 날에 사용 중인 휴가가 있으면 막는다. 취소·반려한 날은 비어 있다.
- 취소(V8·V13): 수강생은 사용 중인 날을 그날까지 취소한다. HRD 처리 완료된 승인 신청의 날을
  취소하면 그 취소 묶음은 HRD 처리가 필요하고, 처리 완료 때 휴가 수가 돌아온다. 그 밖의 취소는
  바로 돌아온다.
- 운영진 처리(V14): 승인·반려는 승인 대기 신청 묶음만(반려 사유 필수 300자). 운영진도 날짜를 골라
  그날까지 취소할 수 있고 사유가 필수다. [HRD 처리 완료]는 승인 신청 묶음과 HRD 처리가 필요한
  취소 묶음에 각각 누르고 되돌리지 않는다.
"""

import calendar
import uuid
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from enum import StrEnum
from itertools import pairwise
from typing import Protocol

from app.contexts.attendance.domain.schedule import is_monitoring_day
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.shared.domain import AggregateRoot, Entity
from app.shared.errors import BusinessRuleViolation, ConflictError, NotFoundError

REASON_MAX_LENGTH = 200
REJECT_REASON_MAX_LENGTH = 300
CANCEL_REASON_MAX_LENGTH = 300  # 운영진 취소 사유 (필수)
DEFAULT_REASON = "개인 사정으로 인한 휴가"  # 사유를 비우면 PDF에 넣는 문구 (V6)


class VacationStatus(StrEnum):
    """신청 묶음 상태."""

    PENDING = "PENDING"  # 승인 대기
    APPROVED = "APPROVED"  # 승인
    REJECTED = "REJECTED"  # 반려
    CANCELED = "CANCELED"  # 모든 날을 취소함


class VacationDayStatus(StrEnum):
    """하루 휴가 상태."""

    ACTIVE = "ACTIVE"  # 사용 중 (신청 묶음이 승인 대기·승인)
    CANCELED = "CANCELED"  # 수강생 취소
    REJECTED = "REJECTED"  # 신청 묶음 반려


ACTIVE_STATUSES = frozenset({VacationStatus.PENDING, VacationStatus.APPROVED})


@dataclass(frozen=True, slots=True)
class ApprovedVacation:
    """승인된 휴가 신청과 그 안의 사용 중인 날 (VA-3c-2, V18). 출결 화면 표시용."""

    request_id: uuid.UUID
    days: tuple[date, ...]  # 사용 중인 날, 날짜순 (비어 있지 않음)
    reason: str | None
    decided_at: datetime | None
    decided_by: uuid.UUID | None

    @property
    def start(self) -> date:
        return self.days[0]

    @property
    def end(self) -> date:
        return self.days[-1]


def upcoming_vacation(
    vacations: Iterable[ApprovedVacation], today: date
) -> ApprovedVacation | None:
    """오늘이 들었거나 오늘 뒤에 남은 날이 있는 승인된 휴가 중 가장 이른 것."""
    left = [v for v in vacations if v.end >= today]
    return min(left, key=lambda v: (v.start, str(v.request_id)), default=None)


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
    if opening.day > last:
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


def _required_text(text: str | None, *, label: str, limit: int, code: str) -> str:
    cleaned = (text or "").strip()
    if not cleaned:
        raise BusinessRuleViolation(f"{label}를 입력하세요.", code=f"{code}_required")
    if len(cleaned) > limit:
        raise BusinessRuleViolation(
            f"{label}는 {limit}자까지 쓸 수 있습니다.", code=f"{code}_too_long"
        )
    return cleaned


@dataclass(kw_only=True, eq=False)
class VacationDay(Entity):
    """신청 묶음 안의 하루 휴가 (훈련일 하루 = 휴가 1개)."""

    day: date
    status: VacationDayStatus = VacationDayStatus.ACTIVE
    cancellation_id: uuid.UUID | None = None  # 취소한 날이면 취소 묶음


@dataclass(kw_only=True, eq=False)
class VacationCancellation(Entity):
    """같이 취소한 날의 묶음 (V13)."""

    canceled_at: datetime
    canceled_by: uuid.UUID
    requires_hrd: bool  # HRD에 반영된 날을 취소함 → 운영진 HRD 처리 완료 때 반납
    reason: str | None = None  # 운영진 취소 사유 (수강생 취소는 없음)
    hrd_processed_at: datetime | None = None
    hrd_processed_by: uuid.UUID | None = None

    @property
    def refund_pending(self) -> bool:
        """반납 대기: HRD 처리가 필요한데 아직 처리 완료가 아니다."""
        return self.requires_hrd and self.hrd_processed_at is None

    def mark_hrd_processed(self, *, by: uuid.UUID, now: datetime) -> None:
        """[HRD 처리 완료] — 되돌리지 않는다 (V14)."""
        if not self.requires_hrd:
            raise BusinessRuleViolation(
                "HRD 처리가 필요 없는 취소입니다.", code="vacation_cancellation_no_hrd"
            )
        if self.hrd_processed_at is not None:
            raise ConflictError(
                "이미 HRD 처리 완료한 취소입니다.", code="vacation_hrd_already_processed"
            )
        self.hrd_processed_at = now
        self.hrd_processed_by = by


@dataclass(kw_only=True, eq=False)
class VacationRequest(AggregateRoot):
    """신청 묶음: 한 번 신청한 기간·사유·서명·휴가신청서 PDF와 그 안의 하루 휴가들."""

    cohort_id: uuid.UUID
    student_id: uuid.UUID
    applicant_id: uuid.UUID  # 신청한 수강생 계정
    status: VacationStatus
    start_date: date  # 신청한 기간 (달력 날짜)
    end_date: date
    reason: str | None
    signature_image_key: str  # S3 서명 이미지 (V3)
    pdf_key: str | None = None  # S3 휴가신청서 PDF (V3)
    decided_at: datetime | None = None
    decided_by: uuid.UUID | None = None
    reject_reason: str | None = None
    canceled_at: datetime | None = None  # 모든 날을 취소한 시각
    hrd_processed_at: datetime | None = None  # 승인 신청의 [HRD 처리 완료] (V8)
    hrd_processed_by: uuid.UUID | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    days: list[VacationDay] = field(default_factory=list)
    cancellations: list[VacationCancellation] = field(default_factory=list)

    @property
    def is_active(self) -> bool:
        return self.status in ACTIVE_STATUSES

    @property
    def active_days(self) -> list[date]:
        return sorted(d.day for d in self.days if d.status is VacationDayStatus.ACTIVE)

    def refund_pending_days(self) -> list[date]:
        pending = {c.id for c in self.cancellations if c.refund_pending}
        return sorted(
            d.day
            for d in self.days
            if d.status is VacationDayStatus.CANCELED and d.cancellation_id in pending
        )

    def charged_days(self) -> list[date]:
        """휴가 수에서 빠지는 날 = 사용 중 + 반납 대기 (V13)."""
        return sorted([*self.active_days, *self.refund_pending_days()])

    @property
    def hrd_pending(self) -> bool:
        """HRD 처리 대기: 승인했는데 HRD 처리 전이거나, 반납 대기인 취소 묶음이 있다."""
        return (self.status is VacationStatus.APPROVED and self.hrd_processed_at is None) or any(
            c.refund_pending for c in self.cancellations
        )

    def cancellation(self, cancellation_id: uuid.UUID) -> VacationCancellation:
        for c in self.cancellations:
            if c.id == cancellation_id:
                return c
        raise NotFoundError("취소 내역을 찾을 수 없습니다.", code="vacation_cancellation_not_found")

    def _require_pending(self) -> None:
        if self.status is not VacationStatus.PENDING:
            raise ConflictError(
                "승인 대기인 휴가만 승인·반려할 수 있습니다.", code="vacation_not_pending"
            )

    def approve(self, *, by: uuid.UUID, now: datetime) -> None:
        """신청 묶음을 승인한다. 취소하지 않은 날만 승인된다 (V13 ②)."""
        self._require_pending()
        self.status = VacationStatus.APPROVED
        self.decided_at = now
        self.decided_by = by

    def reject(self, *, by: uuid.UUID, now: datetime, reason: str | None) -> None:
        """신청 묶음을 반려한다. 남은 날은 모두 반려 (V6)."""
        self._require_pending()
        self.reject_reason = _required_text(
            reason, label="반려 사유", limit=REJECT_REASON_MAX_LENGTH, code="vacation_reject_reason"
        )
        self.status = VacationStatus.REJECTED
        self.decided_at = now
        self.decided_by = by
        for day in self.days:
            if day.status is VacationDayStatus.ACTIVE:
                day.status = VacationDayStatus.REJECTED

    def mark_hrd_processed(self, *, by: uuid.UUID, now: datetime) -> None:
        """승인 신청 묶음의 [HRD 처리 완료] — 되돌리지 않는다 (V14)."""
        if self.status is not VacationStatus.APPROVED:
            raise BusinessRuleViolation(
                "승인된 휴가만 HRD 처리 완료로 표시할 수 있습니다.",
                code="vacation_not_approved",
            )
        if self.hrd_processed_at is not None:
            raise ConflictError(
                "이미 HRD 처리 완료한 휴가입니다.", code="vacation_hrd_already_processed"
            )
        self.hrd_processed_at = now
        self.hrd_processed_by = by

    def cancel_days(
        self,
        days: Collection[date],
        *,
        by: uuid.UUID,
        now: datetime,
        today: date,
        staff_reason: str | None = None,
        by_staff: bool = False,
    ) -> VacationCancellation:
        """고른 날을 취소하고 취소 묶음을 만든다. `today`는 한국 날짜.

        운영진 취소(`by_staff`)는 사유가 필수다(V14). 기한은 수강생과 같이 그날까지.
        """
        reason = (
            _required_text(
                staff_reason,
                label="취소 사유",
                limit=CANCEL_REASON_MAX_LENGTH,
                code="vacation_cancel_reason",
            )
            if by_staff
            else None
        )
        if not self.is_active:
            raise BusinessRuleViolation(
                "승인 대기·승인된 휴가만 취소할 수 있습니다.", code="vacation_not_cancelable"
            )
        targets = set(days)
        if not targets:
            raise BusinessRuleViolation("취소할 날을 고르세요.", code="vacation_cancel_empty")
        by_day = {d.day: d for d in self.days if d.status is VacationDayStatus.ACTIVE}
        if missing := sorted(targets - by_day.keys()):
            first = missing[0]
            raise BusinessRuleViolation(
                f"{first.month}월 {first.day}일은 취소할 수 있는 휴가가 아닙니다.",
                code="vacation_day_not_active",
            )
        if late := sorted(d for d in targets if d < today):
            first = late[0]
            raise BusinessRuleViolation(
                f"{first.month}월 {first.day}일 휴가는 그날까지만 취소할 수 있습니다.",
                code="vacation_cancel_too_late",
            )
        cancellation = VacationCancellation(
            canceled_at=now,
            canceled_by=by,
            reason=reason,
            requires_hrd=(
                self.status is VacationStatus.APPROVED and self.hrd_processed_at is not None
            ),
        )
        for target in targets:
            day = by_day[target]
            day.status = VacationDayStatus.CANCELED
            day.cancellation_id = cancellation.id
        self.cancellations.append(cancellation)
        if not self.active_days:
            self.status = VacationStatus.CANCELED
            self.canceled_at = now
        return cancellation


@dataclass(frozen=True, slots=True)
class VacationWindow:
    """한 수강생이 휴가를 고를 수 있는 범위와 기준 (V4·V5)."""

    opening: date  # 기수 개강일
    closing: date  # 기수 종료일
    today: date  # 한국 날짜

    @property
    def first_selectable(self) -> date:
        return max(self.opening, self.today - timedelta(days=1))


def _shortage_day(
    periods: Sequence[UnitPeriod], charged: Sequence[date], since: date
) -> date | None:
    """`since` 이후 날짜 중 그날까지 차감되는 날 수가 생긴 휴가 수를 넘는 첫 날."""
    ordered = sorted(charged)
    for day in sorted({d for d in ordered if d >= since}):
        taken = sum(1 for d in ordered if d <= day)
        if taken > earned_on(periods, day):
            return day
    return None


def _charged(requests: Iterable[VacationRequest]) -> list[date]:
    return [d for r in requests for d in r.charged_days()]


def _occupied(requests: Iterable[VacationRequest]) -> set[date]:
    return {d for r in requests for d in r.active_days}


def check_new_request(
    *,
    window: VacationWindow,
    start: date,
    end: date,
    settings: AttendanceSettings,
    public_holidays: Collection[date],
    existing: Iterable[VacationRequest],
) -> list[date]:
    """새 신청을 검사하고 휴가로 쓰는 훈련일을 돌려준다. `existing`은 그 수강생의 신청 전부."""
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
    requests = list(existing)
    if _occupied(requests) & set(days):
        raise ConflictError(
            "같은 날에 승인 대기·승인된 휴가가 있습니다. 기존 신청을 취소한 뒤 다시 신청하세요.",
            code="vacation_overlap",
        )
    periods = unit_periods(window.opening, window.closing)
    short = _shortage_day(periods, [*_charged(requests), *days], since=days[0])
    if short is not None:
        raise BusinessRuleViolation(
            f"휴가가 모자랍니다. {short.month}월 {short.day}일까지 쓸 수 있는 휴가는 "
            f"{earned_on(periods, short)}개입니다.",
            code="vacation_not_earned",
        )
    return days


class SelectableState(StrEnum):
    AVAILABLE = "AVAILABLE"  # 그날 하루를 신청할 수 있음
    OCCUPIED = "OCCUPIED"  # 이미 사용 중인 휴가가 있음
    NOT_EARNED = "NOT_EARNED"  # 휴가가 모자람


@dataclass(frozen=True, slots=True)
class SelectableDay:
    day: date
    state: SelectableState


@dataclass(frozen=True, slots=True)
class VacationBalance:
    """내 휴가 현황 (V5·V13)."""

    periods: list[UnitPeriod]
    total_count: int  # 과정 전체에서 쓸 수 있는 휴가 수
    earned_count: int  # 오늘까지 생긴 휴가 수
    used_count: int  # 사용 중 (승인 대기·승인)
    pending_count: int  # 그중 승인 대기
    refund_pending_count: int  # 반납 대기 (취소 뒤 HRD 처리 완료 전)
    remaining_count: int  # total − used − refund_pending
    selectable_days: list[SelectableDay]  # 어제 ~ 기수 종료일의 훈련일
    approved_count: int = 0  # 사용 = 승인된 사용 중인 날 + 반납 대기 (V20)
    unused_count: int = 0  # 미사용 = earned − used − refund_pending, 0 아래는 0 (V20)
    next_earn_date: date | None = None  # 다음에 휴가가 생기는 날 (V20)


def vacation_balance(
    *,
    window: VacationWindow,
    settings: AttendanceSettings,
    public_holidays: Collection[date],
    existing: Iterable[VacationRequest],
) -> VacationBalance:
    requests = list(existing)
    periods = unit_periods(window.opening, window.closing)
    charged = _charged(requests)
    occupied = _occupied(requests)
    refund_pending = [d for r in requests for d in r.refund_pending_days()]
    pending = sum(len(r.active_days) for r in requests if r.status is VacationStatus.PENDING)
    total = earned_on(periods, window.closing)
    selectable: list[SelectableDay] = []
    first = window.first_selectable
    if first <= window.closing:
        for day in training_days(first, window.closing, settings, public_holidays):
            if day in occupied:
                state = SelectableState.OCCUPIED
            elif _shortage_day(periods, [*charged, day], since=day) is not None:
                state = SelectableState.NOT_EARNED
            else:
                state = SelectableState.AVAILABLE
            selectable.append(SelectableDay(day=day, state=state))
    return VacationBalance(
        periods=periods,
        total_count=total,
        earned_count=earned_on(periods, window.today),
        used_count=len(occupied),
        pending_count=pending,
        refund_pending_count=len(refund_pending),
        remaining_count=total - len(occupied) - len(refund_pending),
        selectable_days=selectable,
        approved_count=len(occupied) - pending + len(refund_pending),
        unused_count=max(0, earned_on(periods, window.today) - len(charged)),
        next_earn_date=next_earn_date(periods, window.today),
    )


def next_earn_date(periods: Sequence[UnitPeriod], today: date) -> date | None:
    """다음에 휴가가 생기는 날 = 오늘이 속한(또는 다음) 단위기간이 끝난 다음 날 (V20).

    마지막 단위기간이 끝나는 날은 기수 종료일이라 그 뒤에 생기는 휴가는 쓸 수 없으므로 null.
    """
    for period, following in pairwise(periods):
        if period.end >= today:
            return following.start
    return None


def available_now(*, window: VacationWindow, existing: Iterable[VacationRequest]) -> int:
    """지금 쓸 수 있는 휴가 = 오늘까지 생긴 휴가 − 사용 중 − 반납 대기, 0 아래는 0 (알림, V15)."""
    periods = unit_periods(window.opening, window.closing)
    return max(0, earned_on(periods, window.today) - len(_charged(list(existing))))


class VacationRequestRepository(Protocol):
    async def add(self, request: VacationRequest) -> None:
        """신청 묶음과 하루 휴가를 함께 저장한다."""
        ...

    async def save_cancellation(
        self, request: VacationRequest, cancellation: VacationCancellation
    ) -> None:
        """취소 묶음을 넣고 신청 묶음·하루 휴가의 상태를 고친다."""
        ...

    async def save_decision(self, request: VacationRequest) -> None:
        """승인·반려 (반려면 사용 중인 날도 반려)."""
        ...

    async def save_hrd(self, request: VacationRequest) -> None: ...

    async def save_cancellation_hrd(self, cancellation: VacationCancellation) -> None: ...

    async def page_of_cohort(
        self,
        cohort_id: uuid.UUID,
        *,
        statuses: Collection[VacationStatus] | None,
        before: uuid.UUID | None,
        limit: int,
    ) -> list[VacationRequest]:
        """기수의 신청 최신순 (id 커서)."""
        ...

    async def status_counts(self, cohort_id: uuid.UUID) -> dict[VacationStatus, int]: ...

    async def get(self, request_id: uuid.UUID, *, lock: bool = False) -> VacationRequest | None: ...

    async def of_student(self, student_id: uuid.UUID) -> list[VacationRequest]:
        """그 수강생의 신청 전부 (시작일 순)."""
        ...

    async def lock_student(self, student_id: uuid.UUID) -> None:
        """그 수강생의 신청 검사·저장을 직렬화한다 (트랜잭션 잠금)."""
        ...

    async def page_of_applicant(
        self,
        applicant_id: uuid.UUID,
        cohort_id: uuid.UUID,
        *,
        before: uuid.UUID | None,
        limit: int,
    ) -> list[VacationRequest]:
        """내 신청 최신순 (id 커서, `before`보다 먼저 만든 것)."""
        ...
