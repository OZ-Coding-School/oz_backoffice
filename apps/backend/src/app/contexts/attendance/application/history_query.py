"""출결 히스토리 조회 (decisions T53·T54 ④·T56, 계획 AT-12a).

목록은 기간·수강생·유형·확인 상태로 거르고 일이 생긴 시각 최신순, 커서는 마지막 항목 id다.
확인 상태별 건수(확인 대기·확인 완료·참고)를 함께 준다. 히스토리 처리(조치 없음·휴식으로 처리·
경고 취소)는 출결 재설계에서 없앴다(T82 ②, R-1). 확인 칸·유형은 R-2에서 다시 만든다.
"""

import uuid
from dataclasses import dataclass
from typing import Protocol

from app.contexts.attendance.application.roster import RosterStudent
from app.contexts.attendance.domain.history_check import CheckFilter, HistoryQuery, HistoryRecord
from app.contexts.attendance.domain.repositories import HistoryStore
from app.shared.errors import NotFoundError

MAX_LIMIT = 100


class HistoryDirectory(Protocol):
    """`app.composition.attendance_cohorts`가 구현한다."""

    async def roster(self, cohort_id: uuid.UUID) -> list[RosterStudent]: ...

    async def user_names(self, user_ids: set[uuid.UUID]) -> dict[uuid.UUID, str]: ...


@dataclass(frozen=True, slots=True)
class HistoryView:
    record: HistoryRecord
    student_name: str
    checked_by_name: str | None


@dataclass(frozen=True, slots=True)
class HistoryPage:
    items: list[HistoryView]
    counts: dict[CheckFilter, int]
    next_cursor: uuid.UUID | None


def _not_found() -> NotFoundError:
    return NotFoundError("히스토리를 찾을 수 없습니다.", code="attendance_history_not_found")


class HistoryQueryService:
    def __init__(self, *, histories: HistoryStore, directory: HistoryDirectory) -> None:
        self._histories = histories
        self._directory = directory

    async def page(self, cohort_id: uuid.UUID, query: HistoryQuery) -> HistoryPage:
        limit = max(1, min(query.limit, MAX_LIMIT))
        page = HistoryQuery(
            start=query.start,
            end=query.end,
            student_id=query.student_id,
            types=query.types,
            check=query.check,
            before=query.before,
            limit=limit + 1,
        )
        records = await self._histories.list_histories(cohort_id, page)
        counts = await self._histories.count_histories(cohort_id, query)
        more = len(records) > limit
        records = records[:limit]
        items = await self._views(cohort_id, records)
        return HistoryPage(items=items, counts=counts, next_cursor=records[-1].id if more else None)

    async def get(self, cohort_id: uuid.UUID, history_id: uuid.UUID) -> HistoryView:
        record = await self._histories.get_history(cohort_id, history_id)
        if record is None:
            raise _not_found()
        (view,) = await self._views(cohort_id, [record])
        return view

    async def _views(self, cohort_id: uuid.UUID, records: list[HistoryRecord]) -> list[HistoryView]:
        if not records:
            return []
        names = {s.student_id: s.name for s in await self._directory.roster(cohort_id)}
        checkers = {r.checked_by for r in records if r.checked_by is not None}
        users = await self._directory.user_names(checkers) if checkers else {}
        return [
            HistoryView(
                record=r,
                student_name=names.get(r.student_id, ""),
                checked_by_name=users.get(r.checked_by) if r.checked_by else None,
            )
            for r in records
        ]
