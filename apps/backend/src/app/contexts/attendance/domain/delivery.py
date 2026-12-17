"""출결 발송 큐 규칙 (decisions T21·T58, 원본 outbox, 계획 AT-13a). 순수 함수만 둔다.

상태 PENDING → SENDING(lease) → SENT | FAILED | UNCERTAIN | CANCELLED.
- lease(30초)가 지나도 SENDING이면 전달 여부를 모르므로 UNCERTAIN. 자동으로 다시 보내지 않는다.
- Slack이 끝까지 429면 1분 뒤 다시(시도 4번까지, 넘으면 FAILED).
- 네트워크 오류·5xx·이상한 응답은 전달됐을 수도 있어 UNCERTAIN.
- 그 밖의 Slack 오류(채널 없음·봇이 채널에 없음·인증 등)는 FAILED.
- 보낸 메시지 고치기(처리 줄)는 5번까지 1분 간격으로 다시 한다.
"""

import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from app.contexts.attendance.domain.enums import DeliveryStatus, DmKind

SEND_LEASE = timedelta(seconds=30)
EDIT_LEASE = timedelta(seconds=30)
RETRY_AFTER = timedelta(minutes=1)
MAX_SEND_ATTEMPTS = 4
MAX_UPDATE_ATTEMPTS = 5
BATCH_SIZE = 50

RATE_LIMITED = frozenset({"ratelimited", "http_429"})
UNKNOWN_RESULT = frozenset({"network_error", "invalid_response"})


@dataclass(frozen=True, slots=True)
class AlertJob:
    """보내려고 잡은 즉시 알림 한 건. `claimed_at`(= sending_at)으로 결과를 기록한다."""

    id: str
    cohort_id: uuid.UUID
    history_id: uuid.UUID
    attempts: int  # 이번 시도를 센 값
    claimed_at: datetime


@dataclass(frozen=True, slots=True)
class SummaryJob:
    """보내려고 잡은 아침 요약 한 건 (AT-13b-2). 기록은 즉시 알림과 같이 `claimed_at`으로."""

    id: str
    cohort_id: uuid.UUID
    day: date  # 요약할 날 (전날)
    attempts: int
    claimed_at: datetime


@dataclass(frozen=True, slots=True)
class DmJob:
    """보내려고 잡은 수강생 DM 한 건 (AT-13c-2a, T62). 기록은 즉시 알림과 같이 `claimed_at`으로."""

    id: str
    cohort_id: uuid.UUID
    student_id: uuid.UUID
    kind: DmKind
    at: datetime  # 일이 생긴 시각 (값 기준)
    history_id: uuid.UUID | None
    break_id: uuid.UUID | None
    expires_at: datetime | None
    attempts: int
    claimed_at: datetime
    values: tuple[tuple[str, str], ...] = ()  # 만들 때 정한 문구 값 (처리 결과·정정)
    correction_id: uuid.UUID | None = None  # 출결 정정 DM


@dataclass(frozen=True, slots=True)
class UpdateJob:
    """고치려고 잡은 보낸 메시지 한 건. `claimed_until`(= 잡은 뒤의 update_due_at)으로 기록한다."""

    id: str
    cohort_id: uuid.UUID
    history_id: uuid.UUID
    channel_id: str
    ts: str
    attempts: int  # 이번 시도를 센 값
    claimed_until: datetime


@dataclass(frozen=True, slots=True)
class SendOutcome:
    status: DeliveryStatus  # PENDING이면 `due_at`에 다시
    error: str | None = None
    due_at: datetime | None = None


def failure_outcome(reason: str, *, attempts: int, now: datetime) -> SendOutcome:
    """발송 실패 결과. `attempts`는 이번 시도를 센 값."""
    if reason in RATE_LIMITED:
        if attempts >= MAX_SEND_ATTEMPTS:
            return SendOutcome(DeliveryStatus.FAILED, reason)
        return SendOutcome(DeliveryStatus.PENDING, reason, now + RETRY_AFTER)
    if reason in UNKNOWN_RESULT or reason.startswith("http_5"):
        return SendOutcome(DeliveryStatus.UNCERTAIN, reason)
    return SendOutcome(DeliveryStatus.FAILED, reason)


def update_retry(*, attempts: int, now: datetime) -> datetime | None:
    """메시지 고치기 실패 뒤 다음 시도 시각 (이유와 관계없이 5번까지). 더 하지 않으면 None."""
    if attempts >= MAX_UPDATE_ATTEMPTS:
        return None
    return now + RETRY_AFTER
