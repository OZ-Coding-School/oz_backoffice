"""출결 발송 큐 규칙 (decisions T21·T58, 원본 outbox, 계획 AT-13a). 순수 함수만 둔다.

상태 PENDING → SENDING(lease) → SENT | FAILED | UNCERTAIN | CANCELLED.
- lease(30초)가 지나도 SENDING이면 작업이 중간에 멈춘 것으로 보고 UNCERTAIN(화면 '확인 필요').
  자동으로 다시 보내지 않는다. UNCERTAIN은 이 경우뿐이다(T97, 2026-12-28).
- Slack이 끝까지 429면 1분 뒤 다시(시도 4번까지, 넘으면 FAILED).
- 그 밖의 오류(연결 실패·시간 초과·응답 중 끊김·이상한 응답·5xx·채널 없음·인증 등)는 요청 실패로
  보고 FAILED. 자동으로 다시 보내지 않고 운영진이 [다시 보내기]로 보낸다(최대 3번, T97 ④).
- 보낸 메시지 고치기(처리 줄)는 5번까지 1분 간격으로 다시 한다.
- 수강생 DM(Discord)도 같은 상태·재시도 규칙을 쓴다(R-3a).
- 종료 요약·미퇴실 공유·미퇴실 DM은 보낼 시각부터 30분 안에만 보낸다(`until`, T89 ②).
- 입실 점검 DM은 히스토리 없이 수강생 × 날짜 × 종류 하나다(T94 ③).
"""

import hashlib
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from app.contexts.attendance.domain.enums import DeliveryStatus

SEND_LEASE = timedelta(seconds=30)
EDIT_LEASE = timedelta(seconds=30)
RETRY_AFTER = timedelta(minutes=1)
MAX_SEND_ATTEMPTS = 4
MAX_UPDATE_ATTEMPTS = 5
BATCH_SIZE = 50
SEND_WINDOW = timedelta(minutes=30)  # 요약·미퇴실 DM을 늦게라도 보내는 시간 (T89 ②)

RATE_LIMITED = frozenset({"ratelimited", "http_429"})
MAX_MANUAL_RETRIES = 3  # 운영진 [다시 보내기] (T97 ④)
VACATION_DAY = "vacation_day"  # 승인된 휴가 날이라 보내지 않고 취소한 이유 (VA-3c-1, V17)


@dataclass(frozen=True, slots=True)
class AlertJob:
    """보내려고 잡은 즉시 알림 한 건. `claimed_at`(= sending_at)으로 결과를 기록한다."""

    id: str
    cohort_id: uuid.UUID
    history_id: uuid.UUID
    attempts: int  # 이번 시도를 센 값
    claimed_at: datetime
    manual: bool = False  # 운영진 [다시 보내기] — 날·마지막 시각이 지나도 보낸다 (T97 ④)


@dataclass(frozen=True, slots=True)
class DmJob:
    """보내려고 잡은 수강생 DM 한 건. 기록은 즉시 알림과 같이 `claimed_at`으로."""

    id: str
    cohort_id: uuid.UUID
    student_id: uuid.UUID
    history_id: uuid.UUID | None  # 입실 점검 DM은 히스토리 없이 날짜·시각만 (T94 ③)
    attempts: int
    claimed_at: datetime
    notice: str | None = None  # 큐에 넣을 때 정한 DM 종류 (`DmKind` 값)
    until: datetime | None = None  # 이때까지만 보낸다 (미퇴실 DM, T89 ②)
    day: date | None = None  # 히스토리 없는 DM의 날짜
    at: datetime | None = None  # 히스토리 없는 DM의 일이 생긴 시각 (점검 시각)
    manual: bool = False  # 운영진 [다시 보내기] (T97 ④)


@dataclass(frozen=True, slots=True)
class SummaryJob:
    """보내려고 잡은 기수 × 날짜 Slack 요약 한 건 (종료 요약·미퇴실 공유, R-4)."""

    id: str
    cohort_id: uuid.UUID
    notice: str  # `SlackAlertKind` 값 (END_SUMMARY | NO_CHECKOUT_SHARE)
    day: date  # 요약하는 날 (미퇴실 공유는 미퇴실 날)
    until: datetime  # 이때까지만 보낸다 (T89 ②)
    history_ids: tuple[uuid.UUID, ...]  # 미퇴실 공유의 미퇴실 히스토리 (0시~0시 10분 조회분)
    attempts: int
    claimed_at: datetime
    manual: bool = False  # 운영진 [다시 보내기] (T97 ④)


SendJob = AlertJob | DmJob | SummaryJob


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
    return SendOutcome(DeliveryStatus.FAILED, reason)


def update_retry(*, attempts: int, now: datetime) -> datetime | None:
    """메시지 고치기 실패 뒤 다음 시도 시각 (이유와 관계없이 5번까지). 더 하지 않으면 None."""
    if attempts >= MAX_UPDATE_ATTEMPTS:
        return None
    return now + RETRY_AFTER


def entry_dm_id(kind: str, student_id: uuid.UUID, day: date) -> str:
    """입실 점검 DM 발송 id: sha256(STUDENT_DM:ENTRY:{종류}:{수강생}:{날짜}:DISCORD)."""
    raw = f"STUDENT_DM:ENTRY:{kind}:{student_id}:{day.isoformat()}:DISCORD"
    return hashlib.sha256(raw.encode()).hexdigest()
