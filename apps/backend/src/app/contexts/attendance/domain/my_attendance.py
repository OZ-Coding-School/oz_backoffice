"""수강생 내 출결현황의 단위기간 출결 요약 (decisions V23, 화면 FV-1b).

- 단위기간(V5)마다 HRD 출결을 센다. 오늘은 빼고 어제까지의 HRD 값만 센다(당일 코드는 확정 전).
- 출석으로 인정된 날 = HRD 출석(01)·지각(03)·외출(04)·조퇴(05)·휴가(코드 없이 이름 '휴가').
- 누적 결석 = 단위기간마다 (지각 + 조퇴 + 외출) ÷ 3의 몫. 결석 = HRD 결석(02) + 누적 결석.
- 출석률 = (인정일 − 누적 결석) ÷ 기간 전체 훈련일. 1000분율 정수로 내림(75.0% → 750).
- 전체 = 단위기간 값의 합, 훈련일은 과정 전체 훈련일.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date

from app.contexts.attendance.domain.hrd_sync import HrdDayValues
from app.contexts.attendance.domain.vacation import UnitPeriod

HRD_PRESENT = "01"
HRD_ABSENT = "02"
HRD_LATE = "03"
HRD_OUTING = "04"
HRD_EARLY_LEAVE = "05"
HRD_VACATION_NAME = "휴가"
RECOGNIZED_CODES = frozenset({HRD_PRESENT, HRD_LATE, HRD_OUTING, HRD_EARLY_LEAVE})
LATE_PER_ABSENCE = 3  # 지각·조퇴·외출 3회 = 결석 1회


def is_recognized(values: HrdDayValues) -> bool:
    """HRD 출석으로 인정된 날 (출석·지각·외출·조퇴·휴가)."""
    if values.status_code is None:
        return values.status_name == HRD_VACATION_NAME
    return values.status_code in RECOGNIZED_CODES


@dataclass(frozen=True, slots=True)
class AttendanceStats:
    training_days: int  # 기간 전체 훈련일
    recognized_days: int  # 출석으로 인정된 날 (오늘 전)
    late: int
    early_leave: int
    outing: int
    hrd_absent: int  # HRD 결석(02)
    accumulated_absent: int  # 지각·조퇴·외출 누적 결석

    @property
    def absent(self) -> int:
        return self.hrd_absent + self.accumulated_absent

    @property
    def rate_permille(self) -> int | None:
        """출석률 1000분율 (내림). 훈련일이 없으면 None."""
        if self.training_days <= 0:
            return None
        attended = max(0, self.recognized_days - self.accumulated_absent)
        return attended * 1000 // self.training_days


def period_stats(
    period: UnitPeriod,
    hrd: Mapping[date, HrdDayValues],
    *,
    today: date,
    training_days: int,
) -> AttendanceStats:
    """한 단위기간의 출결 요약. HRD 값은 기간 안의 오늘 전 날만 센다."""
    recognized = late = early = outing = absent = 0
    for day, values in hrd.items():
        if not (period.start <= day <= period.end) or day >= today:
            continue
        if is_recognized(values):
            recognized += 1
        code = values.status_code
        if code == HRD_LATE:
            late += 1
        elif code == HRD_EARLY_LEAVE:
            early += 1
        elif code == HRD_OUTING:
            outing += 1
        elif code == HRD_ABSENT:
            absent += 1
    return AttendanceStats(
        training_days=training_days,
        recognized_days=recognized,
        late=late,
        early_leave=early,
        outing=outing,
        hrd_absent=absent,
        accumulated_absent=(late + early + outing) // LATE_PER_ABSENCE,
    )


def total_stats(periods: Iterable[AttendanceStats], *, training_days: int) -> AttendanceStats:
    """단위기간 요약의 합. 누적 결석은 단위기간마다 센 값의 합이다."""
    items = list(periods)
    return AttendanceStats(
        training_days=training_days,
        recognized_days=sum(s.recognized_days for s in items),
        late=sum(s.late for s in items),
        early_leave=sum(s.early_leave for s in items),
        outing=sum(s.outing for s in items),
        hrd_absent=sum(s.hrd_absent for s in items),
        accumulated_absent=sum(s.accumulated_absent for s in items),
    )


def current_period(periods: list[UnitPeriod], today: date) -> UnitPeriod | None:
    """오늘이 든 단위기간. 개강 전이면 첫 기간, 종료 뒤면 마지막 기간."""
    if not periods:
        return None
    for p in periods:
        if p.start <= today <= p.end:
            return p
    return periods[0] if today < periods[0].start else periods[-1]
