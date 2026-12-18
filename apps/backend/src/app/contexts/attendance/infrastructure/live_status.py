"""실시간 현황 조회 (계획 AT-14c). 기수 하나의 오늘 값을 묶어서 읽는다 (쿼리 수 고정)."""

import uuid
from collections import defaultdict
from datetime import date, datetime

from app.contexts.attendance.domain.enums import CheckStatus, HistoryType
from app.contexts.attendance.domain.hrd_sync import HrdDayValues
from app.contexts.attendance.domain.live_status import LiveDayData
from app.contexts.attendance.domain.state import IntervalRow
from app.contexts.attendance.infrastructure.models import (
    AttendanceBreakModel,
    AttendanceDayModel,
    AttendanceHistoryModel,
    AttendancePresenceModel,
)
from app.contexts.attendance.infrastructure.repositories import interval_of, presence_of


def _next_month(first: date) -> date:
    return date(first.year + first.month // 12, first.month % 12 + 1, 1)


class TortoiseLiveStatusStore:
    async def day_data(self, cohort_id: uuid.UUID, day: date) -> LiveDayData:
        presences = {
            row.student_id: presence_of(row)  # type: ignore[attr-defined]
            for row in await AttendancePresenceModel.filter(cohort_id=cohort_id)
        }

        first_entry: dict[uuid.UUID, datetime] = {}
        ready: dict[uuid.UUID, datetime] = {}
        for sid, kind, at in await AttendanceHistoryModel.filter(
            cohort_id=cohort_id,
            attend_date=day,
            type__in=[HistoryType.FIRST_ENTRY, HistoryType.READY],
        ).values_list("student_id", "type", "occurred_at"):
            target = first_entry if kind == HistoryType.FIRST_ENTRY else ready
            if sid not in target or at < target[sid]:
                target[sid] = at

        pending_today: dict[uuid.UUID, int] = defaultdict(int)
        pending_past: dict[uuid.UUID, int] = defaultdict(int)
        for sid, attend_date in await AttendanceHistoryModel.filter(
            cohort_id=cohort_id, check_status=CheckStatus.PENDING
        ).values_list("student_id", "attend_date"):
            if attend_date == day:
                pending_today[sid] += 1
            else:
                pending_past[sid] += 1

        first = day.replace(day=1)
        day_breaks: dict[uuid.UUID, list[IntervalRow]] = defaultdict(list)
        month_breaks: dict[uuid.UUID, list[IntervalRow]] = defaultdict(list)
        for row in await AttendanceBreakModel.filter(
            cohort_id=cohort_id, attend_date__gte=first, attend_date__lt=_next_month(first)
        ).order_by("started_at"):
            sid = row.student_id  # type: ignore[attr-defined]
            interval = interval_of(row)
            if row.attend_date == day:
                day_breaks[sid].append(interval)
            if row.attend_date <= day and row.over_limit_seq is not None:
                month_breaks[sid].append(interval)

        hrd: dict[uuid.UUID, HrdDayValues] = {}
        fetched: list[datetime] = []
        for day_row in await AttendanceDayModel.filter(cohort_id=cohort_id, attend_date=day):
            hrd[day_row.student_id] = HrdDayValues(  # type: ignore[attr-defined]
                entry_minute=day_row.hrd_entry_minute,
                exit_minute=day_row.hrd_exit_minute,
                status_code=day_row.hrd_status_code,
                status_name=day_row.hrd_status_name,
            )
            if day_row.hrd_fetched_at is not None:
                fetched.append(day_row.hrd_fetched_at)

        events = [p.last_event_at for p in presences.values() if p.last_event_at is not None]
        return LiveDayData(
            presences=presences,
            first_entry_at=first_entry,
            ready_at=ready,
            breaks=dict(day_breaks),
            month_warning_breaks=dict(month_breaks),
            pending_today=dict(pending_today),
            pending_past=dict(pending_past),
            hrd=hrd,
            hrd_fetched_at=max(fetched, default=None),
            last_zep_event_at=max(events, default=None),
        )
