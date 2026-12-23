"""실시간 현황 조회 (계획 AT-14c). 기수 하나의 오늘 값을 묶어서 읽는다 (쿼리 수 고정)."""

import uuid
from collections import defaultdict
from datetime import date, datetime

from tortoise import connections
from tortoise.expressions import Q

from app.contexts.attendance.domain.enums import HistoryType, WarningDecision
from app.contexts.attendance.domain.hrd_sync import HrdDayValues
from app.contexts.attendance.domain.live_status import LiveDayData
from app.contexts.attendance.domain.state import IntervalRow
from app.contexts.attendance.infrastructure.models import (
    AttendanceBreakModel,
    AttendanceDayModel,
    AttendanceHistoryModel,
    AttendancePresenceModel,
)
from app.contexts.attendance.infrastructure.outing import outing_breaks_sql
from app.contexts.attendance.infrastructure.repositories import interval_of, presence_of


def _next_month(first: date) -> date:
    return date(first.year + first.month // 12, first.month % 12 + 1, 1)


_OUTING_STUDENTS = """
SELECT DISTINCT o.student_id FROM __OUTING__ o
WHERE o.cohort_id = $1 AND o.attend_date = $2 AND o.month_n >= 2
""".replace("__OUTING__", outing_breaks_sql("$2"))


class TortoiseLiveStatusStore:
    async def day_data(
        self, cohort_id: uuid.UUID, day: date, previous_day: date | None = None
    ) -> LiveDayData:
        """오늘 값. `previous_day`(직전 감시일)의 미퇴실도 함께 읽는다 (T90 ⑧)."""
        presences = {
            row.student_id: presence_of(row)  # type: ignore[attr-defined]
            for row in await AttendancePresenceModel.filter(cohort_id=cohort_id)
        }

        first_entry: dict[uuid.UUID, datetime] = {}
        ready: dict[uuid.UUID, datetime] = {}
        for sid, kind, at in await AttendanceHistoryModel.filter(
            cohort_id=cohort_id,
            attend_date=day,
            type__in=[HistoryType.ZEP_ENTERED, HistoryType.READY],
        ).values_list("student_id", "type", "occurred_at"):
            target = first_entry if kind == HistoryType.ZEP_ENTERED else ready
            if sid not in target or at < target[sid]:
                target[sid] = at

        first = day.replace(day=1)
        day_breaks: dict[uuid.UUID, list[IntervalRow]] = defaultdict(list)
        month_breaks: dict[uuid.UUID, list[IntervalRow]] = defaultdict(list)
        # 경고 결정 대기 (1회 초과, 오늘 / 지난 날)
        pending_today: dict[uuid.UUID, int] = defaultdict(int)
        pending_past: dict[uuid.UUID, int] = defaultdict(int)
        for row in await AttendanceBreakModel.filter(
            cohort_id=cohort_id, attend_date__gte=first, attend_date__lt=_next_month(first)
        ).order_by("started_at"):
            sid = row.student_id  # type: ignore[attr-defined]
            interval = interval_of(row)
            if row.attend_date == day:
                day_breaks[sid].append(interval)
            if row.attend_date <= day and row.warning_decision is not None:
                month_breaks[sid].append(interval)
                if row.warning_decision == WarningDecision.PENDING:
                    counts = pending_today if row.attend_date == day else pending_past
                    counts[sid] += 1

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

        outing: set[uuid.UUID] = set()
        absence: set[uuid.UUID] = set()
        no_checkout: set[uuid.UUID] = set()
        targets = Q(attend_date=day, type=HistoryType.ABSENCE_TARGET)
        if previous_day is not None:
            targets |= Q(attend_date=previous_day, type=HistoryType.NO_CHECKOUT)
        for sid, kind in await AttendanceHistoryModel.filter(
            targets, cohort_id=cohort_id
        ).values_list("student_id", "type"):
            {
                HistoryType.ABSENCE_TARGET: absence,
                HistoryType.NO_CHECKOUT: no_checkout,
            }[HistoryType(kind)].add(sid)
        # 외출 처리 대상: 그날 경고 처리가 그달 2번째 이상 경고인 수강생 (T94 ④)
        rows = await connections.get("default").execute_query_dict(
            _OUTING_STUDENTS, [cohort_id, day]
        )
        outing.update(r["student_id"] for r in rows)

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
            outing_target=frozenset(outing),
            absence_target=frozenset(absence),
            no_checkout=frozenset(no_checkout),
        )
