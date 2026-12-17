"""수강생 ZEP 현재 상태와 그날 히스토리·구간 (decisions T35·T39·T51·T53·T54·T60·T61, 계획 AT-10c).

현재 상태(`attendance_presences`, 수강생당 한 행)는 ZEP 접속·카메라와 각각 바뀐 시각·근거 메시지,
그날 준비 시각, 마지막 이벤트 시각만 둔다. 날짜가 바뀌어도 이어진다. 그날 값(휴식 누계·하루
총량·초과 여부·최초 입실 등)은 칸 없이 구간·히스토리 기록에서 읽는다(`DayRecord`, T54).
출결 값은 HRD를 따르고(T53) 여기서는 참고 히스토리와 휴식·ZEP 퇴실 구간만 만든다.

- **준비 시각**: 그날 ZEP 접속 + 카메라 ON을 처음 맞춘 시각. 이때부터 휴식을 센다.
  '수강 준비 완료' 히스토리를 남기고(T55), 시작 + 미입실 유예 분이 다 지난 뒤면(종료 전,
  분 단위 T60 ②) 'ZEP 입실 지연'. 하루 휴식 총량 기준(T51 ③). 전날부터 카메라를 켠 채면
  그날 0시를 준비 시각으로 본다(근거 메시지 없음). 그래서 카메라를 켠 채면 다음 확인 시각에
  다음 날 0시를 넣는다.
- **진행 중 휴식(CAMERA_OFF)**: 그날 준비된 뒤 접속한 채 카메라가 꺼진 동안(시작 = 카메라가
  바뀐 시각). **진행 중 ZEP 퇴실(ZEP_EXIT)**: 그날 준비된 뒤 퇴장해 다시 들어와 카메라를 켜기
  전까지(시작 = 퇴장 시각 `away_since`, T62 ①). 재입실 뒤 카메라를 켜기 전 시간은 카메라 OFF
  휴식이 아니라 이 구간이다. 구간 행은 수업 시간(시작 ~ 종료, 점심 제외)에 걸친 시간이 생기면
  만들고, (수강생, 종류, 시작 시각)으로 하나다. 분은 수업 시간 안만 올림으로 센다.
- **1회 휴식 제한 초과**: 진행 중 휴식이 1회 제한보다 길어지면 그달 경고 순번을 매긴다(첫
  번째도 확인 필요, T61 ①). 운영진이 경고를 취소한 구간은 다시 매기지 않는다.
  **하루 휴식 제한 초과**: 닫힌 휴식(카메라 OFF + 휴식으로 본 ZEP 퇴실) + 진행 중
  휴식이 하루 총량보다 많아지면(하루 한 번, 확인 필요).
- **ZEP 퇴실 구간**(T60 ⑦·T61·T62): 1회 제한 안에 재입실 + 카메라 ON을 마치면 자동으로
  휴식(하루 휴식에 넣음), 제한을 넘는 순간 'ZEP 퇴실 제한 초과'(확인 필요, 구간마다 하나).
- **훈련 참여 시간 절반 미만**(T60 ④·T61 ⑦): 미참여 시간(시작 ~ 준비 전 + 모든 구간의 분)이
  소정훈련시간의 절반보다 커지는 순간(하루 한 번, 확인 필요). 그날 준비된 수강생만 본다.
- **입장·퇴장**: 그날 첫 입장은 '최초 입실'. 감시 구간(감시 시작 ~ 퇴실 마감) 안의 그 뒤 입장은
  '재입실'(참고), 퇴장은 수업 시간(점심 제외) 중이면 '중도 퇴실', 아니면 '퇴실'. 입장 메시지
  없이 카메라 이벤트가 오면 그때 들어온 것으로 본다.
- **수업 종료**: 진행 중 구간을 종료 시각으로 닫고, 그날 준비된 수강생이 수업 중 ZEP에서 나가
  그때까지 돌아오지 않았으면(재입실했어도 카메라를 켜지 않았으면, T62 ②) '조기 퇴실'(확인 필요,
  T60 ⑥). 카메라만 꺼져 있으면 휴식으로만
  본다. 같은 구간의 'ZEP 퇴실 제한 초과'는 호출하는 쪽이 자동 확인한다(T61 ⑥). 종료 뒤 이벤트를
  이미 반영했으면(종료 때 상태를 모름) 보지 않는다.
- **감시 제외**: 하차·일시 감시 제외가 되면 1분 작업이 진행 중 구간을 발견한 시각에 닫는다
  (`close_now`, T53 ⑥). 현재 상태 행은 호출하는 쪽이 지운다.
- **순서**: 마지막으로 반영한 이벤트 시각보다 이르거나 같은 이벤트는 버린다. 이벤트를 반영하기
  전에 그 시각까지의 시간 기준 처리를 먼저 한다(1분 작업이 늦어도 결과가 같다).
"""

import dataclasses
import math
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from app.contexts.attendance.domain.enums import ONCE_PER_DAY, BreakKind, HistoryType
from app.contexts.attendance.domain.schedule import DaySchedule, at_minute
from app.contexts.attendance.domain.zep_log import ZepAction
from app.shared.ids import new_id
from app.shared.time import business_date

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
    # 진행 중 ZEP 퇴실 구간의 시작(중도 퇴실 시각)과 근거 메시지. 재입실 뒤 카메라를 켜면 끝 (T62)
    away_since: datetime | None = None
    away_message: SlackRef | None = None


@dataclass(frozen=True, slots=True)
class IntervalRow:
    """`attendance_breaks` 행 (id로 만들거나 덮어쓴다)."""

    id: uuid.UUID
    kind: BreakKind
    started_at: datetime
    start: SlackRef | None
    ended_at: datetime | None = None
    end: SlackRef | None = None
    minutes: int = 0
    over_limit_seq: int | None = None  # 그달 경고 순번 (1회 휴식 초과·경고 붙인 ZEP 퇴실, T61 ⑤)
    counted_as_break: bool = False  # 휴식으로 본 ZEP 퇴실 구간 (자동·확인, T60 ⑦)
    warning_canceled: bool = False  # 운영진이 경고를 취소함 (다시 매기지 않음, T61 ⑤)


@dataclass(frozen=True, slots=True)
class DayRecord:
    """그날 기록에서 읽은 값."""

    break_row: IntervalRow | None = None  # 지금 카메라 OFF 구간(시작 시각이 같은)의 행
    exit_row: IntervalRow | None = None  # 지금 ZEP 퇴실 구간의 행
    closed_break_minutes: int = 0  # 닫힌 카메라 OFF 휴식 + 휴식으로 본 ZEP 퇴실 구간의 분
    closed_absent_minutes: int = 0  # 닫힌 모든 구간(휴식·ZEP 퇴실)의 분 (미참여 시간, T61 ⑦)
    month_over_count: int = 0  # 그달(그날 포함) 경고 순번이 있는 구간 수
    recorded: frozenset[HistoryType] = frozenset()  # 그날 이미 있는 '한 번만' 히스토리
    flagged_exits: frozenset[uuid.UUID] = frozenset()  # 'ZEP 퇴실 제한 초과'가 있는 구간


@dataclass(frozen=True, slots=True)
class HistoryDraft:
    """새 히스토리. 한 번만 만드는 유형·같은 근거는 DB 유일 제약이 한 번으로 막는다."""

    type: HistoryType
    at: datetime
    needs_check: bool
    break_id: uuid.UUID | None = None
    message: SlackRef | None = None
    id: uuid.UUID = field(default_factory=new_id, compare=False)  # 저장할 id (DM 근거, T62)


@dataclass(frozen=True, slots=True)
class Outcome:
    presence: Presence
    breaks: tuple[IntervalRow, ...] = ()
    histories: tuple[HistoryDraft, ...] = ()
    due: datetime | None = None
    ignored: bool = False  # 순서가 지난 이벤트라 버림
    # 조기 퇴실로 이어진 ZEP 퇴실 구간과 수업 종료 시각 (T61 ⑥)
    followed_exit: tuple[uuid.UUID, datetime] | None = None
    # 돌아와 끝난 휴식 구간 (카메라 ON으로 끝난 휴식·자동 휴식 퇴실 구간, 휴식 복귀 DM, T62 ③)
    returned: tuple[uuid.UUID, ...] = ()


@dataclass(kw_only=True)
class _Run:
    """한 번의 반영에서 쌓는 결과."""

    p: Presence
    schedule: DaySchedule
    break_row: IntervalRow | None
    exit_row: IntervalRow | None
    closed: int
    absent: int
    month_over: int
    recorded: set[HistoryType]
    flagged: set[uuid.UUID]
    followed: tuple[uuid.UUID, datetime] | None = None
    returned: list[uuid.UUID] = field(default_factory=list)
    rows: dict[uuid.UUID, IntervalRow] = field(default_factory=dict)
    histories: list[HistoryDraft] = field(default_factory=list)

    @classmethod
    def of(cls, presence: Presence, record: DayRecord, schedule: DaySchedule) -> "_Run":
        return cls(
            p=presence,
            schedule=schedule,
            break_row=record.break_row,
            exit_row=record.exit_row,
            closed=record.closed_break_minutes,
            absent=record.closed_absent_minutes,
            month_over=record.month_over_count,
            recorded=set(record.recorded),
            flagged=set(record.flagged_exits),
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
        return row

    @property
    def ready(self) -> datetime | None:
        """그날 준비 시각 (다른 날의 값이면 없음)."""
        r = self.p.ready_at
        return r if r is not None and business_date(r) == self.schedule.day else None

    def outcome(self, now: datetime, *, ignored: bool = False) -> Outcome:
        return Outcome(
            presence=self.p,
            breaks=tuple(self.rows.values()),
            histories=tuple(self.histories),
            due=None if ignored else _next_due(self, now),
            ignored=ignored,
            followed_exit=self.followed,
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
    """`now`까지의 시간 기준 처리 (1분 작업, AT-11)."""
    run = _Run.of(presence, record, schedule)
    _start_day(run)
    _advance(run, now)
    return run.outcome(now)


def close_now(
    presence: Presence, record: DayRecord, now: datetime, schedule: DaySchedule
) -> Outcome:
    """`now`까지 처리하고 진행 중 구간을 `now`에 닫는다 (하차·일시 감시 제외, T53 ⑥).

    다음 확인 시각은 없다. 현재 상태 행은 호출하는 쪽이 지운다.
    """
    run = _Run.of(presence, record, schedule)
    _start_day(run)
    _advance(run, now)
    _close(run, BreakKind.CAMERA_OFF, now, None)
    _close(run, BreakKind.ZEP_EXIT, now, None)
    return dataclasses.replace(run.outcome(now), due=None)


def open_since(presence: Presence, kind: BreakKind, schedule: DaySchedule) -> datetime | None:
    """그날 진행 중인 구간의 시작 시각 (저장소가 그 행을 찾을 때 쓴다)."""
    run = _Run.of(presence, DayRecord(), schedule)
    _start_day(run)
    return _since(run, kind)


# ---------------------------------------------------------------- 구간
def _since(run: _Run, kind: BreakKind) -> datetime | None:
    p, ready = run.p, run.ready
    if ready is None:
        return None
    if kind is BreakKind.CAMERA_OFF:
        if not p.online or p.camera_on or p.camera_at is None or p.away_since is not None:
            return None
        since = max(p.camera_at, ready)
    else:
        if p.away_since is None or p.away_since < ready:
            return None
        since = p.away_since
    return since if since < run.schedule.end else None


def _row(run: _Run, kind: BreakKind) -> IntervalRow | None:
    return run.break_row if kind is BreakKind.CAMERA_OFF else run.exit_row


def _set_row(run: _Run, kind: BreakKind, row: IntervalRow | None) -> None:
    if kind is BreakKind.CAMERA_OFF:
        run.break_row = row
    else:
        run.exit_row = row


def _start(run: _Run, kind: BreakKind) -> SlackRef | None:
    return run.p.camera_message if kind is BreakKind.CAMERA_OFF else run.p.away_message


def _progress(run: _Run, kind: BreakKind, now: datetime) -> None:
    """진행 중 구간: 수업 시간 안 시간이 생기면 행을 만들고,
    휴식이면 새로 넘은 제한을 히스토리로."""
    since = _since(run, kind)
    row = _row(run, kind)
    if since is None or (row is not None and row.ended_at is not None):
        return
    schedule = run.schedule
    counted = schedule.counted(since, now)
    changed = row is None
    if row is None:
        if counted <= ZERO:
            return
        row = IntervalRow(new_id(), kind, since, _start(run, kind))
    over = counted > schedule.break_limit
    if kind is BreakKind.CAMERA_OFF:
        if row.over_limit_seq is None and not row.warning_canceled and over:
            run.month_over += 1
            row = dataclasses.replace(row, over_limit_seq=run.month_over)
            run.add(
                HistoryDraft(
                    HistoryType.BREAK_OVER_LIMIT,
                    _crossed(schedule, since, ZERO, schedule.break_limit, now),
                    needs_check=True,
                    break_id=row.id,
                )
            )
            changed = True
        ready = run.ready
        already = timedelta(minutes=run.closed)
        if ready is not None and HistoryType.DAILY_BREAK_EXCEEDED not in run.recorded:
            limit = schedule.daily_break_allowance(ready)
            if already + counted > limit:
                run.add(
                    HistoryDraft(
                        HistoryType.DAILY_BREAK_EXCEEDED,
                        _crossed(schedule, since, already, limit, now),
                        needs_check=True,
                        break_id=row.id,
                    )
                )
    elif over and row.id not in run.flagged:
        run.flagged.add(row.id)
        run.add(
            HistoryDraft(
                HistoryType.EXIT_OVER_LIMIT,
                _crossed(schedule, since, ZERO, schedule.break_limit, now),
                needs_check=True,
                break_id=row.id,
            )
        )
    _low_participation(run, since, now, row.id)
    if changed or minutes(counted) != row.minutes:
        row = run.write(dataclasses.replace(row, minutes=minutes(counted)))
    _set_row(run, kind, row)


def _absent_before(run: _Run) -> timedelta | None:
    """미참여 시간 중 진행 중 구간 앞부분: 시작 ~ 준비 전 + 닫힌 구간 분. 준비 전이면 None."""
    ready = run.ready
    if ready is None:
        return None
    return run.schedule.counted(run.schedule.start, ready) + timedelta(minutes=run.absent)


def _low_participation(
    run: _Run, since: datetime | None, now: datetime, break_id: uuid.UUID | None
) -> None:
    """미참여 시간이 소정훈련시간의 절반보다 커지면 '훈련 참여 시간 절반 미만' (T61 ⑦).

    `since`는 진행 중 구간의 시작(없으면 지금까지 닫힌 값만 본다).
    """
    if HistoryType.LOW_PARTICIPATION in run.recorded:
        return
    already = _absent_before(run)
    if already is None:
        return
    schedule = run.schedule
    half = schedule.training_time / 2
    if since is None:
        if already > half:
            run.add(HistoryDraft(HistoryType.LOW_PARTICIPATION, now, needs_check=True))
        return
    if already + schedule.counted(since, now) > half:
        at = _crossed(schedule, since, already, half, now)
        run.add(
            HistoryDraft(HistoryType.LOW_PARTICIPATION, at, needs_check=True, break_id=break_id)
        )


def _crossed(
    schedule: DaySchedule, since: datetime, already: timedelta, limit: timedelta, now: datetime
) -> datetime:
    """제한에 닿은 시각 (못 구하면 지금)."""
    at = schedule.reach(since, already, limit)
    return at if at is not None and at <= now else now


def _close(
    run: _Run,
    kind: BreakKind,
    at: datetime,
    message: SlackRef | None,
    *,
    returned: bool = False,
) -> IntervalRow | None:
    """진행 중 구간을 `at`(종료 뒤면 종료 시각)에 닫고, 행이 있으면(수업 시간에 걸쳤으면) 그 행.

    `returned`: 재입실 + 카메라 ON으로 닫는 ZEP 퇴실 구간. 1회 제한 안이면 자동으로 휴식이다
    (T60 ⑦·T62 ①). ZEP 퇴실 구간을 닫으면 퇴실 상태(`away_since`)도 지운다.
    """
    since = _since(run, kind)
    if since is not None:
        until = min(at, run.schedule.end)
        _progress(run, kind, until)
    if kind is BreakKind.ZEP_EXIT:
        run.set(away_since=None, away_message=None)
    if since is None:
        return None
    row = _row(run, kind)
    if row is None or row.ended_at is not None:
        return None
    counted = run.schedule.counted(since, until)
    auto_break = kind is BreakKind.ZEP_EXIT and returned and counted <= run.schedule.break_limit
    row = run.write(
        dataclasses.replace(
            row,
            ended_at=until,
            end=message,
            minutes=minutes(counted),
            counted_as_break=row.counted_as_break or auto_break,
        )
    )
    _set_row(run, kind, row)
    run.absent += row.minutes
    if kind is BreakKind.CAMERA_OFF:
        run.closed += row.minutes
    elif auto_break:
        before = run.closed
        run.closed += row.minutes
        _daily_after(run, row, before)
    return row


def _daily_after(run: _Run, row: IntervalRow, before: int) -> None:
    """닫으며 휴식에 넣은 구간이 하루 총량을 넘겼으면 '하루 휴식 초과'."""
    ready = run.ready
    if ready is None or HistoryType.DAILY_BREAK_EXCEEDED in run.recorded or row.ended_at is None:
        return
    schedule = run.schedule
    limit = schedule.daily_break_allowance(ready)
    if timedelta(minutes=run.closed) <= limit:
        return
    at = schedule.reach(row.started_at, timedelta(minutes=before), limit)
    at = at if at is not None and at <= row.ended_at else row.ended_at
    run.add(HistoryDraft(HistoryType.DAILY_BREAK_EXCEEDED, at, needs_check=True, break_id=row.id))


# ---------------------------------------------------------------- 시간
def _start_day(run: _Run) -> None:
    """전날부터 접속해 카메라를 켠 채면 그날 0시를 준비 시각으로 본다."""
    p = run.p
    midnight = at_minute(run.schedule.day, 0)
    if p.away_since is not None and p.away_since < midnight:
        run.set(away_since=None, away_message=None)  # 지난날의 퇴실 구간은 그날 닫혔다
    if run.ready is None and p.online and p.camera_on and p.camera_at and p.camera_at < midnight:
        run.set(ready_at=midnight)
        run.add(HistoryDraft(HistoryType.READY, midnight, needs_check=False))


def _advance(run: _Run, now: datetime) -> None:
    until = min(now, run.schedule.end)
    _progress(run, BreakKind.CAMERA_OFF, until)
    _progress(run, BreakKind.ZEP_EXIT, until)
    if now >= run.schedule.end:
        _end_of_class(run)


def _end_of_class(run: _Run) -> None:
    """수업 종료: 진행 중 구간을 종료 시각으로 닫고 조기 퇴실을 본다."""
    p, end = run.p, run.schedule.end
    ready = run.ready
    if ready is None or ready >= end or (p.last_event_at is not None and p.last_event_at > end):
        return
    _close(run, BreakKind.CAMERA_OFF, end, None)
    closed_exit = _close(run, BreakKind.ZEP_EXIT, end, None)
    if closed_exit is not None:  # 나간 채이거나 재입실 뒤 카메라를 켜지 않음 (T62 ②)
        run.add(
            HistoryDraft(HistoryType.EARLY_EXIT, end, needs_check=True, break_id=closed_exit.id)
        )
        run.followed = (closed_exit.id, end)


def _next_due(run: _Run, now: datetime) -> datetime | None:
    """다음에 시간 기준 처리가 필요한 시각.

    카메라를 켠 채면 다음 날 0시(그날 준비 시각·'수강 준비 완료'를 남긴다)도 넣는다.
    """
    schedule = run.schedule
    p, ready = run.p, run.ready
    midnight = at_minute(schedule.day + timedelta(days=1), 0)
    overnight = [midnight] if p.online and p.camera_on and now < midnight else []
    if ready is None or now >= schedule.end:
        return min(overnight, default=None)
    candidates = [schedule.end, *overnight]
    since = _since(run, BreakKind.CAMERA_OFF)
    row = run.break_row
    if since is not None and (row is None or row.ended_at is None):
        if row is None:
            candidates.append(schedule.reach(since, ZERO, ZERO) or schedule.end)
        if row is None or row.over_limit_seq is None:
            candidates.append(schedule.reach(since, ZERO, schedule.break_limit) or schedule.end)
        if HistoryType.DAILY_BREAK_EXCEEDED not in run.recorded:
            limit = schedule.daily_break_allowance(ready)
            already = timedelta(minutes=run.closed)
            candidates.append(schedule.reach(since, already, limit) or schedule.end)
    since = _since(run, BreakKind.ZEP_EXIT)
    row = run.exit_row
    if since is not None and (row is None or row.ended_at is None):
        if row is None:
            candidates.append(schedule.reach(since, ZERO, ZERO) or schedule.end)
        if row is None or row.id not in run.flagged:
            candidates.append(schedule.reach(since, ZERO, schedule.break_limit) or schedule.end)
    absent = _absent_before(run)
    if absent is not None and HistoryType.LOW_PARTICIPATION not in run.recorded:
        ongoing = _since(run, BreakKind.CAMERA_OFF) or _since(run, BreakKind.ZEP_EXIT)
        if ongoing is not None:
            half = schedule.training_time / 2
            candidates.append(schedule.reach(ongoing, absent, half) or schedule.end)
    later = [c for c in candidates if c > now]
    return min(later, default=None)


# ---------------------------------------------------------------- 이벤트
def _in_watch(run: _Run, at: datetime) -> bool:
    return run.schedule.watch_start <= at <= run.schedule.checkout_deadline


def _enter(run: _Run, event: ZepEvent) -> None:
    at, was = event.at, run.p
    away = run.exit_row if was.away_since is not None else None
    if HistoryType.FIRST_ENTRY not in run.recorded:
        run.add(HistoryDraft(HistoryType.FIRST_ENTRY, at, needs_check=False, message=event.message))
    elif _in_watch(run, at):
        run.add(
            HistoryDraft(
                HistoryType.REENTRY,
                at,
                needs_check=False,
                break_id=away.id if away is not None else None,
                message=event.message,
            )
        )
    if not was.online:
        # 퇴실 구간은 카메라를 켤 때 끝난다 (T62 ①)
        run.set(online=True, online_at=at, online_message=event.message)
    elif not was.camera_on:
        return  # 접속한 채 다시 온 입장: 꺼진 카메라(진행 중 휴식)는 그대로
    run.set(camera_on=False, camera_at=at, camera_message=event.message)
    run.break_row = None  # 새 휴식 (행은 수업 시간이 생기면)


def _exit(run: _Run, event: ZepEvent) -> None:
    at = event.at
    _close(run, BreakKind.CAMERA_OFF, at, event.message)
    if _in_watch(run, at):
        kind = HistoryType.MID_EXIT if run.schedule.in_window(at) else HistoryType.EXIT
        run.add(HistoryDraft(kind, at, needs_check=False, message=event.message))
    if not run.p.online:
        return  # 이미 나가 있음: 퇴실 구간은 처음 나간 때부터
    if run.p.away_since is None:
        run.set(away_since=at, away_message=event.message)
        run.exit_row = None  # 새 퇴실 구간 (행은 수업 시간이 생기면)
    run.set(
        online=False,
        online_at=at,
        online_message=event.message,
        camera_on=False,
        camera_at=at,
        camera_message=event.message,
    )
    run.break_row = None


def _camera_on(run: _Run, event: ZepEvent) -> None:
    if not run.p.online:
        _enter(run, event)  # 입장 메시지를 놓쳤어도 접속은 했다
    at = event.at
    if run.p.camera_on:
        return
    rest = _close(run, BreakKind.CAMERA_OFF, at, event.message)
    if rest is not None and at <= run.schedule.end:
        run.returned.append(rest.id)
    if run.p.away_since is not None:  # 재입실 + 카메라 ON: 퇴실 구간 끝 (T62 ①)
        back = _close(run, BreakKind.ZEP_EXIT, at, event.message, returned=True)
        if back is not None and back.counted_as_break and at <= run.schedule.end:
            run.returned.append(back.id)
        run.exit_row = None
    run.set(camera_on=True, camera_at=at, camera_message=event.message)
    run.break_row = None
    if run.ready is None:
        run.set(ready_at=at)
        run.add(HistoryDraft(HistoryType.READY, at, needs_check=False, message=event.message))
        schedule = run.schedule
        if schedule.zep_late_from <= at < schedule.end:
            run.add(HistoryDraft(HistoryType.ZEP_LATE_ENTRY, at, needs_check=True))
        if at < schedule.end:
            _low_participation(run, None, at, None)


def _camera_off(run: _Run, event: ZepEvent) -> None:
    if not run.p.online:
        _enter(run, event)
    if run.p.camera_on:
        run.set(camera_on=False, camera_at=event.at, camera_message=event.message)
        run.break_row = None  # 새 휴식 (행은 수업 시간이 생기면)
