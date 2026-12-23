"""실시간 현황: 지금 구간과 수강생 현재 상태 (decisions T69·T92, 계획 AT-14c·R-5d).

화면이 판정하지 않도록 서버가 '지금 시각이 오늘 일정의 어느 구간인지'와 수강생마다
HRD-Net 출결 상태·ZEP 수강 상태를 계산한다. 저장된 값(현재 상태·그날 히스토리·HRD 값)만 읽는다.
화면에 보이는 상태만이고 휴식·불참 계산과 알림 판정은 바꾸지 않는다(T92).

- 구간 다섯 (T90 ⑦): 감시일이 아니면 NO_CLASS. 0시 ~ 시작 BEFORE_CLASS,
  시작 ~ 종료(점심 제외) CLASS, 점심 LUNCH, 종료 뒤 AFTER.
- 두 상태 모두 감시일이 아니면 NO_CLASS, 일시 감시 제외면 PAUSED.
- HRD-Net 출결 상태 (HRD 훈련생 ID가 있고 오늘 HRD를 받은 수강생만, 아니면 UNKNOWN):
  휴가(출결 코드 없이 이름만, T87) · 외출(이름이 외출)이 먼저.
  입실이 없으면 정상 퇴실 시작 전 NOT_ENTERED · 그 뒤 ABSENT.
  지각 처리 마감 이후 입실은 ABSENT. 퇴실이 정상 퇴실 시작 전이면 EARLY_LEAVE.
  퇴실이 없고 정상 퇴실 시작이 지났으면 NOT_CHECKED_OUT. 지각 입실이면 LATE(정상 퇴실이어도).
  정상 입실이고 퇴실 전이면 ENTERED, 정상 퇴실까지 하면 ATTENDED.
- ZEP 수강 상태:
  감시 시작(시작 1시간 전) 전 NOT_ENTERED(그 전 기록은 무시).
  감시 시작 ~ 정상 입실 마감: 접속 + 카메라 ON이면 READY, 접속만이면 ENTERED, 아니면 NOT_ENTERED.
  '오늘 들어옴' = 감시 시작 뒤에 접속한 적이 있음. 조퇴(정상 퇴실 시작 전 HRD 퇴실)한 수강생은
  정상 입실 마감 뒤 언제나, HRD 미입실 수강생은 점심에, 들어온 적이 없으면 NOT_ENTERED,
  있으면 접속 여부로 ONLINE/LEFT.
  정상 입실 마감 ~ 종료(점심 제외): 들어온 적이 없으면 NOT_ENTERED, 접속 + 카메라 ON이면 ATTENDING,
  아니면(카메라 OFF·ZEP 퇴장) ON_BREAK. 점심에는 LUNCH.
  종료 뒤: 들어온 적이 없으면 NOT_ENTERED, 아니면 ONLINE/LEFT.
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


class HrdStatus(StrEnum):
    NO_CLASS = "NO_CLASS"
    PAUSED = "PAUSED"  # 일시 감시 제외
    UNKNOWN = "UNKNOWN"  # HRD 값을 모름 (미연결이거나 오늘 아직 받지 못함)
    VACATION = "VACATION"  # 휴가 (출결 코드 없이 이름만)
    OUTING = "OUTING"  # 외출
    NOT_ENTERED = "NOT_ENTERED"  # 미입실 (입실 QR 전)
    ENTERED = "ENTERED"  # 정상 입실 (퇴실 전)
    LATE = "LATE"  # 지각
    EARLY_LEAVE = "EARLY_LEAVE"  # 조퇴 (정상 퇴실 시작 전 퇴실)
    ABSENT = "ABSENT"  # 결석 (정상 퇴실 시작까지 입실 없음, 지각 처리 마감 뒤 입실)
    NOT_CHECKED_OUT = "NOT_CHECKED_OUT"  # 미퇴실 (정상 퇴실 시작부터 퇴실 없음)
    ATTENDED = "ATTENDED"  # 정상 출석


class ZepStatus(StrEnum):
    NO_CLASS = "NO_CLASS"
    PAUSED = "PAUSED"
    NOT_ENTERED = "NOT_ENTERED"  # 미입실
    ENTERED = "ENTERED"  # 입실 완료 (수업 전 접속만)
    READY = "READY"  # 수강 준비 완료 (수업 전 접속 + 카메라 ON)
    ATTENDING = "ATTENDING"  # 수강중
    ON_BREAK = "ON_BREAK"  # 휴식중 (카메라 OFF·ZEP 퇴장)
    LUNCH = "LUNCH"  # 점심
    ONLINE = "ONLINE"  # 접속중
    LEFT = "LEFT"  # 퇴실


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
    hrd: HrdDayValues | None = None
    # HRD 값을 아는지: HRD 훈련생 ID가 있고 오늘 HRD를 받았음
    hrd_known: bool = False
    first_entry_at: datetime | None = None  # 오늘 처음 ZEP 입실
    ready_at: datetime | None = None  # 오늘 '수강 준비 완료' 히스토리 시각


def hrd_status(
    phase: LivePhase, schedule: DaySchedule, now: datetime, day: StudentDay, *, paused: bool
) -> HrdStatus:
    if phase is LivePhase.NO_CLASS:
        return HrdStatus.NO_CLASS
    if paused:
        return HrdStatus.PAUSED
    if not day.hrd_known:
        return HrdStatus.UNKNOWN
    v = day.hrd
    if v is None:
        return _no_entry(schedule, now)
    if v.status_code is None and v.status_name:
        return HrdStatus.VACATION
    if v.status_name == "외출":
        return HrdStatus.OUTING
    if v.entry_minute is None:
        return _no_entry(schedule, now)
    entry = at_minute(schedule.day, v.entry_minute)
    if entry >= schedule.late_cutoff:
        return HrdStatus.ABSENT
    if v.exit_minute is not None and at_minute(schedule.day, v.exit_minute) < (
        schedule.normal_checkout_from
    ):
        return HrdStatus.EARLY_LEAVE
    if v.exit_minute is None and now >= schedule.normal_checkout_from:
        return HrdStatus.NOT_CHECKED_OUT
    if schedule.is_late_entry(entry):
        return HrdStatus.LATE
    return HrdStatus.ENTERED if v.exit_minute is None else HrdStatus.ATTENDED


def _no_entry(schedule: DaySchedule, now: datetime) -> HrdStatus:
    return HrdStatus.ABSENT if now >= schedule.normal_checkout_from else HrdStatus.NOT_ENTERED


def zep_status(
    phase: LivePhase,
    schedule: DaySchedule,
    now: datetime,
    day: StudentDay,
    hrd: HrdStatus,
    *,
    paused: bool,
) -> tuple[ZepStatus, datetime | None]:
    """ZEP 수강 상태와 그 상태가 시작된 시각 (모르면 None)."""
    if phase is LivePhase.NO_CLASS:
        return ZepStatus.NO_CLASS, None
    if paused:
        return ZepStatus.PAUSED, None
    p = day.presence or Presence()
    camera = p.online and p.camera_on
    if now < schedule.watch_start:
        return ZepStatus.NOT_ENTERED, None
    if now < schedule.entry_deadline:
        if camera:
            return ZepStatus.READY, p.camera_at
        if p.online:
            return ZepStatus.ENTERED, p.online_at
        return ZepStatus.NOT_ENTERED, None
    if not _entered_today(schedule, day):
        return ZepStatus.NOT_ENTERED, None
    plain = (
        phase is LivePhase.AFTER
        or hrd is HrdStatus.EARLY_LEAVE
        or (phase is LivePhase.LUNCH and hrd in (HrdStatus.NOT_ENTERED, HrdStatus.ABSENT))
    )
    if plain:
        return (ZepStatus.ONLINE if p.online else ZepStatus.LEFT), p.online_at
    if phase is LivePhase.LUNCH:
        return ZepStatus.LUNCH, schedule.lunch_start
    if camera:
        return ZepStatus.ATTENDING, p.camera_at
    return ZepStatus.ON_BREAK, p.away_since or p.camera_at or p.online_at


def _entered_today(schedule: DaySchedule, day: StudentDay) -> bool:
    """감시 시작 뒤에 ZEP에 접속한 적이 있음 (그 전 기록은 무시)."""
    since = schedule.watch_start
    p = day.presence
    if p is not None and (p.online or (p.online_at is not None and p.online_at >= since)):
        return True
    return any(t is not None and t >= since for t in (day.first_entry_at, day.ready_at))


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
