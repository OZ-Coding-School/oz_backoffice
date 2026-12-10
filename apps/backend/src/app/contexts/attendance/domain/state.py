"""수강생 하루 상태와 전이 (decisions T20·T23·T24·T28·T34, 계획 §4.1·§4.2 `state.py`).

수강생마다 하루 상태(Redis에 둔다, T24)를 이벤트(입장·퇴장·카메라 ON·OFF)와 시간(1분 작업)으로
바꾸고, 그 결과 `zep_daily_logs`에 만들 행·고칠 행·알릴 판정·다음 확인 시각(`due`)을 돌려준다.

- **입실**: 그날 첫 입장, 또는 입실 시간 이후 첫 카메라 ON. 미입실 행이 있으면 그 행을 끝낸다.
- **미입실**: `입실 시간 + 지각 유예`가 지나도 입실이 없으면(상태를 아는 수강생만).
- **퇴실**: 퇴실 시간 이후 퇴장은 정상 퇴실(하루 하나). 그 전 퇴장은 재입실 대기(입실 시간 전·점심
  제외, T34) 안에 돌아오면 기록하지 않고, 지나면 조기 퇴실(진행 중) → 돌아오면 그 행을 끝낸다.
- **휴식**: 입실한 뒤 '접속해서 카메라를 켠 상태'가 아니면 모두 휴식이다(꺼진 때 ~ 다시 켤 때).
  감시 구간(점심 제외) 안의 시간만 세고, 구간 안 시간이 생길 때 행을 만든다. 회당·하루 제한을
  넘으면 구분을 올리고 알린다(구분마다 한 번). 퇴실 시간에 진행 중이면 퇴실 시간으로 닫는다.
- **상태를 모르면**(그날 상태 없이 감시 시작이 미입실 판정 시각 뒤, 또는 상태를 잃음) 첫 이벤트로
  상태만 알고 판정하지 않으며, 입실 판정·미입실 판정도 하지 않는다(T20 ⑦).
- **순서**: 마지막으로 반영한 이벤트 시각보다 이르거나 같은 이벤트는 버린다(T20 ⑥).
- 이벤트를 반영하기 전에 그 시각까지의 시간 기준 처리를 먼저 한다(1분 작업이 늦어도 결과가 같다).
  다만 입실 신호가 1분 작업보다 먼저 오면 미입실을 남기지 않고 지각 입실만 남긴다.

시간 기준 처리(`advance`)는 `due`가 지난 수강생마다 1분 작업이 부른다. 초과·미입실·조기 퇴실은
기준 시각보다 **늦을 때** 판정하므로 `due`가 지났어도 아직 아니면 다음 작업에서 다시 본다.
"""

import dataclasses
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from app.contexts.attendance.domain.enums import (
    AdminBasis,
    LogCategory,
    LogStatus,
    ZepEventType,
)
from app.contexts.attendance.domain.judgement import (
    break_category,
    break_status,
    entry_category,
    minutes,
    status_of,
)
from app.contexts.attendance.domain.schedule import DaySchedule
from app.contexts.attendance.domain.zep_log import ZepAction
from app.shared.ids import new_id


@dataclass(frozen=True, slots=True)
class SlackRef:
    """판정 근거 Slack 메시지 (T28)."""

    ts: str
    text: str


@dataclass(frozen=True, slots=True)
class ZepEvent:
    action: ZepAction
    at: datetime  # Slack `ts`의 시각 (T32)
    message: SlackRef


@dataclass(frozen=True, slots=True)
class OpenBreak:
    """꺼진 채로 있는 시간 (진행 중인 휴식)."""

    since: datetime
    start: SlackRef
    log_id: uuid.UUID | None = None  # 감시 구간 안 시간이 생겨 행을 만들었으면
    over_break: bool = False
    over_daily: bool = False
    reported_minutes: int = 0  # 행에 마지막으로 쓴 휴식 분


@dataclass(frozen=True, slots=True)
class PendingExit:
    """퇴실 시간 전 퇴장 (재입실 대기 중)."""

    at: datetime
    message: SlackRef
    deadline: datetime


@dataclass(frozen=True, slots=True)
class StudentDayState:
    day: date
    known: bool = True
    online: bool = False
    camera_on: bool = False
    entered: bool = False
    no_entry_log_id: uuid.UUID | None = None  # 아직 들어오지 않은 미입실 행
    exited: bool = False  # 정상 퇴실을 기록함
    pending_exit: PendingExit | None = None
    early_exit_log_id: uuid.UUID | None = None  # 아직 돌아오지 않은 조기 퇴실 행
    open_break: OpenBreak | None = None
    daily_break: timedelta = timedelta()  # 닫힌 휴식의 감시 구간 안 시간 합
    last_event_at: datetime | None = None

    @classmethod
    def fresh(cls, day: date) -> "StudentDayState":
        """그날 처음부터 지켜본 수강생 (미입실 판정 시각 전에 감시가 켜져 있었음)."""
        return cls(day=day)

    @classmethod
    def unknown(cls, day: date, daily_break: timedelta) -> "StudentDayState":
        """상태를 모르는 수강생. 하루 휴식 누계는 `zep_daily_logs`에서 다시 읽어 넘긴다."""
        return cls(day=day, known=False, entered=True, daily_break=daily_break)


@dataclass(frozen=True, slots=True)
class LogDraft:
    """새로 만들 `zep_daily_logs` 행."""

    id: uuid.UUID
    event_type: ZepEventType
    category: LogCategory
    status: LogStatus
    started_at: datetime
    start: SlackRef | None
    ended_at: datetime | None = None
    end: SlackRef | None = None
    break_minutes: int | None = None
    daily_break_minutes: int | None = None
    ongoing: bool = False


@dataclass(frozen=True, slots=True)
class LogPatch:
    """이미 있는 행에서 바꿀 칸 (None은 그대로). `status`는 판정 상태다.
    처리 완료(RESOLVED)된 행의 상태를 덮어쓸지는 저장하는 쪽이 정한다."""

    id: uuid.UUID
    category: LogCategory | None = None
    status: LogStatus | None = None
    ended_at: datetime | None = None
    end: SlackRef | None = None
    break_minutes: int | None = None
    daily_break_minutes: int | None = None
    ongoing: bool | None = None


@dataclass(frozen=True, slots=True)
class Alert:
    """정상이 아닌 판정 (알림 대상, T21). 휴식은 구분마다 한 번."""

    log_id: uuid.UUID
    category: LogCategory
    status: LogStatus


@dataclass(frozen=True, slots=True)
class Outcome:
    state: StudentDayState
    created: tuple[LogDraft, ...] = ()
    patches: tuple[LogPatch, ...] = ()
    alerts: tuple[Alert, ...] = ()
    due: datetime | None = None
    ignored: bool = False  # 순서가 지난 이벤트라 버림


@dataclass(kw_only=True)
class _Run:
    """한 번의 반영에서 쌓는 결과."""

    state: StudentDayState
    schedule: DaySchedule
    basis: AdminBasis
    created: list[LogDraft] = field(default_factory=list)
    patches: list[LogPatch] = field(default_factory=list)
    alerts: list[Alert] = field(default_factory=list)

    def set(self, **values: object) -> None:
        self.state = dataclasses.replace(self.state, **values)  # type: ignore[arg-type]  # 칸 이름은 이 모듈 안에서만 넘긴다

    def create(self, draft: LogDraft) -> None:
        self.created.append(draft)
        if draft.status is not LogStatus.NORMAL:
            self.alerts.append(Alert(draft.id, draft.category, draft.status))

    def outcome(self) -> Outcome:
        return Outcome(
            state=self.state,
            created=tuple(self.created),
            patches=tuple(self.patches),
            alerts=tuple(self.alerts),
            due=next_due(self.state, self.schedule),
        )


def apply_event(
    state: StudentDayState, event: ZepEvent, schedule: DaySchedule, basis: AdminBasis
) -> Outcome:
    """이벤트 하나를 반영한다. 호출하는 쪽은 수강생 잠금 안에서 부른다."""
    if state.last_event_at is not None and event.at <= state.last_event_at:
        return Outcome(state=state, due=next_due(state, schedule), ignored=True)
    online = event.action is not ZepAction.EXIT
    camera_on = event.action is ZepAction.CAMERA_ON
    if not state.known:
        known = dataclasses.replace(
            state, known=True, online=online, camera_on=camera_on, last_event_at=event.at
        )
        return Outcome(state=known, due=next_due(known, schedule))

    action = event.action
    is_entry = action is ZepAction.ENTER or (
        action is ZepAction.CAMERA_ON and event.at >= schedule.entry
    )
    run = _Run(state=state, schedule=schedule, basis=basis)
    _advance(run, event.at, entering=is_entry)
    run.set(online=online, camera_on=camera_on, last_event_at=event.at)
    if is_entry:
        _enter(run, event)
    if action in (ZepAction.ENTER, ZepAction.CAMERA_ON):
        _came_back(run, event)
    if action is ZepAction.EXIT:
        _exit(run, event)
    if action is ZepAction.CAMERA_ON:
        _close_break(run, event.at, event.message)
    elif run.state.entered and run.state.open_break is None:
        run.set(open_break=OpenBreak(since=event.at, start=event.message))
        _advance_break(run, event.at)
    return run.outcome()


def advance(
    state: StudentDayState, now: datetime, schedule: DaySchedule, basis: AdminBasis
) -> Outcome:
    """`now`까지의 시간 기준 처리 (1분 작업, 계획 §4.2)."""
    run = _Run(state=state, schedule=schedule, basis=basis)
    if state.known:
        _advance(run, now)
    return run.outcome()


def next_due(state: StudentDayState, schedule: DaySchedule) -> datetime | None:
    """다음에 시간 기준 처리가 필요한 시각."""
    if not state.known:
        return None
    candidates: list[datetime] = []
    if not state.entered and state.no_entry_log_id is None:
        candidates.append(schedule.late_deadline)
    if state.pending_exit is not None:
        candidates.append(state.pending_exit.deadline)
    b = state.open_break
    if b is not None:
        if b.log_id is None:
            first = schedule.reach(b.since, timedelta(), timedelta())
            if first is not None:
                candidates.append(first)
        else:
            if not b.over_break:
                at = schedule.reach(b.since, timedelta(), schedule.break_limit)
                if at is not None:
                    candidates.append(at)
            if not b.over_daily:
                at = schedule.reach(b.since, state.daily_break, schedule.daily_break_limit)
                if at is not None:
                    candidates.append(at)
            candidates.append(max(schedule.exit, b.since))
    return min(candidates, default=None)


def _advance(run: _Run, now: datetime, *, entering: bool = False) -> None:
    """`now`까지의 시간 기준 처리. 들어오는 이벤트 직전이면 미입실은 판정하지 않는다
    (1분 작업보다 입실 신호가 먼저 오면 지각 입실 하나만 남긴다)."""
    s, schedule = run.state, run.schedule
    if (
        not entering
        and not s.entered
        and s.no_entry_log_id is None
        and now > schedule.late_deadline
    ):
        draft = LogDraft(
            id=new_id(),
            event_type=ZepEventType.ATTENDANCE,
            category=LogCategory.NO_ENTRY,
            status=status_of(LogCategory.NO_ENTRY),
            started_at=schedule.late_deadline,
            start=None,
        )
        run.create(draft)
        run.set(no_entry_log_id=draft.id)
    pending = run.state.pending_exit
    if pending is not None and now > pending.deadline:
        _confirm_early_exit(run, pending)
    _advance_break(run, now)


def _confirm_early_exit(run: _Run, pending: PendingExit) -> None:
    draft = LogDraft(
        id=new_id(),
        event_type=ZepEventType.ATTENDANCE,
        category=LogCategory.EARLY_EXIT,
        status=status_of(LogCategory.EARLY_EXIT),
        started_at=pending.at,
        start=pending.message,
        ongoing=True,
    )
    run.create(draft)
    run.set(pending_exit=None, early_exit_log_id=draft.id)


def _enter(run: _Run, event: ZepEvent) -> None:
    if run.state.entered:
        return
    category = entry_category(run.schedule, event.at)
    run.create(
        LogDraft(
            id=new_id(),
            event_type=ZepEventType.ATTENDANCE,
            category=category,
            status=status_of(category),
            started_at=event.at,
            start=event.message,
        )
    )
    if run.state.no_entry_log_id is not None:
        run.patches.append(
            LogPatch(id=run.state.no_entry_log_id, ended_at=event.at, end=event.message)
        )
    run.set(entered=True, no_entry_log_id=None)


def _came_back(run: _Run, event: ZepEvent) -> None:
    """접속 신호(입장·카메라 ON): 재입실 대기를 풀거나 조기 퇴실 행을 끝낸다."""
    if run.state.pending_exit is not None:
        run.set(pending_exit=None)
    if run.state.early_exit_log_id is not None:
        run.patches.append(
            LogPatch(
                id=run.state.early_exit_log_id,
                ended_at=event.at,
                end=event.message,
                ongoing=False,
            )
        )
        run.set(early_exit_log_id=None)


def _exit(run: _Run, event: ZepEvent) -> None:
    s, schedule = run.state, run.schedule
    if not s.entered:
        return
    if event.at >= schedule.exit:
        if not s.exited:
            run.create(
                LogDraft(
                    id=new_id(),
                    event_type=ZepEventType.ATTENDANCE,
                    category=LogCategory.NORMAL_EXIT,
                    status=status_of(LogCategory.NORMAL_EXIT),
                    started_at=event.at,
                    start=event.message,
                )
            )
            run.set(exited=True)
    elif s.pending_exit is None and s.early_exit_log_id is None:
        run.set(
            pending_exit=PendingExit(
                at=event.at,
                message=event.message,
                deadline=schedule.reentry_deadline(event.at),
            )
        )


def _advance_break(run: _Run, now: datetime) -> None:
    """진행 중인 휴식: 구간 안 시간이 생기면 행 만들기, 분·초과 갱신, 퇴실 시간이면 닫기."""
    b, schedule = run.state.open_break, run.schedule
    if b is None:
        return
    if now >= schedule.exit:
        _close_break(run, now, None)
        return
    if b.log_id is None:
        first = schedule.reach(b.since, timedelta(), timedelta())
        if first is None or now < first:
            return
    _write_break(run, b, now, closed=False, end=None)


def _close_break(run: _Run, at: datetime, message: SlackRef | None) -> None:
    """휴식을 닫는다. 퇴실 시간 뒤에 닫으면 퇴실 시간으로 닫고 끝 근거 메시지는 남기지 않는다."""
    b = run.state.open_break
    if b is None:
        return
    end = min(at, max(run.schedule.exit, b.since))
    counted = run.schedule.counted(b.since, end)
    if b.log_id is not None or counted > timedelta():
        _write_break(run, b, end, closed=True, end=message if end == at else None)
    run.set(open_break=None, daily_break=run.state.daily_break + counted)


def _write_break(
    run: _Run, b: OpenBreak, now: datetime, *, closed: bool, end: SlackRef | None
) -> None:
    """휴식 행을 `now` 기준으로 만들거나 고치고, 새로 넘은 제한을 알린다."""
    schedule, daily = run.schedule, run.state.daily_break
    counted = schedule.counted(b.since, now)
    over_break = b.over_break or counted > schedule.break_limit
    over_daily = b.over_daily or daily + counted > schedule.daily_break_limit
    category = break_category(over_break=over_break, over_daily=over_daily)
    status = break_status(over_break=over_break, over_daily=over_daily, basis=run.basis)
    break_minutes, daily_minutes = minutes(counted), minutes(daily + counted)
    log_id = b.log_id
    if log_id is None:
        log_id = new_id()
        run.created.append(
            LogDraft(
                id=log_id,
                event_type=ZepEventType.CAMERA,
                category=category,
                status=status,
                started_at=b.since,
                start=b.start,
                ended_at=now if closed else None,
                end=end,
                break_minutes=break_minutes,
                daily_break_minutes=daily_minutes,
                ongoing=not closed,
            )
        )
    elif (
        closed
        or (over_break, over_daily) != (b.over_break, b.over_daily)
        or break_minutes != b.reported_minutes
    ):
        run.patches.append(
            LogPatch(
                id=log_id,
                category=category,
                status=status,
                ended_at=now if closed else None,
                end=end,
                break_minutes=break_minutes,
                daily_break_minutes=daily_minutes,
                ongoing=False if closed else None,
            )
        )
    newly_daily = over_daily and not b.over_daily
    if newly_daily or (over_break and not b.over_break):
        alerted = (
            LogCategory.DAILY_BREAK_OVER_LIMIT if newly_daily else LogCategory.BREAK_OVER_LIMIT
        )
        run.alerts.append(Alert(log_id, alerted, status))
    run.set(
        open_break=dataclasses.replace(
            b,
            log_id=log_id,
            over_break=over_break,
            over_daily=over_daily,
            reported_minutes=break_minutes,
        )
    )
