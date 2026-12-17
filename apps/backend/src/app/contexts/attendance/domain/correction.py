"""출결 정정 기록 규칙 (decisions T56·T57, 계획 AT-12b).

- 근거는 같은 수강생·같은 날의 확인 필요 히스토리 하나 이상이다. 정정 기록에 묶이면 그 히스토리는
  '정정 요청함' 확인 완료가 되고, 정정을 취소하거나 근거에서 빼면 확인 대기로 돌아간다.
- 반영 대기인 동안 요청 내용·사유·메모·근거를 고치거나 취소할 수 있다. 반영됨·미반영은 메모만.
  같은 수강생·날짜에 반영 대기 정정은 하나다(DB 부분 유일).
- 반영 비교는 그날이 지난 뒤 받은 HRD 값과만 한다. 코드가 같고, 요청 시각을 적었으면 시각도 같으면
  '반영됨'이다. 한 번 반영되면 HRD가 다시 바뀌어도 그대로 둔다.
- 처음 요청한 뒤 30일이 지나도 반영되지 않으면 '미반영'으로 두고 더 조회하지 않는다.
"""

import dataclasses
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from enum import StrEnum
from typing import Literal

from app.contexts.attendance.domain.enums import CheckResult, CheckStatus
from app.contexts.attendance.domain.history_check import MEMO_MAX_LENGTH, HistoryRecord
from app.contexts.attendance.domain.hrd_sync import HrdDayValues
from app.shared.errors import BusinessRuleViolation, ConflictError

REASON_MAX_LENGTH = 1000
REFLECT_DEADLINE = timedelta(days=30)

# 정정으로 요청할 수 있는 HRD 출결 코드 (T56 ⑤)
RequestedCode = Literal["01", "02", "03", "04", "05"]
REQUESTED_CODES: tuple[RequestedCode, ...] = ("01", "02", "03", "04", "05")
CODE_NAMES: dict[str, str] = {"01": "출석", "02": "결석", "03": "지각", "04": "외출", "05": "조퇴"}


class CorrectionStatus(StrEnum):
    PENDING = "PENDING"  # 반영 대기
    REFLECTED = "REFLECTED"  # 반영됨
    NOT_REFLECTED = "NOT_REFLECTED"  # 미반영 (30일)
    CANCELED = "CANCELED"  # 취소


@dataclass(frozen=True, slots=True)
class CorrectionRequest:
    """요청 내용 (시각은 한국 시각 자정부터 분)."""

    code: RequestedCode
    entry_minute: int | None
    exit_minute: int | None
    reason: str


@dataclass(frozen=True, slots=True)
class Correction:
    """`attendance_corrections` 한 행과 근거 히스토리 id."""

    id: uuid.UUID
    cohort_id: uuid.UUID
    student_id: uuid.UUID
    attend_date: date
    request: CorrectionRequest
    memo: str | None
    status: CorrectionStatus
    requested_by: uuid.UUID | None
    requested_at: datetime
    history_ids: tuple[uuid.UUID, ...]
    reflected_at: datetime | None = None
    reflected_hrd: HrdDayValues | None = None  # 반영됐을 때 HRD 값
    closed_at: datetime | None = None  # 미반영·취소된 시각
    canceled_by: uuid.UUID | None = None


@dataclass(frozen=True, slots=True)
class CorrectionQuery:
    """정정 목록 조건. 정렬은 만든 순서 최신순, 커서는 마지막 항목 id."""

    start: date | None = None
    end: date | None = None
    student_id: uuid.UUID | None = None
    statuses: tuple[CorrectionStatus, ...] = ()
    before: uuid.UUID | None = None
    limit: int = 50


def request_label(request: CorrectionRequest) -> str:
    """수강생 DM에 보일 요청 출결: '지각 (입실 10:15)'. 요청 시각이 없으면 이름만 (T63 ⑦)."""
    times = [
        f"{label} {minute // 60:02d}:{minute % 60:02d}"
        for label, minute in (("입실", request.entry_minute), ("퇴실", request.exit_minute))
        if minute is not None
    ]
    name = CODE_NAMES.get(request.code, request.code)
    return f"{name} ({' · '.join(times)})" if times else name


def _rule(message: str, code: str) -> BusinessRuleViolation:
    return BusinessRuleViolation(message, code=code)


def _memo(memo: str | None) -> str | None:
    memo = (memo or "").strip() or None
    if memo is not None and len(memo) > MEMO_MAX_LENGTH:
        raise _rule(f"메모는 {MEMO_MAX_LENGTH}자까지 쓸 수 있습니다.", "attendance_memo_too_long")
    return memo


def validate_request(request: CorrectionRequest) -> CorrectionRequest:
    """요청 코드·시각·사유를 검사하고 사유 앞뒤 공백을 지운다."""
    if request.code not in REQUESTED_CODES:
        raise _rule("요청할 수 없는 출결 코드입니다.", "attendance_correction_code_invalid")
    for minute in (request.entry_minute, request.exit_minute):
        if minute is not None and not 0 <= minute <= 1439:
            raise _rule("시각이 올바르지 않습니다.", "attendance_correction_time_invalid")
    if (
        request.entry_minute is not None
        and request.exit_minute is not None
        and request.entry_minute >= request.exit_minute
    ):
        raise _rule(
            "퇴실 시각은 입실 시각보다 늦어야 합니다.", "attendance_correction_time_invalid"
        )
    reason = request.reason.strip()
    if not reason:
        raise _rule("사유를 입력하세요.", "attendance_correction_reason_required")
    if len(reason) > REASON_MAX_LENGTH:
        raise _rule(
            f"사유는 {REASON_MAX_LENGTH}자까지 쓸 수 있습니다.",
            "attendance_correction_reason_too_long",
        )
    return dataclasses.replace(request, reason=reason)


def evidence_day(histories: Sequence[HistoryRecord]) -> tuple[uuid.UUID, date]:
    """근거 히스토리를 검사하고 그 수강생·날짜를 돌려준다.

    수정할 때 그 정정에 이미 묶인 히스토리는 서비스가 `unbind`해서 넘긴다.
    """
    if not histories:
        raise _rule(
            "근거 히스토리를 하나 이상 고르세요.", "attendance_correction_evidence_required"
        )
    keys = {(h.student_id, h.attend_date) for h in histories}
    if len(keys) != 1:
        raise _rule(
            "근거 히스토리는 같은 수강생·같은 날 것이어야 합니다.",
            "attendance_correction_evidence_mixed",
        )
    for h in histories:
        if not h.needs_check:
            raise _rule(
                "확인이 필요한 히스토리만 근거로 고를 수 있습니다.",
                "attendance_correction_evidence_invalid",
            )
        if h.check_result is CheckResult.CORRECTION_REQUESTED:
            raise ConflictError(
                "이미 다른 출결 정정 기록에 묶인 히스토리입니다.",
                code="attendance_history_in_correction",
            )
    ((student_id, day),) = keys
    return student_id, day


def bind(history: HistoryRecord, *, actor_id: uuid.UUID, now: datetime) -> HistoryRecord:
    """근거로 묶인 히스토리: '정정 요청함' 확인 완료."""
    return dataclasses.replace(
        history,
        check_status=CheckStatus.DONE,
        check_result=CheckResult.CORRECTION_REQUESTED,
        checked_by=actor_id,
        checked_at=now,
    )


def unbind(history: HistoryRecord) -> HistoryRecord:
    """근거에서 빠진 히스토리: 확인 대기 (메모는 그대로)."""
    return dataclasses.replace(
        history,
        check_status=CheckStatus.PENDING,
        check_result=None,
        checked_by=None,
        checked_at=None,
    )


def create(
    *,
    correction_id: uuid.UUID,
    cohort_id: uuid.UUID,
    request: CorrectionRequest,
    memo: str | None,
    histories: Sequence[HistoryRecord],
    actor_id: uuid.UUID,
    now: datetime,
    today: date,
) -> Correction:
    request = validate_request(request)
    student_id, day = evidence_day(histories)
    if day > today:
        raise _rule("오늘 이후 날짜는 정정할 수 없습니다.", "attendance_correction_future_date")
    return Correction(
        id=correction_id,
        cohort_id=cohort_id,
        student_id=student_id,
        attend_date=day,
        request=request,
        memo=_memo(memo),
        status=CorrectionStatus.PENDING,
        requested_by=actor_id,
        requested_at=now,
        history_ids=tuple(sorted({h.id for h in histories})),
    )


def _not_editable() -> ConflictError:
    return ConflictError(
        "반영 대기인 정정만 요청 내용·근거를 고칠 수 있습니다.",
        code="attendance_correction_not_editable",
    )


def update(
    correction: Correction,
    *,
    request: CorrectionRequest | None,
    memo: str | None,
    memo_set: bool,
    histories: Sequence[HistoryRecord] | None,
) -> Correction:
    """수정. 반영 대기면 요청 내용·근거·메모, 반영됨·미반영이면 메모만, 취소는 막는다.

    `histories`는 새 근거 전체(그 정정에 이미 묶인 것은 확인 대기 상태로 바꿔 넘긴다).
    """
    if correction.status is CorrectionStatus.CANCELED:
        raise ConflictError(
            "취소된 정정은 고칠 수 없습니다.", code="attendance_correction_canceled"
        )
    if correction.status is not CorrectionStatus.PENDING and (
        request is not None or histories is not None
    ):
        raise _not_editable()
    updated = correction
    if request is not None:
        updated = dataclasses.replace(updated, request=validate_request(request))
    if histories is not None:
        student_id, day = evidence_day(histories)
        if (student_id, day) != (correction.student_id, correction.attend_date):
            raise _rule(
                "근거 히스토리는 같은 수강생·같은 날 것이어야 합니다.",
                "attendance_correction_evidence_mixed",
            )
        updated = dataclasses.replace(updated, history_ids=tuple(sorted({h.id for h in histories})))
    if memo_set:
        updated = dataclasses.replace(updated, memo=_memo(memo))
    return updated


def cancel(correction: Correction, *, actor_id: uuid.UUID, now: datetime) -> Correction:
    if correction.status is not CorrectionStatus.PENDING:
        raise ConflictError(
            "반영 대기인 정정만 취소할 수 있습니다.", code="attendance_correction_not_cancelable"
        )
    return dataclasses.replace(
        correction, status=CorrectionStatus.CANCELED, closed_at=now, canceled_by=actor_id
    )


def matches(request: CorrectionRequest, hrd: HrdDayValues | None) -> bool:
    """다시 받은 HRD 값이 요청과 같은지 (코드, 적었으면 입실·퇴실 시각도)."""
    if hrd is None or hrd.status_code != request.code:
        return False
    if request.entry_minute is not None and hrd.entry_minute != request.entry_minute:
        return False
    return request.exit_minute is None or hrd.exit_minute == request.exit_minute


def reflect(correction: Correction, hrd: HrdDayValues, now: datetime) -> Correction:
    return dataclasses.replace(
        correction, status=CorrectionStatus.REFLECTED, reflected_at=now, reflected_hrd=hrd
    )


def expire_before(now: datetime) -> datetime:
    """이 시각 이전에 처음 요청한 반영 대기 정정은 '미반영'이다."""
    return now - REFLECT_DEADLINE
