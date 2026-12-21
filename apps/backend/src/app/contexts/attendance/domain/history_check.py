"""히스토리 처리 규칙 (decisions T53·T54 ④·T56·T70, 계획 AT-12a·AT-14d).

- 처리할 수 있는 것은 확인 필요 히스토리만이다. 고르는 처리는 조치 없음 · 휴식으로 처리 ·
  경고 취소이고(T70 ②) '출결 정정 완료'는 출결 정정 기록의 근거가 될 때만 생긴다(AT-12b).
  정정 기록에 묶인 히스토리는 다시 처리하지 않는다.
- 사유(메모)가 꼭 있어야 한다(T58 ⑤). 처리한 뒤에도 메모·처리를 다시 고를 수 있다. 처리한
  사람·시각은 마지막 것이다. 조기 퇴실로 이어진 건은 고를 수 없다.
- ZEP 퇴실 구간이 있는 ZEP 퇴실 제한 초과·재입실(돌아온 뒤): 조치 없음 = 휴식에 넣지 않음,
  휴식으로 처리 = 휴식에 넣음(+ 경고 1회를 고르면 경고, T60 ⑦). 아직 돌아오지 않았으면 조치
  없음만. 휴식에 넣으면 하루 총량을 다시 본다. 넘으면 '하루 휴식 초과'를 새로 만든다(이미 있으면
  그대로, 빼도 지우지 않음). 경고를 붙이면 그달 경고 순번과 '1회 휴식 초과'를 더한다(T61 ④).
- 1회 휴식 초과: 조치 없음 = 경고 유지(취소했던 것은 되살림) · 경고 취소(T60 ⑧·T61 ①·T70 ②).
  바뀌면 그달 순번을 다시 매긴다. 휴식에 넣지 않은 ZEP 퇴실 구간에는 경고를 둘 수 없다
  (조치 없음이면 경고 없는 채로 둔다).
- 그 밖의 확인 필요 유형은 조치 없음만.
"""

import dataclasses
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Literal

from app.contexts.attendance.domain.enums import (
    BreakKind,
    BreakTreatment,
    CheckAction,
    CheckResult,
    CheckStatus,
    HistoryType,
    WarningDecision,
)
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


@dataclass(frozen=True, slots=True)
class CheckPlan:
    """확인 결과와 함께 바꿀 것."""

    record: HistoryRecord  # 확인 칸을 바꾼 히스토리
    counted_as_break: bool | None = None  # 바뀔 휴식 처리 값 (그대로면 None)
    warn: bool | None = None  # 근거 구간에 경고를 매길지(True)·취소할지(False), 그대로면 None


EXIT_TYPES = frozenset({HistoryType.EXIT_OVER_LIMIT, HistoryType.REENTRY})


def _exit_interval(record: HistoryRecord) -> IntervalRow | None:
    interval = record.interval
    if record.type in EXIT_TYPES and interval is not None and interval.kind is BreakKind.ZEP_EXIT:
        return interval
    return None


def warned(interval: IntervalRow) -> bool:
    return interval.over_limit_seq is not None


def can_warn(interval: IntervalRow) -> bool:
    """경고 순번을 둘 수 있는 구간: 카메라 OFF 또는 휴식으로 본 ZEP 퇴실."""
    return interval.kind is BreakKind.CAMERA_OFF or interval.counted_as_break


def _invalid(message: str, code: str) -> BusinessRuleViolation:
    return BusinessRuleViolation(message, code=code)


def resolve(
    record: HistoryRecord, action: CheckAction, warning: bool
) -> tuple[BreakTreatment | None, WarningDecision | None, CheckResult]:
    """고른 처리 → ZEP 퇴실 구간 처리·경고 결정·확인 결과 (T70 ②)."""
    exit_interval = _exit_interval(record)
    if warning and action is not CheckAction.BREAK:
        raise _invalid(
            "경고 1회는 휴식으로 처리할 때만 붙일 수 있습니다.",
            "attendance_warning_not_allowed",
        )
    if exit_interval is not None:
        if action is CheckAction.CANCEL_WARNING:
            raise _invalid(
                "경고 취소는 1회 휴식 초과에만 고를 수 있습니다.",
                "attendance_check_action_not_allowed",
            )
        if exit_interval.ended_at is None:
            if action is CheckAction.BREAK:
                raise _invalid(
                    "ZEP에 다시 들어와 카메라를 켠 뒤 휴식으로 처리할 수 있습니다.",
                    "attendance_break_treatment_open",
                )
            return None, None, CheckResult.NO_CORRECTION
        if action is CheckAction.BREAK:
            treatment = BreakTreatment.BREAK_WITH_WARNING if warning else BreakTreatment.BREAK
            return treatment, None, CheckResult.BREAK_TREATED
        return BreakTreatment.NOT_BREAK, None, CheckResult.NO_CORRECTION
    if action is CheckAction.BREAK:
        raise _invalid(
            "휴식으로 처리는 수업 중 ZEP 퇴실 구간이 있었던 히스토리에만 고를 수 있습니다.",
            "attendance_break_treatment_not_allowed",
        )
    interval = record.interval
    if record.type is HistoryType.BREAK_OVER_LIMIT and interval is not None:
        if action is CheckAction.CANCEL_WARNING:
            return None, WarningDecision.CANCEL, CheckResult.WARNING_CANCELED
        keep = WarningDecision.KEEP if can_warn(interval) else None
        return None, keep, CheckResult.NO_CORRECTION
    if action is CheckAction.CANCEL_WARNING:
        raise _invalid(
            "경고 취소는 1회 휴식 초과에만 고를 수 있습니다.",
            "attendance_check_action_not_allowed",
        )
    return None, None, CheckResult.NO_CORRECTION


def check(
    record: HistoryRecord,
    *,
    memo: str,
    action: CheckAction,
    warning: bool = False,
    actor_id: uuid.UUID,
    now: datetime,
) -> CheckPlan:
    """조치 없음 · 휴식으로 처리 · 경고 취소로 처리한다 (T56·T60 ⑦⑧·T61 ①④·T70)."""
    if not record.needs_check:
        raise BusinessRuleViolation(
            "확인이 필요한 히스토리가 아닙니다.", code="attendance_history_not_checkable"
        )
    if record.check_result is CheckResult.CORRECTION_REQUESTED:
        raise ConflictError(
            "출결 정정 기록에 묶인 히스토리입니다. 정정 기록에서 바꾸세요.",
            code="attendance_history_in_correction",
        )
    if record.check_result is CheckResult.EARLY_EXIT_FOLLOWED:
        raise ConflictError(
            "조기 퇴실로 이어진 히스토리입니다. 조기 퇴실에서 확인하세요.",
            code="attendance_history_followed",
        )
    memo = memo.strip()
    if not memo:
        raise BusinessRuleViolation("확인 사유를 적어 주세요.", code="attendance_memo_required")
    if len(memo) > MEMO_MAX_LENGTH:
        raise BusinessRuleViolation(
            f"메모는 {MEMO_MAX_LENGTH}자까지 쓸 수 있습니다.", code="attendance_memo_too_long"
        )
    treatment, decision, result = resolve(record, action, warning)
    counted: bool | None = None
    warn: bool | None = None
    interval = record.interval
    exit_interval = _exit_interval(record)
    if treatment is not None and exit_interval is not None:
        want_break = treatment is not BreakTreatment.NOT_BREAK
        want_warn = treatment is BreakTreatment.BREAK_WITH_WARNING
        if exit_interval.counted_as_break != want_break:
            counted = want_break
        if warned(exit_interval) != want_warn:
            warn = want_warn
    if decision is not None and interval is not None:
        want_warn = decision is WarningDecision.KEEP
        if warned(interval) != want_warn:
            warn = want_warn
    updated = dataclasses.replace(
        record,
        check_status=CheckStatus.DONE,
        check_result=result,
        checked_by=actor_id,
        checked_at=now,
        memo=memo,
    )
    if updated.interval is not None and (counted is not None or warn is not None):
        changed = updated.interval
        if counted is not None:
            changed = dataclasses.replace(changed, counted_as_break=counted)
        if warn is not None:
            # 순번은 저장할 때 그달 구간을 모아 다시 매긴다(`renumber`)
            changed = dataclasses.replace(
                changed,
                warning_canceled=not warn,
                over_limit_seq=changed.over_limit_seq if warn else None,
            )
        updated = dataclasses.replace(updated, interval=changed)
    return CheckPlan(record=updated, counted_as_break=counted, warn=warn)


def renumber(rows: Iterable[IntervalRow]) -> dict[uuid.UUID, int]:
    """그달 경고가 남은 구간에 시작 시각 순으로 1부터 순번을 다시 매긴다 (T61 ⑤)."""
    ordered = sorted(rows, key=lambda r: (r.started_at, r.id))
    return {r.id: i for i, r in enumerate(ordered, start=1)}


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
