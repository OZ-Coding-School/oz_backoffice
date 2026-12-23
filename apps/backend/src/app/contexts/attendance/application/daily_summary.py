"""종료 요약 넣기 (재설계 문서 19번, decisions T89, 계획 R-4).

1분 작업 뒤에 돈다. 진행 중 기수의 감시일마다 정규 일정 종료 1분 뒤부터 30분 안에 그날 종료 요약을
발송 큐에 한 번 넣는다(발송 id가 기수 × 날짜라 여러 번 불러도 하나). Slack 알림이나 종료 요약을
끈 기수는 넣지 않는다. 문구는 보낼 때 그 시점 값으로 만든다(`AlertSender`).
미퇴실 공유는 HRD 5분 조회의 하루 마감이 넣는다(`HrdAttendanceSyncService`).
"""

import uuid
from datetime import date
from typing import Protocol

from app.contexts.attendance.domain.delivery import SEND_WINDOW
from app.contexts.attendance.domain.repositories import (
    AttendanceSettingsRepository,
    SummaryQueue,
)
from app.contexts.attendance.domain.schedule import DaySchedule, is_monitoring_day
from app.contexts.attendance.domain.summaries import END_SUMMARY_DELAY
from app.core.clock import Clock
from app.core.uow import UnitOfWork
from app.shared.time import business_date


class SummaryDirectory(Protocol):
    """`app.composition.attendance_cohorts`가 구현한다."""

    async def ongoing_cohort_ids(self) -> list[uuid.UUID]: ...

    async def public_holidays(self, start: date, end: date) -> set[date]: ...


class EndSummaryScheduler:
    def __init__(
        self,
        *,
        settings: AttendanceSettingsRepository,
        directory: SummaryDirectory,
        queue: SummaryQueue,
        clock: Clock,
        uow: UnitOfWork,
    ) -> None:
        self._settings = settings
        self._directory = directory
        self._queue = queue
        self._clock = clock
        self._uow = uow

    async def run(self) -> int:
        """새로 넣은 종료 요약 수."""
        now = self._clock.now()
        today = business_date(now)
        holidays: set[date] | None = None
        added = 0
        for cohort_id in await self._directory.ongoing_cohort_ids():
            settings = await self._settings.get_by_cohort(cohort_id)
            if settings is None or not settings.slack_alerts_enabled:
                continue
            due_at = DaySchedule.of(settings, today).end + END_SUMMARY_DELAY
            if not due_at <= now < due_at + SEND_WINDOW:
                continue
            if holidays is None:
                holidays = await self._directory.public_holidays(today, today)
            if not is_monitoring_day(settings, today, holidays):
                continue
            async with self._uow:
                if await self._queue.enqueue_end_summary(
                    cohort_id, today, due_at=due_at, until=due_at + SEND_WINDOW, now=now
                ):
                    added += 1
        return added
