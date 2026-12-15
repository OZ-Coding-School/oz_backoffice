"""ZEP 이벤트 수신의 상태 시작 규칙 (decisions T17·T52, 계획 AT-10).

Redis에 그날 수강생 상태가 없거나 감시를 다시 켰으면 기록(일자·휴식·확인 항목 행)에서
상태를 다시 만든다.

- 감시 시작 시각이 그날 0시 이전이고 그날 일자 행에 ZEP 값이 없으면 **처음부터 지켜본 상태**.
- 그 밖(오늘 감시를 켬·다시 켬, ZEP 값이 있는데 Redis 상태가 없음)은 **상태를 모름**. 준비 시각·
  휴식 누계·휴식 처리 분·그달 초과 횟수·하루 총량 초과는 기록에서 읽은 값을 넘긴다. 진행 중으로
  남은 구간 행은 그 전에 마지막으로 알던 때에 닫는다(저장소가 한다).
"""

from dataclasses import dataclass
from datetime import date, datetime, timedelta

from app.contexts.attendance.domain.schedule import at_minute
from app.contexts.attendance.domain.state import StudentDayState


@dataclass(frozen=True, slots=True)
class StoredState:
    """Redis에 두는 상태와, 그 상태를 만들 때의 기수 감시 시작 시각 (다르면 다시 만든다)."""

    state: StudentDayState
    activated_at: datetime | None


@dataclass(frozen=True, slots=True)
class ZepDaySnapshot:
    """기록에서 읽은 그날 수강생의 ZEP 값."""

    zep_entered_at: datetime | None = None
    ready_at: datetime | None = None
    break_total: timedelta = timedelta()  # 닫힌 카메라 OFF 휴식 분 합
    handled_break: timedelta = timedelta()  # 확인 항목에서 '휴식 처리'한 분 합
    month_over_count: int = 0  # 그달 1회 제한 초과 휴식 수 (그날 포함)
    daily_exceeded: bool = False

    @property
    def has_zep(self) -> bool:
        return self.zep_entered_at is not None or self.ready_at is not None


def starts_fresh(activated_at: datetime | None, day: date, snapshot: ZepDaySnapshot) -> bool:
    return activated_at is not None and activated_at < at_minute(day, 0) and not snapshot.has_zep


def initial_state(
    day: date, activated_at: datetime | None, snapshot: ZepDaySnapshot
) -> StudentDayState:
    if starts_fresh(activated_at, day, snapshot):
        return StudentDayState.fresh(day, month_over_count=snapshot.month_over_count)
    return StudentDayState.unknown(
        day,
        zep_entered_at=snapshot.zep_entered_at,
        ready_at=snapshot.ready_at,
        break_total=snapshot.break_total,
        handled_break=snapshot.handled_break,
        month_over_count=snapshot.month_over_count,
        daily_exceeded=snapshot.daily_exceeded,
    )
