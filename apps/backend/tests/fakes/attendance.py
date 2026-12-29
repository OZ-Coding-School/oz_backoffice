"""출결 테스트용 대역."""

import uuid
from collections.abc import Collection, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime

from app.contexts.attendance.domain.delivery import (
    AlertJob,
    DmJob,
    SendJob,
    SendOutcome,
    UpdateJob,
)
from app.contexts.attendance.domain.enums import ONCE_PER_DAY, HistoryType
from app.contexts.attendance.domain.history_record import SlackContent
from app.contexts.attendance.domain.schedule import DaySchedule
from app.contexts.attendance.domain.state import (
    DayRecord,
    DayTotals,
    HistoryDraft,
    IntervalRow,
    Presence,
    break_calc,
)


@dataclass
class FakeVacationDays:
    """승인된 휴가 날 (수강생, 날짜) (VA-3c-1)."""

    days: set[tuple[uuid.UUID, date]] = field(default_factory=set)
    asked: list[date] = field(default_factory=list)

    async def on_vacation(self, student_ids: Collection[uuid.UUID], day: date) -> set[uuid.UUID]:
        self.asked.append(day)
        return {sid for sid in student_ids if (sid, day) in self.days}


class RecordingAlertKicker:
    """발송 작업 깨우기를 센다 (TaskiqAlertKicker 대신)."""

    def __init__(self) -> None:
        self.kicks = 0

    async def kick(self) -> None:
        self.kicks += 1


@dataclass
class FakeDeliveries:
    alerts: list[AlertJob] = field(default_factory=list)
    dms: list[DmJob] = field(default_factory=list)
    dm_contents: list[tuple[str, str]] = field(default_factory=list)
    slack_contents: list[tuple[str, SlackContent]] = field(default_factory=list)
    dms_enqueued_for: list[date] = field(default_factory=list)
    updates: list[UpdateJob] = field(default_factory=list)
    finished: list[tuple[str, SendOutcome, str | None, str | None]] = field(default_factory=list)
    update_results: list[tuple[str, str | None, datetime | None]] = field(default_factory=list)
    enqueued_for: list[date] = field(default_factory=list)
    requested: list[uuid.UUID] = field(default_factory=list)
    student_ids: dict[str, list[uuid.UUID]] = field(default_factory=dict)

    async def enqueue_alerts(self, day: date, now: datetime) -> int:
        self.enqueued_for.append(day)
        return len(self.alerts)

    async def enqueue_dms(self, day: date, now: datetime) -> int:
        self.dms_enqueued_for.append(day)
        return len(self.dms)

    async def claim_dm(self, now: datetime) -> DmJob | None:
        return self.dms.pop(0) if self.dms else None

    async def record_dm(self, job: DmJob, content: str) -> None:
        self.dm_contents.append((job.id, content))

    async def expire_leases(self, now: datetime) -> int:
        return 0

    async def claim_alert(self, now: datetime) -> AlertJob | None:
        return self.alerts.pop(0) if self.alerts else None

    async def finish_alert(
        self,
        job: SendJob,
        outcome: SendOutcome,
        *,
        channel_id: str | None,
        ts: str | None,
        now: datetime,
        content: SlackContent | None = None,
        student_ids: Sequence[uuid.UUID] | None = None,
    ) -> None:
        self.finished.append((job.id, outcome, channel_id, ts))
        if content is not None:
            self.slack_contents.append((job.id, content))
        if student_ids is not None:
            self.student_ids[job.id] = list(student_ids)

    async def request_updates(self, history_ids: Sequence[uuid.UUID], now: datetime) -> None:
        self.requested.extend(history_ids)

    async def claim_update(self, now: datetime) -> UpdateJob | None:
        return self.updates.pop(0) if self.updates else None

    async def finish_update(
        self,
        job: UpdateJob,
        *,
        error: str | None,
        retry_at: datetime | None,
        content: SlackContent | None = None,
    ) -> None:
        self.update_results.append((job.id, error, retry_at))
        if content is not None:
            self.slack_contents.append((job.id, content))


@dataclass
class ZepStore:
    """DB처럼 현재 상태·휴식·히스토리·일자 누계를 둔다 (히스토리는 하루 한 번 유일 제약처럼 거름).

    `qr_entry`는 (수강생, 날짜)별 HRD 입실 QR 시각.
    """

    presences: dict[uuid.UUID, tuple[uuid.UUID, Presence]] = field(default_factory=dict)
    rows: dict[uuid.UUID, tuple[date, IntervalRow]] = field(default_factory=dict)
    histories: list[tuple[date, HistoryDraft]] = field(default_factory=list)
    totals: dict[tuple[uuid.UUID, date], DayTotals] = field(default_factory=dict)
    qr_entry: dict[tuple[uuid.UUID, date], datetime] = field(default_factory=dict)

    async def presence(self, student_id: uuid.UUID) -> Presence | None:
        found = self.presences.get(student_id)
        return found[1] if found else None

    async def presence_owners(self) -> list[tuple[uuid.UUID, uuid.UUID]]:
        return [(cohort, student) for student, (cohort, _) in self.presences.items()]

    async def day_record(
        self, student_id: uuid.UUID, schedule: DaySchedule, *, linked: bool, monitoring: bool
    ) -> DayRecord:
        day = schedule.day
        rows = [r for d, r in self.rows.values() if d == day]
        return DayRecord(
            calc=break_calc(
                schedule,
                monitoring=monitoring,
                linked=linked,
                qr_entry=self.qr_entry.get((student_id, day)),
            ),
            open_row=next((r for r in rows if r.ended_at is None), None),
            closed_minutes=sum(r.minutes for r in rows if r.ended_at is not None),
            recorded=frozenset(self.types(day)) & ONCE_PER_DAY,
        )

    async def save_zep(
        self,
        cohort_id: uuid.UUID,
        student_id: uuid.UUID,
        day: date,
        *,
        presence: Presence | None,
        breaks: Sequence[IntervalRow],
        histories: Sequence[HistoryDraft],
        totals: DayTotals | None = None,
    ) -> set[uuid.UUID]:
        if presence is None:
            self.presences.pop(student_id, None)
        else:
            self.presences[student_id] = (cohort_id, presence)
        for b in breaks:
            self.rows[b.id] = (day, b)
        if totals is not None:
            self.totals[(student_id, day)] = totals
        inserted: set[uuid.UUID] = set()
        for h in histories:
            if h.type in ONCE_PER_DAY and h.type in self.types(day):
                continue
            self.histories.append((day, h))
            inserted.add(h.id)
        return inserted

    def types(self, day: date) -> list[HistoryType]:
        return [h.type for d, h in self.histories if d == day]

    def of(self, day: date, t: HistoryType) -> HistoryDraft:
        (found,) = [h for d, h in self.histories if d == day and h.type is t]
        return found

    def intervals(self) -> list[IntervalRow]:
        return sorted((r for _, r in self.rows.values()), key=lambda r: r.started_at)
