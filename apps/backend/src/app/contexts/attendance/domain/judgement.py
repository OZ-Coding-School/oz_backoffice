"""하루 마감 히스토리 (decisions T53·T80 ②, 재설계 계획 §4).

출결 값은 HRD를 따르고(T80 ①) 최종 출결 계산은 없다. 하루 마감(그날의 마지막 HRD 조회 뒤,
06:00 재조회 뒤, 지난 날 [다시 동기화] 뒤)에는 HRD 값으로 '미퇴실'만 만든다.

- HRD 훈련생 ID가 있고 그날 HRD 입실 QR이 있는 수강생만 본다.
- 그날 24:00까지 퇴실 QR이 없으면 '미퇴실'(T80 ②). 종일 미참여는 휴식·불참 계산으로
  대신한다(결석 처리 대상).
- HRD 코드 99(중도탈락미출석)인 날은 보지 않는다.
"""

from collections.abc import Collection
from dataclasses import dataclass

from app.contexts.attendance.domain.enums import HistoryType
from app.contexts.attendance.domain.hrd_sync import HrdDayValues
from app.contexts.attendance.domain.schedule import DaySchedule
from app.contexts.attendance.domain.state import HistoryDraft

DROPPED_CODE = "99"  # 중도탈락미출석


@dataclass(frozen=True, slots=True)
class DayFacts:
    """그날 수강생의 HRD 근거."""

    linked: bool  # HRD 훈련생 ID가 있음
    hrd: HrdDayValues | None  # 그날 HRD 행 (없으면 None)


def is_dropped(hrd: HrdDayValues | None) -> bool:
    return hrd is not None and hrd.status_code == DROPPED_CODE


def closing_histories(
    facts: DayFacts, schedule: DaySchedule, recorded: Collection[HistoryType] = ()
) -> list[HistoryDraft]:
    """하루 마감에 만들 히스토리 (이미 있는 유형은 빼고)."""
    hrd = facts.hrd
    if not facts.linked or hrd is None or is_dropped(hrd) or hrd.entry_minute is None:
        return []
    if hrd.exit_minute is not None or HistoryType.NO_CHECKOUT in recorded:
        return []
    return [HistoryDraft(HistoryType.NO_CHECKOUT, schedule.day_end)]
