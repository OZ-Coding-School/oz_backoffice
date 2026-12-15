"""ZEP 이벤트 수신의 상태 시작 규칙 (decisions T17·T52·T53, 계획 AT-10).

Redis에 그날 수강생 상태가 없으면 기록(일자·휴식·확인 항목 행)에서 상태를 다시 만든다.
감시 대상은 이벤트를 받을 때 정하므로(T53) 그날 ZEP 값이 없으면 0시부터 지켜본 것으로 본다
(현재 상태를 DB에 두는 AT-10c에서 이 규칙을 바꾼다).

- 그날 일자 행에 ZEP 값이 없으면 **처음부터 지켜본 상태**.
- ZEP 값이 있는데 Redis 상태가 없으면(Redis를 잃음) **상태를 모름**. 준비 시각·
  휴식 누계·휴식 처리 분·그달 초과 횟수·하루 총량 초과는 기록에서 읽은 값을 넘긴다. 진행 중으로
  남은 구간 행은 그 전에 마지막으로 알던 때에 닫는다(저장소가 한다).
"""

from dataclasses import dataclass
from datetime import date, datetime, timedelta

from app.contexts.attendance.domain.state import StudentDayState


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


def initial_state(day: date, snapshot: ZepDaySnapshot) -> StudentDayState:
    if not snapshot.has_zep:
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
