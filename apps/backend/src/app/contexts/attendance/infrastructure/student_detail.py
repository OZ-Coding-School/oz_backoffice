"""수강생 출결 상세 조회 (계획 AT-14d). 수강생 한 명의 월·하루 값을 묶어서 읽는다 (쿼리 수 고정)."""

import uuid
from collections import defaultdict
from datetime import date, datetime

from app.contexts.attendance.domain.correction import CorrectionStatus
from app.contexts.attendance.domain.enums import CheckStatus, HistoryType
from app.contexts.attendance.domain.hrd_sync import HrdDayValues
from app.contexts.attendance.domain.state import IntervalRow
from app.contexts.attendance.domain.student_detail import DayRecords, HistoryRef, MonthRecords
from app.contexts.attendance.infrastructure.models import (
    AttendanceBreakModel,
    AttendanceCorrectionModel,
    AttendanceDayModel,
    AttendanceHistoryModel,
)
from app.contexts.attendance.infrastructure.repositories import interval_of


def _hrd(row: AttendanceDayModel) -> HrdDayValues:
    return HrdDayValues(
        entry_minute=row.hrd_entry_minute,
        exit_minute=row.hrd_exit_minute,
        status_code=row.hrd_status_code,
        status_name=row.hrd_status_name,
    )


class TortoiseStudentAttendanceStore:
    async def month(
        self, cohort_id: uuid.UUID, student_id: uuid.UUID, first: date, end: date
    ) -> MonthRecords:
        """[first, end) 날짜의 값과 날짜 무관 확인 대기 수."""
        scope = {"cohort_id": cohort_id, "student_id": student_id}
        in_month = {"attend_date__gte": first, "attend_date__lt": end}

        hrd = {r.attend_date: _hrd(r) for r in await AttendanceDayModel.filter(**scope, **in_month)}

        pending: dict[date, int] = defaultdict(int)
        pending_total = 0
        for (attend_date,) in await AttendanceHistoryModel.filter(
            **scope, check_status=CheckStatus.PENDING
        ).values_list("attend_date"):
            pending_total += 1
            if first <= attend_date < end:
                pending[attend_date] += 1

        ready: dict[date, datetime] = {}
        for attend_date, at in await AttendanceHistoryModel.filter(
            **scope, **in_month, type=HistoryType.READY
        ).values_list("attend_date", "occurred_at"):
            if attend_date not in ready or at < ready[attend_date]:
                ready[attend_date] = at

        breaks: dict[date, list[IntervalRow]] = defaultdict(list)
        for row in await AttendanceBreakModel.filter(**scope, **in_month).order_by("started_at"):
            breaks[row.attend_date].append(interval_of(row))

        corrections: dict[date, list[CorrectionStatus]] = defaultdict(list)
        for attend_date, status in await AttendanceCorrectionModel.filter(
            **scope, **in_month
        ).values_list("attend_date", "status"):
            corrections[attend_date].append(CorrectionStatus(status))

        return MonthRecords(
            hrd=hrd,
            pending=dict(pending),
            pending_total=pending_total,
            ready_at=ready,
            breaks=dict(breaks),
            corrections=dict(corrections),
        )

    async def warnings(
        self, cohort_id: uuid.UUID, student_id: uuid.UUID, first: date, end: date
    ) -> int:
        """[first, end)의 휴식 경고 수 (취소 제외)."""
        return await AttendanceBreakModel.filter(
            cohort_id=cohort_id,
            student_id=student_id,
            attend_date__gte=first,
            attend_date__lt=end,
            over_limit_seq__isnull=False,
            warning_canceled=False,
        ).count()

    async def day(self, cohort_id: uuid.UUID, student_id: uuid.UUID, day: date) -> DayRecords:
        scope = {"cohort_id": cohort_id, "student_id": student_id, "attend_date": day}
        row = await AttendanceDayModel.filter(**scope).first()
        histories = [
            HistoryRef(id=h_id, type=HistoryType(kind), occurred_at=at, break_id=break_id)
            for h_id, kind, at, break_id in await AttendanceHistoryModel.filter(**scope)
            .order_by("occurred_at", "id")
            .values_list("id", "type", "occurred_at", "attendance_break_id")
        ]
        breaks = [
            interval_of(r)
            for r in await AttendanceBreakModel.filter(**scope).order_by("started_at")
        ]
        return DayRecords(
            hrd=_hrd(row) if row else None,
            hrd_fetched_at=row.hrd_fetched_at if row else None,
            histories=histories,
            breaks=breaks,
        )
