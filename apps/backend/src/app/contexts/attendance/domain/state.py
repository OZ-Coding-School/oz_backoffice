"""수강생 ZEP 현재 상태와 그날 휴식·히스토리 (decisions T53·T80·T84, 재설계 계획 R-2).

현재 상태(`attendance_presences`, 수강생당 한 행)는 ZEP 접속·카메라와 각각 바뀐 시각·근거 메시지,
'꺼진 상태'(접속 + 카메라 ON이 아님)가 시작된 시각과 원인, 마지막 준비 시각, 마지막 이벤트 시각을
둔다. 날짜가 바뀌어도 이어진다. 출결 값은 HRD를 따르고(T80 ①) 여기서는 휴식·불참과 참고
히스토리만 만든다.

- **입실 기록**(T94·T95): 감시 시작 뒤 그날 처음 입장이면 'ZEP 입실 완료'(한 번), 그날 처음 접속 +
  카메라 ON이면 '수강 준비 완료'. 전날부터 카메라를 켠 채면 그날 0시를 준비 시각으로 본다.
  입장·퇴장마다 히스토리를 남기지 않는다(휴식의 원인·복귀 근거로 본다).
- **휴식**(T80 ③·T84 ①): 접속 + 카메라 ON이 아닌 동안이 휴식이다. ZEP 퇴장 또는 카메라 OFF로
  시작하고, 접속 + 카메라 ON이 될 때 끝난다(재입장만 하면 같은 휴식이 이어진다). 원인은 휴식 행의
  `kind`에만 남긴다.
- **계산**(T80 ④·T84 ②): 감시일에 계산 시작(`BreakCalc.start`: 정상 입실 마감과 HRD 입실 QR 중
  늦은 때)부터 정규 일정 종료까지, 점심을 빼고 센다. 계산 시작에 이미 꺼져 있으면 그때부터 휴식이다.
  휴식 행은 센 시간이 생기면 만들고 그때 '휴식 시작'을 남긴다. 분은 올림.
- **1회 휴식 제한 초과**: 한 휴식이 1회 제한보다 길어지는 순간(휴식마다 한 번, 경고 결정 대기).
- **1일 휴식 제한 초과**: 닫힌 휴식 분 + 진행 중 휴식이 1일 제한보다 많아지는 순간(하루 한 번).
  넘은 분은 훈련 불참이다(T80 ⑤). 휴식 행·'휴식 종료'에 그 휴식의 불참 분을 적는다(T84 ⑤).
- **결석 처리 대상**: 불참이 소정훈련시간의 절반 이상이 되는 순간(하루 한 번).
- **휴식 종료**(T84 ④): 복귀(접속 + 카메라 ON)하거나 정규 일정 종료 시각이 되면 휴식을 닫고
  '휴식 종료'를 남긴다. 복귀면 휴식이 시작된 뒤 다시 접속했는지로 근거(카메라 ON·ZEP 재입실)를
  휴식 행에 적는다(T95 ④). 하차·일시 감시 제외면 1분 작업이 발견한 시각에 닫고 '휴식 종료'는
  남기지 않는다(`close_now`, T94 ⑤).
- **순서**: 마지막으로 반영한 이벤트 시각보다 이르거나 같은 이벤트는 버린다. 이벤트를 반영하기
  전에 그 시각까지의 시간 기준 처리를 먼저 한다(1분 작업이 늦어도 결과가 같다).
"""

import dataclasses
import math
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from app.contexts.attendance.domain.enums import (
    ONCE_PER_DAY,
    BreakEndReason,
    BreakKind,
    BreakReturn,
    HistoryType,
    WarningDecision,
)
from app.contexts.attendance.domain.schedule import DaySchedule, at_minute
from app.contexts.attendance.domain.zep_log import ZepAction
from app.shared.ids import new_id
from app.shared.time import business_date

ZERO = timedelta()
MINUTE = timedelta(minutes=1)
SECOND = timedelta(seconds=1)


def minutes(value: timedelta) -> int:
    """분 (올림). 59초도 1분으로 센다."""
    return math.ceil(value / MINUTE) if value > ZERO else 0


@dataclass(frozen=True, slots=True)
class SlackRef:
    """근거 Slack 메시지 (T28)."""

    ts: str
    text: str


@dataclass(frozen=True, slots=True)
class ZepEvent:
    action: ZepAction
    at: datetime  # Slack `ts`의 시각 (T32)
    message: SlackRef


@dataclass(frozen=True, slots=True)
class Presence:
    """수강생 현재 상태 (`attendance_presences` 한 행)."""

    online: bool = False
    online_at: datetime | None = None  # 접속 상태가 바뀐 시각
    online_message: SlackRef | None = None
    camera_on: bool = False
    camera_at: datetime | None = None  # 카메라 상태가 바뀐 시각 (입장하면 꺼진 채 시작)
    camera_message: SlackRef | None = None
    ready_at: datetime | None = None  # 마지막으로 준비된 날의 준비 시각
    last_event_at: datetime | None = None
    # 꺼진 상태(접속 + 카메라 ON이 아님)가 시작된 시각·근거·원인. 켜지면 지운다 (T84 ①).
    # 한 번도 켜진 적이 없으면 없음 (계산 시작부터 휴식)
    away_since: datetime | None = None
    away_message: SlackRef | None = None
    away_kind: BreakKind | None = None

    @property
    def active(self) -> bool:
        """접속 + 카메라 ON (정상 훈련 참여, 재설계 문서 6번)."""
        return self.online and self.camera_on


@dataclass(frozen=True, slots=True)
class IntervalRow:
    """`attendance_breaks` 행 (id로 만들거나 덮어쓴다)."""

    id: uuid.UUID
    kind: BreakKind
    started_at: datetime
    start: SlackRef | None
    ended_at: datetime | None = None
    end: SlackRef | None = None
    end_reason: BreakEndReason | None = None
    returned_by: BreakReturn | None = None  # 복귀로 끝날 때의 근거 (T95 ④)
    minutes: int = 0  # 계산 구간(점심 제외) 안 분, 올림
    overflow_minutes: int = 0  # 그중 1일 제한을 넘어 훈련 불참으로 본 분 (T84 ⑤)
    over_limit_at: datetime | None = None  # 1회 제한을 넘은 시각
    # 경고 결정 (1회 제한을 넘으면 대기). 결정은 운영진이 하거나 자정에 자동 제재 없음 (T88).
    # ZEP 저장은 결정 칸을 덮어쓰지 않는다(COALESCE)
    warning_decision: WarningDecision | None = None
    warning_reason: str | None = None
    decided_by_id: uuid.UUID | None = None  # 자동 제재 없음이면 None
    decided_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class BreakCalc:
    """그날 휴식 계산 기준 (감시일이고 계산 대상일 때만)."""

    start: datetime  # 계산 시작 (정상 입실 마감과 HRD 입실 QR 중 늦은 때)
    daily_limit: timedelta  # 1일 휴식 제한


def break_calc(
    schedule: DaySchedule, *, monitoring: bool, linked: bool, qr_entry: datetime | None
) -> BreakCalc | None:
    """그날 휴식 계산 기준. 감시일이 아니거나 HRD 연결인데 입실 QR이 없으면 None."""
    if not monitoring:
        return None
    start = schedule.break_start(linked, qr_entry)
    if start is None:
        return None
    return BreakCalc(start=start, daily_limit=schedule.daily_break_allowance(qr_entry))


@dataclass(frozen=True, slots=True)
class DayRecord:
    """그날 기록에서 읽은 값."""

    calc: BreakCalc | None = None
    open_row: IntervalRow | None = None  # 그날 진행 중인 휴식 행
    closed_minutes: int = 0  # 그날 닫힌 휴식 분
    recorded: frozenset[HistoryType] = frozenset()  # 그날 이미 있는 '한 번만' 히스토리


@dataclass(frozen=True, slots=True)
class HistoryDraft:
    """새 히스토리. 한 번만 만드는 유형·같은 근거는 DB 유일 제약이 한 번으로 막는다."""

    type: HistoryType
    at: datetime
    break_id: uuid.UUID | None = None
    message: SlackRef | None = None
    id: uuid.UUID = field(default_factory=new_id, compare=False)  # 저장할 id (알림 근거)


@dataclass(frozen=True, slots=True)
class DayTotals:
    """일자 행에 쌓는 휴식 값 (T84 ⑤)."""

    daily_break_limit_minutes: int
    break_minutes: int
    non_participation_minutes: int


@dataclass(frozen=True, slots=True)
class Outcome:
    presence: Presence
    breaks: tuple[IntervalRow, ...] = ()
    histories: tuple[HistoryDraft, ...] = ()
    totals: DayTotals | None = None  # 계산한 날이면 일자 행 값
    due: datetime | None = None
    ignored: bool = False  # 순서가 지난 이벤트라 버림
    returned: tuple[uuid.UUID, ...] = ()  # 복귀로 끝난 휴식 (복귀 DM 근거, R-3)


@dataclass(kw_only=True)
class _Run:
    """한 번의 반영에서 쌓는 결과."""

    p: Presence
    schedule: DaySchedule
    calc: BreakCalc | None
    row: IntervalRow | None
    closed: int
    recorded: set[HistoryType]
    returned: list[uuid.UUID] = field(default_factory=list)
    rows: dict[uuid.UUID, IntervalRow] = field(default_factory=dict)
    histories: list[HistoryDraft] = field(default_factory=list)

    @classmethod
    def of(cls, presence: Presence, record: DayRecord, schedule: DaySchedule) -> "_Run":
        return cls(
            p=presence,
            schedule=schedule,
            calc=record.calc,
            row=record.open_row,
            closed=record.closed_minutes,
            recorded=set(record.recorded),
        )

    def set(self, **values: object) -> None:
        # 칸 이름은 이 모듈 안에서만 넘긴다
        self.p = dataclasses.replace(self.p, **values)  # type: ignore[arg-type]

    def add(self, draft: HistoryDraft) -> None:
        if draft.type in self.recorded:
            return
        if draft.type in ONCE_PER_DAY:
            self.recorded.add(draft.type)
        self.histories.append(draft)

    def write(self, row: IntervalRow) -> IntervalRow:
        self.rows[row.id] = row
        self.row = None if row.ended_at is not None else row
        return row

    @property
    def ready(self) -> datetime | None:
        """그날 준비 시각 (다른 날의 값이면 없음)."""
        r = self.p.ready_at
        return r if r is not None and business_date(r) == self.schedule.day else None

    def totals(self) -> DayTotals | None:
        if self.calc is None:
            return None
        limit = minutes(self.calc.daily_limit)
        total = self.closed + (self.row.minutes if self.row is not None else 0)
        return DayTotals(
            daily_break_limit_minutes=limit,
            break_minutes=total,
            non_participation_minutes=max(0, total - limit),
        )

    def outcome(self, now: datetime, *, ignored: bool = False) -> Outcome:
        return Outcome(
            presence=self.p,
            breaks=tuple(self.rows.values()),
            histories=tuple(self.histories),
            totals=None if ignored else self.totals(),
            due=None if ignored else _next_due(self, now),
            ignored=ignored,
            returned=tuple(self.returned),
        )


def apply_event(
    presence: Presence | None, record: DayRecord, event: ZepEvent, schedule: DaySchedule
) -> Outcome:
    """이벤트 하나를 반영한다. 호출하는 쪽은 수강생 잠금 안에서 부른다."""
    run = _Run.of(presence or Presence(), record, schedule)
    last = run.p.last_event_at
    if last is not None and event.at <= last:
        return run.outcome(event.at, ignored=True)
    _start_day(run)
    _advance(run, event.at)
    if event.action is ZepAction.ENTER:
        _enter(run, event)
    elif event.action is ZepAction.EXIT:
        _exit(run, event)
    elif event.action is ZepAction.CAMERA_ON:
        _camera_on(run, event)
    else:
        _camera_off(run, event)
    run.set(last_event_at=event.at)
    return run.outcome(event.at)


def advance(presence: Presence, record: DayRecord, now: datetime, schedule: DaySchedule) -> Outcome:
    """`now`까지의 시간 기준 처리 (1분 작업)."""
    run = _Run.of(presence, record, schedule)
    _start_day(run)
    _advance(run, now)
    return run.outcome(now)


def close_now(
    presence: Presence, record: DayRecord, now: datetime, schedule: DaySchedule
) -> Outcome:
    """`now`까지 처리하고 진행 중 휴식을 `now`에 닫는다 (하차·일시 감시 제외, T53 ⑥).

    다음 확인 시각은 없다. 현재 상태 행은 호출하는 쪽이 지운다.
    """
    run = _Run.of(presence, record, schedule)
    _start_day(run)
    _advance(run, now)
    _close(run, now, None, BreakEndReason.EXCLUDED)
    return dataclasses.replace(run.outcome(now), due=None)


# ---------------------------------------------------------------- 휴식
def _since(run: _Run) -> datetime | None:
    """지금 휴식의 시작 (계산하지 않거나 켜져 있으면 None)."""
    calc = run.calc
    if calc is None or run.p.active:
        return None
    if run.row is not None:
        return run.row.started_at
    off = run.p.away_since
    since = calc.start if off is None else max(off, calc.start)
    return since if since < run.schedule.end else None


def _kind(run: _Run) -> BreakKind:
    p = run.p
    if p.away_kind is not None:
        return p.away_kind
    return BreakKind.CAMERA_OFF if p.online else BreakKind.ZEP_EXIT


def _crossed(
    schedule: DaySchedule, since: datetime, already: timedelta, limit: timedelta, now: datetime
) -> datetime:
    """`already + since부터 센 시간`이 `limit`에 닿은 시각 (못 구하면 지금)."""
    at = schedule.reach(since, already, limit)
    return at if at is not None and at <= now else now


def _progress(run: _Run, now: datetime) -> None:
    """진행 중 휴식: 센 시간이 생기면 행을 만들고, 새로 넘은 제한을 히스토리로."""
    since = _since(run)
    calc = run.calc
    if since is None or calc is None:
        return
    schedule = run.schedule
    counted = schedule.counted(since, now)
    before = run.row
    row = before
    if row is None:
        if counted <= ZERO:
            return
        p = run.p
        start = p.away_message if p.away_since is not None and p.away_since >= since else None
        row = IntervalRow(new_id(), _kind(run), since, start)
        run.add(HistoryDraft(HistoryType.BREAK_START, since, break_id=row.id, message=start))
    if row.over_limit_at is None and counted > schedule.break_limit:
        at = _crossed(schedule, since, ZERO, schedule.break_limit, now)
        row = dataclasses.replace(
            row, over_limit_at=at, warning_decision=row.warning_decision or WarningDecision.PENDING
        )
        run.add(HistoryDraft(HistoryType.BREAK_OVER_LIMIT, at, break_id=row.id))
    already = timedelta(minutes=run.closed)
    limit = calc.daily_limit
    if already + counted > limit:
        run.add(
            HistoryDraft(
                HistoryType.DAILY_BREAK_OVER,
                _crossed(schedule, since, already, limit, now),
                break_id=row.id,
            )
        )
    absence = limit + schedule.training_time / 2
    if already + counted >= absence:
        run.add(
            HistoryDraft(
                HistoryType.ABSENCE_TARGET,
                _crossed(schedule, since, already, absence, now),
                break_id=row.id,
            )
        )
    used = minutes(counted)
    limit_minutes = minutes(limit)
    overflow = max(0, run.closed + used - limit_minutes) - max(0, run.closed - limit_minutes)
    row = dataclasses.replace(row, minutes=used, overflow_minutes=overflow)
    if row != before:
        run.write(row)


def _close(run: _Run, at: datetime, message: SlackRef | None, reason: BreakEndReason) -> None:
    """진행 중 휴식을 `at`(종료 뒤면 종료 시각)에 닫는다. 행이 없으면(센 시간이 없음) 그대로."""
    until = min(at, run.schedule.end)
    _progress(run, until)
    row = run.row
    if row is None:
        return
    ended_at = max(until, row.started_at)
    returned_by = None
    if reason is BreakEndReason.RETURNED:
        # 휴식이 시작된 뒤 다시 접속했으면 재입실로 돌아온 것이다
        online_at = run.p.online_at
        reentered = online_at is not None and online_at > row.started_at
        returned_by = BreakReturn.ZEP_REENTRY if reentered else BreakReturn.CAMERA_ON
    row = run.write(
        dataclasses.replace(
            row, ended_at=ended_at, end=message, end_reason=reason, returned_by=returned_by
        )
    )
    run.closed += row.minutes
    if (
        reason is not BreakEndReason.EXCLUDED
    ):  # 하차·감시 제외로 닫으면 종료는 남기지 않는다 (T94 ⑤)
        run.add(
            HistoryDraft(
                HistoryType.BREAK_END,
                row.ended_at or until,
                break_id=row.id,
                message=message,
            )
        )
    if reason is BreakEndReason.RETURNED:
        run.returned.append(row.id)


# ---------------------------------------------------------------- 시간
def _start_day(run: _Run) -> None:
    """전날부터 접속해 카메라를 켠 채면 그날 0시를 준비 시각으로 본다."""
    p = run.p
    midnight = at_minute(run.schedule.day, 0)
    if run.ready is None and p.active and p.camera_at is not None and p.camera_at < midnight:
        run.set(ready_at=midnight)
        run.add(HistoryDraft(HistoryType.READY, midnight))


def _advance(run: _Run, now: datetime) -> None:
    _progress(run, min(now, run.schedule.end))
    if now >= run.schedule.end:
        _close(run, run.schedule.end, None, BreakEndReason.CLASS_END)


def _next_due(run: _Run, now: datetime) -> datetime | None:
    """다음에 시간 기준 처리가 필요한 시각.

    카메라를 켠 채면 다음 날 0시(그날 준비 시각·'수강 준비 완료'를 남긴다)도 넣는다.
    """
    schedule, calc = run.schedule, run.calc
    midnight = at_minute(schedule.day + timedelta(days=1), 0)
    candidates = [midnight] if run.p.active else []
    since = _since(run)
    if calc is not None and since is not None and now < schedule.end:
        already = timedelta(minutes=run.closed)
        row = run.row
        if row is None:  # 센 시간이 생기면 행·'휴식 시작'을 만든다
            candidates.append(schedule.reach(since, ZERO, MINUTE) or schedule.end)
        # 제한 '초과'는 닿은 시각 바로 뒤에 일어난다
        if row is None or row.over_limit_at is None:
            reach = schedule.reach(since, ZERO, schedule.break_limit)
            candidates.append(reach + SECOND if reach is not None else schedule.end)
        if HistoryType.DAILY_BREAK_OVER not in run.recorded:
            reach = schedule.reach(since, already, calc.daily_limit)
            candidates.append(reach + SECOND if reach is not None else schedule.end)
        if HistoryType.ABSENCE_TARGET not in run.recorded:
            absence = calc.daily_limit + schedule.training_time / 2
            candidates.append(schedule.reach(since, already, absence) or schedule.end)
        candidates.append(schedule.end)
    later = [c for c in candidates if c > now]
    return min(later, default=None)


# ---------------------------------------------------------------- 이벤트
def _go_off(run: _Run, event: ZepEvent, kind: BreakKind) -> None:
    """켜진 상태에서 꺼짐: 휴식이 시작될 수 있는 시각을 남긴다."""
    run.set(away_since=event.at, away_message=event.message, away_kind=kind)


def _enter(run: _Run, event: ZepEvent) -> None:
    if event.at >= run.schedule.watch_start:  # 감시 시작 뒤 그날 처음 입장 (T95 ②)
        run.add(HistoryDraft(HistoryType.ZEP_ENTERED, event.at, message=event.message))
    was = run.p
    if was.active:
        # 접속한 채 다시 온 입장: ZEP는 카메라가 꺼진 채 시작한다
        _go_off(run, event, BreakKind.CAMERA_OFF)
    elif was.online:
        return  # 이미 접속해 있고 카메라도 꺼져 있음: 진행 중 휴식은 그대로
    else:
        run.set(online=True, online_at=event.at, online_message=event.message)
    run.set(camera_on=False, camera_at=event.at, camera_message=event.message)


def _exit(run: _Run, event: ZepEvent) -> None:
    if not run.p.online:
        return  # 이미 나가 있음
    if run.p.active:
        _go_off(run, event, BreakKind.ZEP_EXIT)
    run.set(
        online=False,
        online_at=event.at,
        online_message=event.message,
        camera_on=False,
        camera_at=event.at,
        camera_message=event.message,
    )


def _camera_on(run: _Run, event: ZepEvent) -> None:
    if not run.p.online:
        _enter(run, event)  # 입장 메시지를 놓쳤어도 접속은 했다
    if run.p.camera_on:
        return
    at = event.at
    if at < run.schedule.end:
        _close(run, at, event.message, BreakEndReason.RETURNED)
    run.set(
        camera_on=True,
        camera_at=at,
        camera_message=event.message,
        away_since=None,
        away_message=None,
        away_kind=None,
    )
    if run.ready is None:
        run.set(ready_at=at)
        run.add(HistoryDraft(HistoryType.READY, at, message=event.message))


def _camera_off(run: _Run, event: ZepEvent) -> None:
    if not run.p.online:
        _enter(run, event)
    if run.p.camera_on:
        _go_off(run, event, BreakKind.CAMERA_OFF)
        run.set(camera_on=False, camera_at=event.at, camera_message=event.message)
