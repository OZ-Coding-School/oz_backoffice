"""출결 테스트용 대역."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime

from app.contexts.attendance.domain.delivery import (
    AlertJob,
    DmJob,
    SendOutcome,
    SummaryJob,
    UpdateJob,
)
from app.contexts.attendance.domain.student_dm import DmTrigger


class RecordingAlertKicker:
    """발송 작업 깨우기를 센다 (TaskiqAlertKicker 대신)."""

    def __init__(self) -> None:
        self.kicks = 0

    async def kick(self) -> None:
        self.kicks += 1


class RecordingDmQueue:
    """수강생 DM 큐에 넣은 트리거를 모은다 (같은 키는 한 번만, ON CONFLICT DO NOTHING처럼)."""

    def __init__(self) -> None:
        self.triggers: list[DmTrigger] = []

    async def enqueue_dms(
        self,
        cohort_id: uuid.UUID,
        student_id: uuid.UUID,
        triggers: Sequence[DmTrigger],
        *,
        revision: int,
        now: datetime,
    ) -> int:
        known = {t.key for t in self.triggers}
        fresh = [t for t in triggers if t.key not in known]
        self.triggers.extend(fresh)
        return len(fresh)


@dataclass
class FakeDeliveries:
    alerts: list[AlertJob] = field(default_factory=list)
    summaries: list[SummaryJob] = field(default_factory=list)
    summary_targets: list[tuple[uuid.UUID, date]] = field(default_factory=list)
    updates: list[UpdateJob] = field(default_factory=list)
    finished: list[tuple[str, SendOutcome, str | None, str | None]] = field(default_factory=list)
    update_results: list[tuple[str, str | None, datetime | None]] = field(default_factory=list)
    enqueued_for: list[date] = field(default_factory=list)
    requested: list[uuid.UUID] = field(default_factory=list)
    dms: list[DmJob] = field(default_factory=list)
    dm_triggers: list[DmTrigger] = field(default_factory=list)
    recorded: dict[str, tuple[str, str | None]] = field(default_factory=dict)  # 보낸 DM 문구
    predicted: dict[uuid.UUID, str] = field(default_factory=dict)  # 히스토리별 알린 예정 출결

    async def enqueue_alerts(self, day: date, now: datetime) -> int:
        self.enqueued_for.append(day)
        return len(self.alerts)

    async def enqueue_summaries(
        self, targets: Sequence[tuple[uuid.UUID, date]], now: datetime
    ) -> int:
        self.summary_targets.extend(targets)
        return len(targets)

    async def claim_summary(self, now: datetime) -> SummaryJob | None:
        return self.summaries.pop(0) if self.summaries else None

    async def expire_leases(self, now: datetime) -> int:
        return 0

    async def claim_alert(self, now: datetime) -> AlertJob | None:
        return self.alerts.pop(0) if self.alerts else None

    async def finish_alert(
        self,
        job: AlertJob | SummaryJob | DmJob,
        outcome: SendOutcome,
        *,
        channel_id: str | None,
        ts: str | None,
        now: datetime,
    ) -> None:
        self.finished.append((job.id, outcome, channel_id, ts))

    async def enqueue_dms(
        self,
        cohort_id: uuid.UUID,
        student_id: uuid.UUID,
        triggers: Sequence[DmTrigger],
        *,
        revision: int,
        now: datetime,
    ) -> int:
        self.dm_triggers.extend(triggers)
        return len(triggers)

    async def claim_dm(self, now: datetime) -> DmJob | None:
        return self.dms.pop(0) if self.dms else None

    async def record_dm(self, delivery_id: str, template: str, predicted: str | None) -> None:
        self.recorded[delivery_id] = (template, predicted)

    async def predicted_dms(self, history_ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, str]:
        return {h: self.predicted[h] for h in history_ids if h in self.predicted}

    async def request_updates(self, history_ids: Sequence[uuid.UUID], now: datetime) -> None:
        self.requested.extend(history_ids)

    async def claim_update(self, now: datetime) -> UpdateJob | None:
        return self.updates.pop(0) if self.updates else None

    async def finish_update(
        self, job: UpdateJob, *, error: str | None, retry_at: datetime | None
    ) -> None:
        self.update_results.append((job.id, error, retry_at))
