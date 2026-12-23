"""1회 휴식 제한 초과의 경고 결정 (재설계 문서 15번, decisions T82 ②·T88). 순수 함수만 둔다.

- [제재 없음](사유 필수) / [경고 처리](사유 자동) 중 하나를 고른다. 한 번 고르면 바꿀 수 없다.
- 고를 수 있는 때는 그 휴식이 있었던 날(한국 날짜) 안이다. 자정이 지나면 남은 대기 건은
  자동으로 제재 없음이 된다(사유 `AUTO_NO_SANCTION_REASON`, 처리자 없음).
- 경고 처리로 그달 경고가 `OUTING_WARNINGS`회 이상이 되면 그날 '외출 처리 대상'이다.
"""

import uuid
from dataclasses import dataclass
from datetime import date

from app.contexts.attendance.domain.enums import WarningDecision
from app.contexts.attendance.domain.state import IntervalRow
from app.shared.errors import BusinessRuleViolation, ConflictError, NotFoundError

REASON_MAX_LENGTH = 1000
OUTING_WARNINGS = 2
AUTO_NO_SANCTION_REASON = "당일 미처리로 자동 제재 없음"
CHOICES = frozenset({WarningDecision.NO_SANCTION, WarningDecision.WARNED})


def warned_reason(break_limit: int) -> str:
    """경고 처리의 자동 사유 (경고 부여 확정 DM의 사유와 같다)."""
    return f"운영진에게 사전 공유 없이 휴식 제한 기준({break_limit}분)을 초과한 것으로 확인됨."


@dataclass(frozen=True, slots=True)
class WarningTarget:
    """경고 결정 대상 휴식 (1회 제한을 넘은 휴식)."""

    cohort_id: uuid.UUID
    student_id: uuid.UUID
    attend_date: date
    interval: IntervalRow
    history_id: uuid.UUID | None  # 그 휴식의 '1회 휴식 제한 초과' 히스토리 (Slack 알림 근거)


def require_target(target: WarningTarget | None) -> WarningTarget:
    """1회 제한을 넘은 휴식만 결정 대상이다."""
    if target is None or target.interval.warning_decision is None:
        raise NotFoundError("1회 휴식 제한 초과 휴식을 찾을 수 없습니다.", code="warning_not_found")
    return target


def resolve_reason(
    target: WarningTarget,
    decision: WarningDecision,
    reason: str | None,
    *,
    today: date,
    break_limit: int,
) -> str:
    """고를 수 있는지 보고 저장할 사유를 돌려준다. 못 고르면 `AppError`."""
    if decision not in CHOICES:
        raise BusinessRuleViolation(
            "제재 없음 또는 경고 처리만 고를 수 있습니다.", code="warning_decision_invalid"
        )
    if target.interval.warning_decision is not WarningDecision.PENDING:
        raise ConflictError(
            "이미 처리한 휴식입니다. 처리는 바꿀 수 없습니다.", code="warning_already_decided"
        )
    if target.attend_date != today:
        raise BusinessRuleViolation(
            "경고 처리는 휴식이 있었던 날 안에만 할 수 있습니다.", code="warning_decision_closed"
        )
    if decision is WarningDecision.WARNED:
        return warned_reason(break_limit)
    text = (reason or "").strip()
    if not text:
        raise BusinessRuleViolation(
            "제재 없음은 사유를 입력해야 합니다.", code="warning_reason_required"
        )
    if len(text) > REASON_MAX_LENGTH:
        raise BusinessRuleViolation(
            f"사유는 {REASON_MAX_LENGTH:,}자까지 입력할 수 있습니다.",
            code="warning_reason_too_long",
        )
    return text


def is_outing_target(decision: WarningDecision, monthly_warnings: int) -> bool:
    """경고 처리로 그달 경고가 2회 이상이 됐는지 (`monthly_warnings`는 이번 결정을 넣은 수)."""
    return decision is WarningDecision.WARNED and monthly_warnings >= OUTING_WARNINGS
