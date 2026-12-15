"""하루 마감 확인 항목과 최종 출결 (decisions T36·T40·T41·T51, 계획 §4.3).

- **하루 마감**(다음 날 00:10 마지막 HRD 조회 뒤, T51 ⑦): HRD 훈련생 ID가 있고
  그날 HRD 입실 QR이 있는 수강생만 본다. 퇴실 QR이 퇴실 마감 뒤면 '늦은 퇴실',
  없으면 '미퇴실', 종일 ZEP에 들어오지 않았거나 카메라를 한 번도 켜지 않았으면
  '종일 미참여'.
- **HRD 코드 99**(중도탈락미출석)인 날은 판별 대상이 아니다: 확인 항목을
  만들지 않고 최종 출결은 비운다.
- **최종 출결**(T41·T51 ⑥⑧): 처리하지 않은 확인 항목이 있으면 '확인 필요'.
  아니면 HRD 코드의 출결과 처리 결과(외출·지각·조퇴·결석)를 합친다 —
  결석이 있으면 결석 하나, 정상은 다른 값이 있으면 뺀다.
  그날 HRD 행이 없으면 처리 결과만, 그것도 없으면 '확인 필요'.
- **판별 사유**: 시스템이 본 근거(확인 항목 유형·QR 지각·HRD 연결 여부).
  처리 결과와 관계없이 남긴다.
"""

from collections.abc import Collection, Iterable
from dataclasses import dataclass
from enum import StrEnum

from app.contexts.attendance.domain.enums import (
    BreakKind,
    FinalAttendance,
    IssueResult,
    IssueStatus,
    IssueType,
)
from app.contexts.attendance.domain.hrd_sync import HrdDayValues
from app.contexts.attendance.domain.schedule import DaySchedule, at_minute

DROPPED_CODE = "99"  # 중도탈락미출석
VACATION_NAME = "휴가"  # 휴가는 코드 없이 이름만 온다

ATTENDANCE_BY_CODE: dict[str, FinalAttendance] = {
    "01": FinalAttendance.PRESENT,
    "02": FinalAttendance.ABSENT,
    "03": FinalAttendance.LATE,
    "04": FinalAttendance.OUTING,
    "05": FinalAttendance.EARLY_LEAVE,
}
ATTENDANCE_BY_RESULT: dict[IssueResult, FinalAttendance] = {
    IssueResult.OUTING: FinalAttendance.OUTING,
    IssueResult.LATE: FinalAttendance.LATE,
    IssueResult.EARLY_LEAVE: FinalAttendance.EARLY_LEAVE,
    IssueResult.ABSENT: FinalAttendance.ABSENT,
}
ORDER = list(FinalAttendance)


class FinalReason(StrEnum):
    """판별 사유 (T41). `attendance_days.reasons`에 저장한다."""

    HRD_FOLLOWED = "HRD_FOLLOWED"  # 특이사항 없음 (HRD 따름)
    HRD_UNLINKED = "HRD_UNLINKED"  # HRD 훈련생 ID 없음 (T51 ①)
    HRD_MISSING = "HRD_MISSING"  # 그날 HRD 기록 없음
    HRD_DROPPED = "HRD_DROPPED"  # HRD 중도탈락미출석 (판별 대상 아님)
    QR_LATE = "QR_LATE"  # 입실 QR이 늦음
    ZEP_LATE = "ZEP_LATE"  # ZEP 입실·카메라 ON이 늦음
    BREAK_OVER_LIMIT = "BREAK_OVER_LIMIT"  # 1회 휴식 초과
    DAILY_BREAK_EXCEEDED = "DAILY_BREAK_EXCEEDED"  # 하루 휴식 총량 초과
    ZEP_REENTRY = "ZEP_REENTRY"  # 수업 중 ZEP 퇴장 후 재입장
    EARLY_EXIT = "EARLY_EXIT"  # ZEP 조기 퇴실
    CAMERA_OFF_AT_END = "CAMERA_OFF_AT_END"  # 카메라 꺼진 채 종료
    LATE_CHECKOUT = "LATE_CHECKOUT"  # 늦은 퇴실 QR
    NO_CHECKOUT = "NO_CHECKOUT"  # 퇴실 QR 없음
    NO_ZEP = "NO_ZEP"  # 종일 ZEP 미접속
    NO_CAMERA = "NO_CAMERA"  # 종일 카메라 안 켬


REASON_BY_ISSUE: dict[IssueType, FinalReason] = {
    IssueType.ZEP_LATE_ENTRY: FinalReason.ZEP_LATE,
    IssueType.BREAK_WARNING: FinalReason.BREAK_OVER_LIMIT,
    IssueType.BREAK_OUTING_REQUIRED: FinalReason.BREAK_OVER_LIMIT,
    IssueType.DAILY_BREAK_EXCEEDED: FinalReason.DAILY_BREAK_EXCEEDED,
    IssueType.ZEP_REENTRY: FinalReason.ZEP_REENTRY,
    IssueType.LATE_CHECKOUT: FinalReason.LATE_CHECKOUT,
    IssueType.NO_CHECKOUT: FinalReason.NO_CHECKOUT,
}


@dataclass(frozen=True, slots=True)
class IssueFact:
    """최종 출결 계산에 쓰는 확인 항목."""

    type: IssueType
    status: IssueStatus
    result: IssueResult | None = None
    break_kind: BreakKind | None = None  # 근거 구간 종류 (조기 퇴실 사유를 가른다)


@dataclass(frozen=True, slots=True)
class DayFacts:
    """그날 수강생의 HRD·ZEP 근거."""

    linked: bool  # HRD 훈련생 ID가 있음
    hrd: HrdDayValues | None  # 그날 HRD 행 (없으면 None)
    zep_entered: bool  # 그날 ZEP에 들어옴
    camera_on: bool  # ZEP 입실 + 카메라 ON이 있었음


@dataclass(frozen=True, slots=True)
class FinalResult:
    statuses: tuple[FinalAttendance, ...]
    reasons: tuple[FinalReason, ...]


def is_dropped(hrd: HrdDayValues | None) -> bool:
    return hrd is not None and hrd.status_code == DROPPED_CODE


def closing_issues(
    facts: DayFacts, schedule: DaySchedule, existing: Collection[IssueType] = ()
) -> list[IssueType]:
    """하루 마감에 만들 확인 항목 (이미 있는 유형은 빼고)."""
    hrd = facts.hrd
    if not facts.linked or hrd is None or is_dropped(hrd) or hrd.entry_minute is None:
        return []
    found: list[IssueType] = []
    if hrd.exit_minute is None:
        found.append(IssueType.NO_CHECKOUT)
    elif at_minute(schedule.day, hrd.exit_minute) > schedule.checkout_deadline:
        found.append(IssueType.LATE_CHECKOUT)
    if not facts.zep_entered or not facts.camera_on:
        found.append(IssueType.NO_PARTICIPATION)
    return [t for t in found if t not in existing]


def final_attendance(
    facts: DayFacts, issues: Iterable[IssueFact], schedule: DaySchedule
) -> FinalResult:
    issues = list(issues)
    if is_dropped(facts.hrd):
        return FinalResult((), (FinalReason.HRD_DROPPED,))
    return FinalResult(_statuses(facts, issues), _reasons(facts, issues, schedule))


def _statuses(facts: DayFacts, issues: list[IssueFact]) -> tuple[FinalAttendance, ...]:
    if any(i.status is IssueStatus.OPEN for i in issues):
        return (FinalAttendance.CHECK_REQUIRED,)
    results = {ATTENDANCE_BY_RESULT[i.result] for i in issues if i.result in ATTENDANCE_BY_RESULT}
    hrd = facts.hrd
    if hrd is None:
        values = results or {FinalAttendance.CHECK_REQUIRED}
    else:
        values = {_from_hrd(hrd), *results}
    if FinalAttendance.ABSENT in values:
        return (FinalAttendance.ABSENT,)
    if len(values) > 1:
        values.discard(FinalAttendance.PRESENT)
    return tuple(sorted(values, key=ORDER.index))


def _from_hrd(hrd: HrdDayValues) -> FinalAttendance:
    if hrd.status_code is None and hrd.status_name == VACATION_NAME:
        return FinalAttendance.VACATION
    return ATTENDANCE_BY_CODE.get(hrd.status_code or "", FinalAttendance.CHECK_REQUIRED)


def _reasons(
    facts: DayFacts, issues: list[IssueFact], schedule: DaySchedule
) -> tuple[FinalReason, ...]:
    found: list[FinalReason] = []
    hrd = facts.hrd
    if not facts.linked:
        found.append(FinalReason.HRD_UNLINKED)
    elif hrd is None:
        found.append(FinalReason.HRD_MISSING)
    entry = hrd.entry_minute if hrd is not None else None
    if entry is not None and schedule.is_late_entry(at_minute(schedule.day, entry)):
        found.append(FinalReason.QR_LATE)
    for issue in issues:
        found.append(_reason_of(issue, facts))
    unique = list(dict.fromkeys(found))
    return tuple(unique) or (FinalReason.HRD_FOLLOWED,)


def _reason_of(issue: IssueFact, facts: DayFacts) -> FinalReason:
    if issue.type is IssueType.EARLY_EXIT:
        if issue.break_kind is BreakKind.CAMERA_OFF:
            return FinalReason.CAMERA_OFF_AT_END
        return FinalReason.EARLY_EXIT
    if issue.type is IssueType.NO_PARTICIPATION:
        return FinalReason.NO_ZEP if not facts.zep_entered else FinalReason.NO_CAMERA
    return REASON_BY_ISSUE[issue.type]
