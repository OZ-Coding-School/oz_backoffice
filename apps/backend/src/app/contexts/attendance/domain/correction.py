"""출결 정정 기록 규칙 (decisions T56·T57, 계획 AT-12b).

- 근거는 같은 수강생·같은 날의 확인 필요 히스토리 하나 이상이다. 정정 기록에 묶이면 그 히스토리는
  '출결 정정 완료' 확인 완료가 되고, 근거에서 빼면 확인 대기로 돌아간다.
- 요청 내용은 출결 코드(여러 개)와 사유뿐이다(T71). 출석·결석은 혼자만,
  지각·외출·조퇴는 함께 고를 수 있다.
- 반영 대기인 동안 요청 출결·사유·근거를 고칠 수 있다. 반영됨·미반영은 고칠 수 없다.
  정정 기록은 취소할 수 없다(T70 ④). '취소' 상태는 그 전에 취소된 기록에만 남아 있다.
  같은 수강생·날짜에 반영 대기 정정은 하나다(DB 부분 유일).
- 반영 비교는 그날이 지난 뒤 받은 HRD 값과만 한다. HRD 코드가 요청한
  출결 중 하나면 '반영됨'이다(T71). 한 번 반영되면 HRD가 다시 바뀌어도 그대로 둔다.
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
from app.contexts.attendance.domain.history_check import HistoryRecord
from app.contexts.attendance.domain.hrd_sync import HrdDayValues
from app.shared.errors import BusinessRuleViolation, ConflictError

REASON_MAX_LENGTH = 1000
REFLECT_DEADLINE = timedelta(days=30)

# 정정으로 요청할 수 있는 HRD 출결 코드 (T56 ⑤)
RequestedCode = Literal["01", "02", "03", "04", "05"]
REQUESTED_CODES: tuple[RequestedCode, ...] = ("01", "02", "03", "04", "05")
CODE_NAMES: dict[str, str] = {"01": "출석", "02": "결석", "03": "지각", "04": "외출", "05": "조퇴"}
# 다른 출결과 함께 고를 수 없는 코드: 출석·결석 (T71)
SOLE_CODES: frozenset[str] = frozenset({"01", "02"})


class CorrectionStatus(StrEnum):
    PENDING = "PENDING"  # 반영 대기
    REFLECTED = "REFLECTED"  # 반영됨
    NOT_REFLECTED = "NOT_REFLECTED"  # 미반영 (30일)
    CANCELED = "CANCELED"  # 취소


@dataclass(frozen=True, slots=True)
class CorrectionRequest:
    """요청 내용: 출결 코드(코드 순, 겹치지 않음)와 사유 (T71)."""

    codes: tuple[RequestedCode, ...]
    reason: str


@dataclass(frozen=True, slots=True)
class Correction:
    """`attendance_corrections` 한 행과 근거 히스토리 id."""

    id: uuid.UUID
    cohort_id: uuid.UUID
    student_id: uuid.UUID
    attend_date: date
    request: CorrectionRequest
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
    """수강생 DM에 보일 요청 출결: '지각·조퇴' (T63 ⑦, T71)."""
    return "·".join(CODE_NAMES.get(code, code) for code in request.codes)


def _rule(message: str, code: str) -> BusinessRuleViolation:
    return BusinessRuleViolation(message, code=code)


def validate_request(request: CorrectionRequest) -> CorrectionRequest:
    """요청 출결·사유를 검사한다. 코드는 겹침을 없애 코드 순으로, 사유는 앞뒤 공백을 지운다."""
    codes = tuple(sorted(set(request.codes)))
    if not codes:
        raise _rule("요청 출결을 하나 이상 고르세요.", "attendance_correction_code_required")
    if any(code not in REQUESTED_CODES for code in codes):
        raise _rule("요청할 수 없는 출결 코드입니다.", "attendance_correction_code_invalid")
    if len(codes) > 1 and SOLE_CODES & set(codes):
        raise _rule(
            "출석·결석은 다른 출결과 함께 고를 수 없습니다.",
            "attendance_correction_code_combination",
        )
    reason = request.reason.strip()
    if not reason:
        raise _rule("사유를 입력하세요.", "attendance_correction_reason_required")
    if len(reason) > REASON_MAX_LENGTH:
        raise _rule(
            f"사유는 {REASON_MAX_LENGTH}자까지 쓸 수 있습니다.",
            "attendance_correction_reason_too_long",
        )
    return CorrectionRequest(codes=codes, reason=reason)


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
        status=CorrectionStatus.PENDING,
        requested_by=actor_id,
        requested_at=now,
        history_ids=tuple(sorted({h.id for h in histories})),
    )


def _not_editable() -> ConflictError:
    return ConflictError(
        "반영 대기인 정정만 고칠 수 있습니다.",
        code="attendance_correction_not_editable",
    )


def update(
    correction: Correction,
    *,
    request: CorrectionRequest | None,
    histories: Sequence[HistoryRecord] | None,
) -> Correction:
    """수정. 반영 대기만 요청 출결·사유·근거를 고친다. 반영됨·미반영·취소는 막는다.

    `histories`는 새 근거 전체(그 정정에 이미 묶인 것은 확인 대기 상태로 바꿔 넘긴다).
    """
    if correction.status is CorrectionStatus.CANCELED:
        raise ConflictError(
            "취소된 정정은 고칠 수 없습니다.", code="attendance_correction_canceled"
        )
    if correction.status is not CorrectionStatus.PENDING:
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
    return updated


def matches(request: CorrectionRequest, hrd: HrdDayValues | None) -> bool:
    """다시 받은 HRD 출결 코드가 요청한 출결 중 하나인지 (T71)."""
    return hrd is not None and hrd.status_code in request.codes


def reflect(correction: Correction, hrd: HrdDayValues, now: datetime) -> Correction:
    return dataclasses.replace(
        correction, status=CorrectionStatus.REFLECTED, reflected_at=now, reflected_hrd=hrd
    )


def expire_before(now: datetime) -> datetime:
    """이 시각 이전에 처음 요청한 반영 대기 정정은 '미반영'이다."""
    return now - REFLECT_DEADLINE
