"""하루 마감 히스토리 (decisions T36·T40·T51 ⑦·T53·T54, 계획 §4.3).

출결 값은 HRD를 따르고(T53) 최종 출결 계산은 없다. 하루 마감(그날의 마지막 HRD 조회 뒤,
06:00 재조회 뒤, 지난 날 [다시 동기화] 뒤, AT-11·T55)에는 HRD 값과 그날 ZEP 기록을 함께 보고
확인 필요 히스토리를 만든다.

- HRD 훈련생 ID가 있고 그날 HRD 입실 QR이 있는 수강생만 본다(T51 ①).
- 퇴실 QR이 퇴실 마감 뒤면 '늦은 퇴실', 없으면 '미퇴실'.
- 종일 ZEP에 들어오지 않았거나 카메라를 한 번도 켜지 않았으면 '종일 미참여'.
- HRD 코드 99(중도탈락미출석)인 날은 보지 않는다.
"""

from collections.abc import Collection
from dataclasses import dataclass

from app.contexts.attendance.domain.enums import HistoryType
from app.contexts.attendance.domain.hrd_sync import HrdDayValues
from app.contexts.attendance.domain.schedule import DaySchedule, at_minute
from app.contexts.attendance.domain.state import HistoryDraft

DROPPED_CODE = "99"  # 중도탈락미출석


@dataclass(frozen=True, slots=True)
class DayFacts:
    """그날 수강생의 HRD·ZEP 근거."""

    linked: bool  # HRD 훈련생 ID가 있음
    hrd: HrdDayValues | None  # 그날 HRD 행 (없으면 None)
    zep_entered: bool  # 그날 ZEP에 들어옴 ('최초 입실' 히스토리)
    ready: bool  # 그날 ZEP 입실 + 카메라 ON이 있었음 ('수강 준비 완료' 히스토리, T55)


def is_dropped(hrd: HrdDayValues | None) -> bool:
    return hrd is not None and hrd.status_code == DROPPED_CODE


def closing_histories(
    facts: DayFacts, schedule: DaySchedule, recorded: Collection[HistoryType] = ()
) -> list[HistoryDraft]:
    """하루 마감에 만들 히스토리 (이미 있는 유형은 빼고). 모두 확인 필요."""
    hrd = facts.hrd
    if not facts.linked or hrd is None or is_dropped(hrd) or hrd.entry_minute is None:
        return []
    found: list[HistoryDraft] = []
    if hrd.exit_minute is None:
        found.append(HistoryDraft(HistoryType.NO_CHECKOUT, schedule.checkout_deadline, True))
    else:
        exit_at = at_minute(schedule.day, hrd.exit_minute)
        if exit_at > schedule.checkout_deadline:
            found.append(HistoryDraft(HistoryType.LATE_CHECKOUT, exit_at, True))
    if not facts.zep_entered or not facts.ready:
        found.append(HistoryDraft(HistoryType.NO_PARTICIPATION, schedule.end, True))
    return [h for h in found if h.type not in recorded]
