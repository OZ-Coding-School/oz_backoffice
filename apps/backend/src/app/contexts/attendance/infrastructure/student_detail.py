"""수강생 출결 상세 조회 (계획 AT-14d). 수강생 한 명의 월·하루 값을 묶어서 읽는다 (쿼리 수 고정)."""

import uuid
from collections import defaultdict
from datetime import date, datetime

from tortoise import connections

from app.contexts.attendance.domain.enums import DmKind, HistoryType, WarningDecision
from app.contexts.attendance.domain.hrd_sync import HrdDayValues
from app.contexts.attendance.domain.state import IntervalRow
from app.contexts.attendance.domain.student_detail import DayRecords, HistoryRef, MonthRecords
from app.contexts.attendance.infrastructure.day_notes import TortoiseDayNoteStore
from app.contexts.attendance.infrastructure.models import (
    AttendanceBreakModel,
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


# 휴식의 '1회 휴식 제한 초과' 히스토리로 보낸 수강생 DM이 보내진 시각 (상태 이력의 SENT, T93)
_OVER_LIMIT_DM_SENT = """
SELECT h.attendance_break_id AS break_id, MIN(t->>'at') AS sent_at
FROM attendance_deliveries d
JOIN attendance_histories h ON h.id = d.history_id
CROSS JOIN LATERAL jsonb_array_elements(d.transitions) t
WHERE d.history_id = ANY($1::uuid[]) AND d.kind = 'STUDENT_DM'
  AND d.message->>'notice' = $2 AND d.status = 'SENT' AND t->>'status' = 'SENT'
  AND h.attendance_break_id IS NOT NULL
GROUP BY h.attendance_break_id
"""


class TortoiseStudentAttendanceStore:
    async def month(
        self, cohort_id: uuid.UUID, student_id: uuid.UUID, first: date, end: date
    ) -> MonthRecords:
        """[first, end) 날짜의 값과 날짜 무관 경고 결정 대기 수."""
        scope = {"cohort_id": cohort_id, "student_id": student_id}
        in_month = {"attend_date__gte": first, "attend_date__lt": end}

        hrd = {r.attend_date: _hrd(r) for r in await AttendanceDayModel.filter(**scope, **in_month)}

        pending: dict[date, int] = defaultdict(int)
        pending_total = 0
        for (attend_date,) in await AttendanceBreakModel.filter(
            **scope, warning_decision=WarningDecision.PENDING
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

        return MonthRecords(
            hrd=hrd,
            pending=dict(pending),
            pending_total=pending_total,
            ready_at=ready,
            breaks=dict(breaks),
            note_counts=await TortoiseDayNoteStore().counts(cohort_id, student_id, first, end),
        )

    async def hrd_days(
        self, cohort_id: uuid.UUID, student_id: uuid.UUID, first: date, end: date
    ) -> dict[date, HrdDayValues]:
        """[first, end) 날짜의 HRD 값만 (수강생 내 출결현황, V23)."""
        return {
            r.attend_date: _hrd(r)
            for r in await AttendanceDayModel.filter(
                cohort_id=cohort_id,
                student_id=student_id,
                attend_date__gte=first,
                attend_date__lt=end,
            )
        }

    async def warnings(
        self, cohort_id: uuid.UUID, student_id: uuid.UUID, first: date, end: date
    ) -> int:
        """[first, end)의 휴식 경고 수 (경고 처리한 1회 초과)."""
        return await AttendanceBreakModel.filter(
            cohort_id=cohort_id,
            student_id=student_id,
            attend_date__gte=first,
            attend_date__lt=end,
            warning_decision=WarningDecision.WARNED,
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
        first = day.replace(day=1)
        end = date(first.year + first.month // 12, first.month % 12 + 1, 1)
        month_warned = [
            (break_id, at)
            for break_id, at in await AttendanceBreakModel.filter(
                cohort_id=cohort_id,
                student_id=student_id,
                attend_date__gte=first,
                attend_date__lt=end,
                warning_decision=WarningDecision.WARNED,
                decided_at__isnull=False,
            ).values_list("id", "decided_at")
        ]
        over_limit = [h.id for h in histories if h.type is HistoryType.BREAK_OVER_LIMIT]
        dm_sent: dict[uuid.UUID, datetime] = {}
        if over_limit:
            for r in await connections.get("default").execute_query_dict(
                _OVER_LIMIT_DM_SENT, [over_limit, DmKind.BREAK_OVER_LIMIT.value]
            ):
                dm_sent[r["break_id"]] = datetime.fromisoformat(r["sent_at"])
        return DayRecords(
            hrd=_hrd(row) if row else None,
            hrd_fetched_at=row.hrd_fetched_at if row else None,
            histories=histories,
            breaks=breaks,
            notes=await TortoiseDayNoteStore().of_day(cohort_id, student_id, day),
            month_warned=month_warned,
            over_limit_dm_sent_at=dm_sent,
        )
