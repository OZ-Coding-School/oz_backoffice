"""수강생 하루 ZEP 상태와 전이 (decisions T35·T39·T40·T51, 계획 §4.2 `state.py`).

수강생마다 하루 상태(Redis에 둔다)를 ZEP 이벤트(입장·퇴장·카메라 ON·OFF)와
시간(1분 작업)으로 바꾸고, 저장할 휴식·ZEP 퇴실 구간 행, 새 확인 항목,
일자 행 값, 다음 확인 시각(`due`)을 돌려준다.
HRD 값(QR)은 쓰지 않는다(T51 ②: 휴식은 ZEP 입실 + 카메라 ON부터).

- **준비 시각(`ready_at`)**: 그날 처음 ZEP에 접속해 카메라를 켠 시각.
  이때부터 휴식을 센다. 시작 + ZEP 미입실 유예보다 늦으면(종료 전)
  'ZEP 입실 지연'. 하루 휴식 총량도 이 시각 기준(T51 ③).
- **휴식(CAMERA_OFF)**: 준비된 뒤 접속한 채 카메라가 꺼진 때 ~ 다시 켤 때.
  퇴장하면 그때 끊고, 다시 들어왔는데 카메라가 꺼져 있으면 들어온 때부터
  새 휴식(T51 ④). 수업 시간(시작 ~ 종료, 점심 제외) 안의 시간만 센다.
  1회 제한보다 길어지면 그달 몇 번째 초과인지 매겨 첫 번째는 '휴식 경고',
  두 번째부터 '외출 처리 필요'. 닫힌 휴식 + 진행 중 휴식 + 휴식으로 처리된
  분이 하루 총량보다 많아지면 '하루 총량 초과'(하루 한 번).
- **ZEP 퇴실 구간(ZEP_EXIT)**: 준비된 뒤 퇴장 ~ 다시 입장. 수업 시간에 걸친
  시간이 있을 때만 행을 만들고(T51 ⑤), 다시 들어오면 'ZEP 재입실'.
  휴식 한도에는 넣지 않는다.
- **수업 종료**: 진행 중인 휴식·퇴실 구간을 종료 시각으로 닫는다. 준비된
  수강생이 그때 퇴장해 있거나 카메라가 꺼져 있으면 '조기 퇴실'(근거는 그 구간).
- **상태를 모르면**(그날 상태 없이 감시를 수업 중에 켰거나 상태를 잃음)
  첫 이벤트로 접속·카메라 상태만 알고 'ZEP 입실 지연'은 판정하지 않는다.
- **순서**: 마지막으로 반영한 이벤트 시각보다 이르거나 같은 이벤트는 버린다.
- 이벤트를 반영하기 전에 그 시각까지의 시간 기준 처리를 먼저 한다
  (1분 작업이 늦어도 결과가 같다). 초과는 제한보다 **클 때**라 `due`가
  지났어도 아직 아니면 다음 작업에서 다시 본다.
"""

import dataclasses
import math
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from app.contexts.attendance.domain.enums import BreakKind, IssueType
from app.contexts.attendance.domain.schedule import DaySchedule
from app.contexts.attendance.domain.zep_log import ZepAction
from app.shared.ids import new_id

ZERO = timedelta()


def minutes(value: timedelta) -> int:
    """분 (올림). 59초도 1분으로 센다."""
    return math.ceil(value / timedelta(minutes=1)) if value > ZERO else 0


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
class OpenInterval:
    """진행 중인 휴식 또는 ZEP 퇴실 구간."""

    kind: BreakKind
    since: datetime
    start: SlackRef | None
    break_id: uuid.UUID | None = None  # 수업 시간 안 시간이 생겨 행을 만들었으면
    over_limit_seq: int | None = None  # 1회 제한 초과 순번 (CAMERA_OFF만)
    over_daily: bool = False  # 이 휴식에서 하루 총량을 넘음
    written_minutes: int = 0  # 행에 마지막으로 쓴 분 (분이 바뀌면 다시 쓴다, T52 ③)


@dataclass(frozen=True, slots=True)
class StudentDayState:
    day: date
    known: bool = True
    online: bool = False
    camera_on: bool = False
    zep_entered_at: datetime | None = None  # 그날 첫 ZEP 입장
    ready_at: datetime | None = None  # ZEP 입실 + 카메라 ON (휴식을 세기 시작)
    break_total: timedelta = ZERO  # 닫힌 휴식의 수업 시간 안 시간 합
    handled_break: timedelta = ZERO  # 확인 항목에서 '휴식 처리'로 더한 시간 (AT-12)
    month_over_count: int = 0  # 그달 1회 제한 초과 횟수 (오늘 것 포함)
    daily_exceeded: bool = False
    open_break: OpenInterval | None = None
    open_exit: OpenInterval | None = None
    ended: bool = False  # 수업 종료 처리를 함
    last_event_at: datetime | None = None

    @classmethod
    def fresh(cls, day: date, *, month_over_count: int = 0) -> "StudentDayState":
        """그날 처음부터 지켜본 수강생. 그달 지난 초과 횟수는 휴식 기록에서 세어 넘긴다."""
        return cls(day=day, month_over_count=month_over_count)

    @classmethod
    def unknown(
        cls,
        day: date,
        *,
        zep_entered_at: datetime | None,
        ready_at: datetime | None,
        break_total: timedelta,
        handled_break: timedelta,
        month_over_count: int,
        daily_exceeded: bool,
    ) -> "StudentDayState":
        """상태를 모르는 수강생. 누계는 일자·휴식 행에서 다시 읽어 넘긴다."""
        return cls(
            day=day,
            known=False,
            zep_entered_at=zep_entered_at,
            ready_at=ready_at,
            break_total=break_total,
            handled_break=handled_break,
            month_over_count=month_over_count,
            daily_exceeded=daily_exceeded,
        )


@dataclass(frozen=True, slots=True)
class BreakRow:
    """저장할 `attendance_breaks` 행 (id로 만들거나 덮어쓴다)."""

    id: uuid.UUID
    kind: BreakKind
    started_at: datetime
    start: SlackRef | None
    ended_at: datetime | None
    end: SlackRef | None
    minutes: int
    over_limit_seq: int | None
    over_daily: bool


@dataclass(frozen=True, slots=True)
class IssueDraft:
    """새 확인 항목. 같은 날·같은 유형·같은 근거는 하나(DB 유일)."""

    type: IssueType
    break_id: uuid.UUID | None = None


@dataclass(frozen=True, slots=True)
class DayValues:
    """일자 행의 ZEP·휴식 칸."""

    zep_first_entry_at: datetime | None
    zep_camera_on_at: datetime | None
    daily_break_allowance_minutes: int | None
    break_minutes: int  # 닫힌 휴식 + 진행 중 휴식 (수업 시간 안, 올림)


@dataclass(frozen=True, slots=True)
class Outcome:
    state: StudentDayState
    day: DayValues
    breaks: tuple[BreakRow, ...] = ()
    issues: tuple[IssueDraft, ...] = ()
    due: datetime | None = None
    ignored: bool = False  # 순서가 지난 이벤트라 버림


def allowance(state: StudentDayState, schedule: DaySchedule) -> timedelta | None:
    """하루 휴식 총량. 준비되기 전에는 없음."""
    return schedule.daily_break_allowance(state.ready_at) if state.ready_at else None


@dataclass(kw_only=True)
class _Run:
    """한 번의 반영에서 쌓는 결과."""

    state: StudentDayState
    schedule: DaySchedule
    breaks: dict[uuid.UUID, BreakRow] = field(default_factory=dict)
    issues: list[IssueDraft] = field(default_factory=list)

    def set(self, **values: object) -> None:
        self.state = dataclasses.replace(self.state, **values)  # type: ignore[arg-type]  # 칸 이름은 이 모듈 안에서만 넘긴다

    def outcome(self, now: datetime, *, ignored: bool = False) -> Outcome:
        return Outcome(
            state=self.state,
            day=day_values(self.state, self.schedule, now),
            breaks=tuple(self.breaks.values()),
            issues=tuple(self.issues),
            due=next_due(self.state, self.schedule),
            ignored=ignored,
        )


def apply_event(state: StudentDayState, event: ZepEvent, schedule: DaySchedule) -> Outcome:
    """이벤트 하나를 반영한다. 호출하는 쪽은 수강생 잠금 안에서 부른다."""
    run = _Run(state=state, schedule=schedule)
    if state.last_event_at is not None and event.at <= state.last_event_at:
        return run.outcome(event.at, ignored=True)
    if state.known:
        _advance(run, event.at)
    elif event.at >= schedule.end:
        run.set(ended=True)  # 종료 뒤에 처음 안 상태로는 조기 퇴실을 판정하지 않는다
    action, at = event.action, event.at
    if action is ZepAction.ENTER:
        _enter(run, event)
    elif action is ZepAction.EXIT:
        _exit(run, event)
    elif action is ZepAction.CAMERA_ON:
        _camera_on(run, event, judge=state.known)
    else:
        _camera_off(run, event)
    run.set(known=True, last_event_at=at)
    return run.outcome(at)


def advance(state: StudentDayState, now: datetime, schedule: DaySchedule) -> Outcome:
    """`now`까지의 시간 기준 처리 (1분 작업, 계획 §4.2)."""
    run = _Run(state=state, schedule=schedule)
    if state.known:
        _advance(run, now)
    return run.outcome(now)


def with_handled_break(state: StudentDayState, handled: timedelta) -> StudentDayState:
    """확인 항목에서 '휴식 처리'한 시간을 바꾼다 (AT-12). 초과 여부는 다음 처리에서 다시 본다."""
    return dataclasses.replace(state, handled_break=handled)


def day_values(state: StudentDayState, schedule: DaySchedule, now: datetime) -> DayValues:
    total = state.break_total
    if state.open_break is not None:
        total += schedule.counted(state.open_break.since, min(now, schedule.end))
    limit = allowance(state, schedule)
    return DayValues(
        zep_first_entry_at=state.zep_entered_at,
        zep_camera_on_at=state.ready_at,
        daily_break_allowance_minutes=minutes(limit) if limit is not None else None,
        break_minutes=minutes(total),
    )


def next_due(state: StudentDayState, schedule: DaySchedule) -> datetime | None:
    """다음에 시간 기준 처리가 필요한 시각."""
    if not state.known or state.ended:
        return None
    candidates: list[datetime] = []
    if state.ready_at is not None or state.open_exit is not None:
        candidates.append(schedule.end)
    b = state.open_break
    if b is not None:
        if b.break_id is None:
            first = schedule.reach(b.since, ZERO, ZERO)
            if first is not None:
                candidates.append(first)
        if b.over_limit_seq is None:
            at = schedule.reach(b.since, ZERO, schedule.break_limit)
            if at is not None:
                candidates.append(at)
        limit = allowance(state, schedule)
        if not state.daily_exceeded and limit is not None:
            at = schedule.reach(b.since, state.break_total + state.handled_break, limit)
            if at is not None:
                candidates.append(at)
    e = state.open_exit
    if e is not None and e.break_id is None:
        first = schedule.reach(e.since, ZERO, ZERO)
        if first is not None:
            candidates.append(first)
    return min(candidates, default=None)


# ---------------------------------------------------------------- 이벤트
def _enter(run: _Run, event: ZepEvent) -> None:
    if run.state.zep_entered_at is None:
        run.set(zep_entered_at=event.at)
    if run.state.open_exit is not None:
        came_back = _close_interval(run, run.state.open_exit, event.at, event.message)
        run.set(open_exit=None)
        if came_back is not None:
            run.issues.append(IssueDraft(IssueType.ZEP_REENTRY, came_back))
    run.set(online=True, camera_on=False)
    _open_break_if_off(run, event)


def _exit(run: _Run, event: ZepEvent) -> None:
    if run.state.open_break is not None:
        _close_break(run, event.at, event.message)
    run.set(online=False, camera_on=False)
    s = run.state
    if s.ready_at is not None and not s.ended and s.open_exit is None:
        run.set(open_exit=OpenInterval(BreakKind.ZEP_EXIT, since=event.at, start=event.message))


def _camera_on(run: _Run, event: ZepEvent, *, judge: bool) -> None:
    if run.state.zep_entered_at is None:
        run.set(zep_entered_at=event.at)  # 입장 메시지를 놓쳤어도 접속은 했다
    if run.state.open_break is not None:
        _close_break(run, event.at, event.message)
    run.set(online=True, camera_on=True)
    s, schedule = run.state, run.schedule
    if s.ready_at is None:
        run.set(ready_at=event.at)
        if judge and schedule.zep_grace_deadline < event.at < schedule.end:
            run.issues.append(IssueDraft(IssueType.ZEP_LATE_ENTRY))


def _camera_off(run: _Run, event: ZepEvent) -> None:
    if run.state.zep_entered_at is None:
        run.set(zep_entered_at=event.at)
    run.set(online=True, camera_on=False)
    _open_break_if_off(run, event)


def _open_break_if_off(run: _Run, event: ZepEvent) -> None:
    s = run.state
    if s.ready_at is None or s.ended or s.camera_on or s.open_break is not None:
        return
    run.set(open_break=OpenInterval(BreakKind.CAMERA_OFF, since=event.at, start=event.message))


# ---------------------------------------------------------------- 시간
def _advance(run: _Run, now: datetime) -> None:
    if run.state.ended:
        return
    until = min(now, run.schedule.end)
    if run.state.open_break is not None:
        _progress_break(run, until)
    if run.state.open_exit is not None:
        _progress_exit(run, until)
    if now >= run.schedule.end:
        _end_of_class(run)


def _progress_break(run: _Run, now: datetime) -> None:
    """진행 중인 휴식: 수업 시간 안 시간이 생기면 행 만들기, 새로 넘은 제한을 확인 항목으로."""
    b = run.state.open_break
    if b is None:
        return
    schedule = run.schedule
    counted = schedule.counted(b.since, now)
    if b.break_id is None and counted <= ZERO:
        return
    changed = b.break_id is None
    b = dataclasses.replace(b, break_id=b.break_id or new_id())
    if b.over_limit_seq is None and counted > schedule.break_limit:
        seq = run.state.month_over_count + 1
        b = dataclasses.replace(b, over_limit_seq=seq)
        run.set(month_over_count=seq)
        issue = IssueType.BREAK_WARNING if seq == 1 else IssueType.BREAK_OUTING_REQUIRED
        run.issues.append(IssueDraft(issue, b.break_id))
        changed = True
    limit = allowance(run.state, schedule)
    used = run.state.break_total + counted + run.state.handled_break
    if not run.state.daily_exceeded and limit is not None and used > limit:
        b = dataclasses.replace(b, over_daily=True)
        run.set(daily_exceeded=True)
        run.issues.append(IssueDraft(IssueType.DAILY_BREAK_EXCEEDED, b.break_id))
        changed = True
    if changed or minutes(counted) != b.written_minutes:
        b = dataclasses.replace(b, written_minutes=minutes(counted))
        _write(run, b, counted, ended_at=None, end=None)
    run.set(open_break=b)


def _progress_exit(run: _Run, now: datetime) -> None:
    e = run.state.open_exit
    if e is None:
        return
    counted = run.schedule.counted(e.since, now)
    if e.break_id is None and counted <= ZERO:
        return
    if e.break_id is None or minutes(counted) != e.written_minutes:
        e = dataclasses.replace(
            e, break_id=e.break_id or new_id(), written_minutes=minutes(counted)
        )
        run.set(open_exit=e)
        _write(run, e, counted, ended_at=None, end=None)


def _close_break(run: _Run, at: datetime, message: SlackRef | None) -> uuid.UUID | None:
    """휴식을 `at`에 닫고 행이 있으면 그 id."""
    _progress_break(run, at)
    b = run.state.open_break
    if b is None:
        return None
    counted = run.schedule.counted(b.since, at)
    break_id = _close_interval(run, b, at, message)
    run.set(open_break=None, break_total=run.state.break_total + counted)
    return break_id


def _close_interval(
    run: _Run, interval: OpenInterval, at: datetime, message: SlackRef | None
) -> uuid.UUID | None:
    """구간을 `at`에 닫고 행이 있으면(수업 시간에 걸쳤으면) 그 id."""
    if interval.kind is BreakKind.ZEP_EXIT:
        _progress_exit(run, at)
        interval = run.state.open_exit or interval
    counted = run.schedule.counted(interval.since, at)
    if interval.break_id is None:
        return None
    _write(run, interval, counted, ended_at=at, end=message)
    return interval.break_id


def _end_of_class(run: _Run) -> None:
    """수업 종료: 구간을 종료 시각으로 닫고 조기 퇴실을 본다."""
    s, end = run.state, run.schedule.end
    early = s.ready_at is not None and (not s.online or not s.camera_on)
    source: uuid.UUID | None = None
    if s.open_break is not None:
        source = _close_break(run, end, None)
    if run.state.open_exit is not None:
        exit_id = _close_interval(run, run.state.open_exit, end, None)
        run.set(open_exit=None)
        source = source or exit_id
    if early:
        run.issues.append(IssueDraft(IssueType.EARLY_EXIT, source))
    run.set(ended=True)


def _write(
    run: _Run,
    interval: OpenInterval,
    counted: timedelta,
    *,
    ended_at: datetime | None,
    end: SlackRef | None,
) -> None:
    if interval.break_id is None:
        return
    run.breaks[interval.break_id] = BreakRow(
        id=interval.break_id,
        kind=interval.kind,
        started_at=interval.since,
        start=interval.start,
        ended_at=ended_at,
        end=end,
        minutes=minutes(counted),
        over_limit_seq=interval.over_limit_seq,
        over_daily=interval.over_daily,
    )
