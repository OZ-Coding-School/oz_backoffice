"""실시간 현황: 지금 구간과 수강생 현재 상태 (decisions T69, 계획 AT-14c).

화면이 판정하지 않도록 서버가 '지금 시각이 오늘 일정의 어느 구간인지'와 수강생마다
구간에 맞는 현재 상태를 계산한다. 저장된 값(현재 상태·그날 히스토리·HRD 값)만 읽는다.

- 구간 다섯 (T90 ⑦): 감시일이 아니면 NO_CLASS. 0시 ~ 시작 BEFORE_CLASS,
  시작 ~ 종료(점심 제외) CLASS, 점심 LUNCH, 종료 뒤 AFTER.
- 입실 완료: 그날 '수강 준비 완료'(READY) 히스토리가 있으면.
- 수업 전: 지금 ZEP 접속 + 카메라 ON이면 READY, 아니면 BEFORE_ENTRY.
- 수업 중: 입실 완료 전이면 ZEP 입실 점검 시각(`zep_check_at`)부터 ABSENT, 그 전엔 BEFORE_ENTRY.
  입실 완료 뒤에는 미접속이면 ZEP_AWAY, 접속했지만 카메라 OFF면 ON_BREAK(휴식은 하나, T84 ①),
  아니면 ATTENDING. 점심에는 입실 완료면 LUNCH.
  단 HRD 값을 아는 수강생(HRD 연결 + 오늘 HRD를 받음)이 입실 완료했는데 HRD 입실이 없으면
  ZEP 상태보다 HRD_NOT_ENTERED (T72).
- HRD 퇴실이 있으면 수업 중(조퇴)이어도 CHECKED_OUT.
- 종료 뒤: HRD 값을 아는 수강생에게 HRD 입실이 없으면 ZEP 기록과 상관없이 HRD_ABSENT(결석, T72).
  그 밖에 입실 완료·HRD 입실이 모두 없으면 미입실 ABSENT(T90 ⑦), 아니면 NOT_CHECKED_OUT.
- 일시 감시 제외면 구간과 무관하게 PAUSED.
- 오늘 휴식: 휴식 행 분의 합. 진행 중 휴식은 지금까지 계산 구간 안 분(올림, 아직 행이 없으면
  `open_since`부터). 1일 제한은 HRD 입실 QR 시각 기준(T80 ⑤).
- 오늘 불참: 1일 제한을 넘은 휴식 분(T84 ⑤). 저장된 행의 불참 분과, 진행 중 휴식까지 센
  '휴식 − 제한' 중 큰 값.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum

from app.contexts.attendance.domain.enums import WarningDecision
from app.contexts.attendance.domain.hrd_sync import HrdDayValues
from app.contexts.attendance.domain.schedule import DaySchedule, at_minute
from app.contexts.attendance.domain.state import IntervalRow, Presence, minutes


class LivePhase(StrEnum):
    NO_CLASS = "NO_CLASS"  # 감시일이 아님
    BEFORE_CLASS = "BEFORE_CLASS"  # 0시 ~ 일정 시작
    CLASS = "CLASS"  # 수업 (점심 제외)
    LUNCH = "LUNCH"
    AFTER = "AFTER"  # 종료 뒤


class LiveStatus(StrEnum):
    NO_CLASS = "NO_CLASS"
    PAUSED = "PAUSED"  # 일시 감시 제외
    BEFORE_ENTRY = "BEFORE_ENTRY"  # 입실 전
    READY = "READY"  # 수강 준비 완료 (수업 전)
    ATTENDING = "ATTENDING"  # 수강 중
    ON_BREAK = "ON_BREAK"  # 휴식 중 (카메라 OFF)
    ZEP_AWAY = "ZEP_AWAY"  # ZEP 중도 퇴실
    ABSENT = "ABSENT"  # 미입실 (ZEP 점검 시각 지남, 종료 뒤엔 ZEP·HRD 입실 모두 없음)
    HRD_NOT_ENTERED = "HRD_NOT_ENTERED"  # ZEP 입실 완료, HRD-Net 입실 없음 (수업 중, T72)
    HRD_ABSENT = "HRD_ABSENT"  # 결석: 종료까지 HRD-Net 입실 없음 (T72)
    LUNCH = "LUNCH"
    CHECKED_OUT = "CHECKED_OUT"  # HRD-Net 퇴실
    NOT_CHECKED_OUT = "NOT_CHECKED_OUT"  # HRD-Net 퇴실 전


def live_phase(schedule: DaySchedule, now: datetime, *, monitoring_day: bool) -> LivePhase:
    if not monitoring_day:
        return LivePhase.NO_CLASS
    if now < schedule.start:
        return LivePhase.BEFORE_CLASS
    if now < schedule.end:
        if schedule.lunch_start <= now < schedule.lunch_end:
            return LivePhase.LUNCH
        return LivePhase.CLASS
    return LivePhase.AFTER


@dataclass(frozen=True, slots=True)
class LiveDayData:
    """저장된 오늘 값 (수강생 id별)."""

    presences: dict[uuid.UUID, Presence] = field(default_factory=dict)
    first_entry_at: dict[uuid.UUID, datetime] = field(default_factory=dict)
    ready_at: dict[uuid.UUID, datetime] = field(default_factory=dict)
    breaks: dict[uuid.UUID, list[IntervalRow]] = field(default_factory=dict)
    month_warning_breaks: dict[uuid.UUID, list[IntervalRow]] = field(default_factory=dict)
    pending_today: dict[uuid.UUID, int] = field(default_factory=dict)
    pending_past: dict[uuid.UUID, int] = field(default_factory=dict)
    hrd: dict[uuid.UUID, HrdDayValues] = field(default_factory=dict)
    hrd_fetched_at: datetime | None = None
    last_zep_event_at: datetime | None = None
    # 정정 필요 히스토리 (T90 ⑧): 오늘 외출·결석 처리 대상, 직전 감시일 미퇴실
    outing_target: frozenset[uuid.UUID] = frozenset()
    absence_target: frozenset[uuid.UUID] = frozenset()
    no_checkout: frozenset[uuid.UUID] = frozenset()


@dataclass(frozen=True, slots=True)
class StudentDay:
    """수강생 한 명의 오늘 값."""

    presence: Presence | None
    ready_at: datetime | None  # 오늘 '수강 준비 완료' 히스토리 시각
    hrd_entry_minute: int | None
    hrd_exit_minute: int | None
    # HRD 값을 아는지: HRD 훈련생 ID가 있고 오늘 HRD를 받았음.
    # 모르면 HRD 입실이 없어도 결석으로 보지 않는다
    hrd_known: bool = False


def student_status(
    phase: LivePhase,
    schedule: DaySchedule,
    now: datetime,
    day: StudentDay,
    *,
    paused: bool,
) -> tuple[LiveStatus, datetime | None]:
    """현재 상태와 그 상태가 시작된 시각 (모르면 None)."""
    if phase is LivePhase.NO_CLASS:
        return LiveStatus.NO_CLASS, None
    if paused:
        return LiveStatus.PAUSED, None
    p = day.presence
    if phase is LivePhase.BEFORE_CLASS:
        if p is not None and p.online and p.camera_on:
            return LiveStatus.READY, day.ready_at or p.camera_at
        return LiveStatus.BEFORE_ENTRY, None
    if day.hrd_exit_minute is not None:
        return LiveStatus.CHECKED_OUT, at_minute(schedule.day, day.hrd_exit_minute)
    if phase in (LivePhase.CLASS, LivePhase.LUNCH):
        if day.ready_at is None:
            if now >= schedule.zep_check_at:
                return LiveStatus.ABSENT, schedule.zep_check_at
            return LiveStatus.BEFORE_ENTRY, None
        if day.hrd_known and day.hrd_entry_minute is None:
            return LiveStatus.HRD_NOT_ENTERED, None
        if phase is LivePhase.LUNCH:
            return LiveStatus.LUNCH, schedule.lunch_start
        if p is None or not p.online:
            return LiveStatus.ZEP_AWAY, (p.away_since or p.online_at) if p else None
        if not p.camera_on:
            return LiveStatus.ON_BREAK, p.away_since or p.camera_at
        return LiveStatus.ATTENDING, p.camera_at
    if day.hrd_known and day.hrd_entry_minute is None:
        return LiveStatus.HRD_ABSENT, schedule.end
    if day.ready_at is None and day.hrd_entry_minute is None:
        return LiveStatus.ABSENT, schedule.end
    return LiveStatus.NOT_CHECKED_OUT, None


def break_minutes(
    schedule: DaySchedule,
    rows: Sequence[IntervalRow],
    now: datetime,
    open_since: datetime | None = None,
) -> int:
    """오늘 휴식 분 (휴식 행의 합).

    `open_since`는 지금 휴식 중이면 그 시작. 1분 작업이 아직 행을 만들지 않았으면 지금까지
    계산 구간 안 분(올림)을 더한다.
    """
    total = 0
    has_open = False
    for row in rows:
        if row.ended_at is None:
            has_open = True
            total += max(row.minutes, minutes(schedule.counted(row.started_at, now)))
        else:
            total += row.minutes
    if open_since is not None and not has_open:
        total += minutes(schedule.counted(open_since, now))
    return total


def non_participation_minutes(
    rows: Sequence[IntervalRow], break_total: int, break_limit: int
) -> int:
    """오늘 불참 분: 저장된 불참 분과 '휴식 − 1일 제한'(진행 중 휴식 포함) 중 큰 값."""
    stored = sum(r.overflow_minutes for r in rows)
    return max(stored, break_total - break_limit, 0)


def ongoing_break_since(
    rows: Sequence[IntervalRow], open_since: datetime | None = None
) -> datetime | None:
    """진행 중 휴식의 시작 (없으면 None)."""
    open_rows = [r for r in rows if r.ended_at is None]
    return min((r.started_at for r in open_rows), default=open_since)


def daily_break_limit(schedule: DaySchedule, qr_entry: datetime | None) -> int:
    return int(schedule.daily_break_allowance(qr_entry) // timedelta(minutes=1))


def month_warning_count(rows: Sequence[IntervalRow]) -> int:
    """이번 달 휴식 경고 수 (경고 처리한 1회 초과)."""
    return sum(r.warning_decision is WarningDecision.WARNED for r in rows)
