"""히스토리 확인 규칙 (decisions T53·T54 ④·T56, 계획 AT-12a).

- 확인할 수 있는 것은 확인 필요 히스토리만이다. 확인 API의 결과는 '정정 불필요'뿐이고
  '정정 요청함'은 출결 정정 기록의 근거가 될 때만 생긴다(AT-12b). 정정 기록에 묶인 히스토리는
  확인 API로 바꾸지 않는다.
- 확인에는 사유(메모)가 꼭 있어야 한다(T58 ⑤). 확인 완료 뒤에도 메모·휴식 처리를
  다시 고를 수 있다. 확인한 사람·시각은 마지막 것이다.
- '휴식으로 처리'는 수업 중 ZEP 퇴실 구간이 있었던 재입실에만 고른다. 켜면 그 구간을 하루 휴식
  누계에 넣고 하루 총량을 다시 본다. 넘으면 '하루 휴식 초과'를 새로 만든다(이미 있으면 그대로,
  끈다고 지우지 않음).
"""

import dataclasses
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Literal

from app.contexts.attendance.domain.enums import BreakKind, CheckResult, CheckStatus, HistoryType
from app.contexts.attendance.domain.schedule import DaySchedule
from app.contexts.attendance.domain.state import HistoryDraft, IntervalRow, SlackRef
from app.shared.errors import BusinessRuleViolation, ConflictError

MEMO_MAX_LENGTH = 1000

CheckFilter = Literal["pending", "done", "reference"]


@dataclass(frozen=True, slots=True)
class HistoryQuery:
    """히스토리 목록 조건. 정렬은 일이 생긴 시각 최신순, 커서는 마지막 항목 id."""

    start: date | None = None
    end: date | None = None
    student_id: uuid.UUID | None = None
    types: tuple[HistoryType, ...] = ()
    check: CheckFilter | None = None  # 없으면 전체 (참고 히스토리 포함)
    before: uuid.UUID | None = None
    limit: int = 50


@dataclass(frozen=True, slots=True)
class HistoryRecord:
    """`attendance_histories` 한 행과 근거 구간."""

    id: uuid.UUID
    cohort_id: uuid.UUID
    student_id: uuid.UUID
    attend_date: date
    type: HistoryType
    occurred_at: datetime
    message: SlackRef | None = None
    interval: IntervalRow | None = None  # 근거 구간 (휴식 초과·재입실·조기 퇴실)
    needs_check: bool = False
    check_status: CheckStatus | None = None
    check_result: CheckResult | None = None
    checked_by: uuid.UUID | None = None
    checked_at: datetime | None = None
    memo: str | None = None
    correction_id: uuid.UUID | None = None  # 묶인 출결 정정 기록 (취소된 것 제외, AT-12b)


def check(
    record: HistoryRecord,
    *,
    memo: str,
    counted_as_break: bool | None,
    actor_id: uuid.UUID,
    now: datetime,
) -> tuple[HistoryRecord, bool | None]:
    """'정정 불필요'로 확인한다. 돌려주는 두 번째 값은 바뀔 휴식 처리 값(그대로면 None)."""
    if not record.needs_check:
        raise BusinessRuleViolation(
            "확인이 필요한 히스토리가 아닙니다.", code="attendance_history_not_checkable"
        )
    if record.check_result is CheckResult.CORRECTION_REQUESTED:
        raise ConflictError(
            "출결 정정 기록에 묶인 히스토리입니다. 정정 기록에서 바꾸세요.",
            code="attendance_history_in_correction",
        )
    memo = memo.strip()
    if not memo:
        raise BusinessRuleViolation("확인 사유를 적어 주세요.", code="attendance_memo_required")
    if len(memo) > MEMO_MAX_LENGTH:
        raise BusinessRuleViolation(
            f"메모는 {MEMO_MAX_LENGTH}자까지 쓸 수 있습니다.", code="attendance_memo_too_long"
        )
    changed: bool | None = None
    if counted_as_break is not None:
        interval = record.interval
        if (
            record.type is not HistoryType.REENTRY
            or interval is None
            or interval.kind is not BreakKind.ZEP_EXIT
        ):
            raise BusinessRuleViolation(
                "휴식 처리는 수업 중 퇴실 구간이 있었던 재입실에만 할 수 있습니다.",
                code="attendance_break_treatment_not_allowed",
            )
        if interval.counted_as_break != counted_as_break:
            changed = counted_as_break
    updated = dataclasses.replace(
        record,
        check_status=CheckStatus.DONE,
        check_result=CheckResult.NO_CORRECTION,
        checked_by=actor_id,
        checked_at=now,
        memo=memo,
    )
    if changed is not None and updated.interval is not None:
        updated = dataclasses.replace(
            updated, interval=dataclasses.replace(updated.interval, counted_as_break=changed)
        )
    return updated, changed


def daily_break_exceeded(
    intervals: Iterable[IntervalRow], ready_at: datetime | None, schedule: DaySchedule
) -> HistoryDraft | None:
    """닫힌 휴식(카메라 OFF + 휴식으로 본 ZEP 퇴실)이 하루 총량을 넘으면 '하루 휴식 초과'.

    누계는 1분 작업과 같이 구간마다 올림한 분의 합이다. 넘은 시각은 넘게 만든 구간 안에서
    총량에 닿은 시각(못 구하면 그 구간 끝)이다. 그날 준비되지 않았으면 보지 않는다.
    """
    if ready_at is None:
        return None
    limit = schedule.daily_break_allowance(ready_at)
    counted = sorted(
        (r for r in intervals if r.kind is BreakKind.CAMERA_OFF or r.counted_as_break),
        key=lambda r: r.started_at,
    )
    already = 0
    for row in counted:
        ended = row.ended_at
        if ended is None:
            continue  # 진행 중 구간은 1분 작업이 본다
        if timedelta(minutes=already + row.minutes) > limit:
            at = schedule.reach(row.started_at, timedelta(minutes=already), limit)
            at = at if at is not None and at <= ended else ended
            return HistoryDraft(HistoryType.DAILY_BREAK_EXCEEDED, at, True, break_id=row.id)
        already += row.minutes
    return None
