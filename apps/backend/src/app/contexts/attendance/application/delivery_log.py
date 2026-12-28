"""출결 발송 이력 조회·확인 처리 (FA-6, decisions T97).

- 목록은 탭(Slack 알림·수강생 DM)·상태 필터·검색어(수강생 이름 + 보낸 문구)로 거른다.
  건수는 검색어만 따른다(상태 필터는 무시).
- 사람 칸: 수강생별 발송은 그 수강생, 하루 단위 요약은 요약에 든 수강생(예전 행은 모름).
- 확인 처리: [전달됨]은 전송 완료로, [다시 보내기]는 전송 대기로 돌려 발송 작업을 바로 깨운다
  (최대 3번, 그날이 지난 건도 보낸다). `audit_logs`(target_type `attendance_delivery`,
  발송 id는 값에)에 남긴다.
"""

import uuid
from dataclasses import dataclass
from typing import Protocol

from app.contexts.attendance.application.alert_sender import AlertKicker
from app.contexts.attendance.application.roster import RosterStudent
from app.contexts.attendance.application.settings_service import AlertStaffMember
from app.contexts.attendance.domain.delivery_log import (
    DeliveryCounts,
    DeliveryLogEntry,
    DeliveryLogQuery,
    DeliveryTab,
    ReviewAction,
    check_review,
    encode_cursor,
)
from app.contexts.attendance.domain.repositories import DeliveryLog
from app.contexts.audit.application.recorder import AuditRecorder
from app.core.clock import Clock
from app.core.uow import UnitOfWork
from app.shared.errors import ConflictError, NotFoundError

MAX_LIMIT = 100
TARGET_TYPE = "attendance_delivery"


class DeliveryLogDirectory(Protocol):
    """`app.composition.attendance_cohorts`가 구현한다."""

    async def roster(self, cohort_id: uuid.UUID) -> list[RosterStudent]: ...

    async def staff_member(self, user_id: uuid.UUID) -> AlertStaffMember | None: ...


@dataclass(frozen=True, slots=True)
class DeliveryView:
    entry: DeliveryLogEntry
    people: list[str] | None  # 사람 칸 이름 (요약의 예전 행은 None)
    reviewed_by_name: str | None = None


@dataclass(frozen=True, slots=True)
class DeliveryPage:
    items: list[DeliveryView]
    counts: DeliveryCounts
    tab_counts: dict[DeliveryTab, int]
    next_cursor: str | None


def _not_found() -> NotFoundError:
    return NotFoundError("발송을 찾을 수 없습니다.", code="attendance_delivery_not_found")


class DeliveryLogService:
    def __init__(
        self,
        *,
        log: DeliveryLog,
        directory: DeliveryLogDirectory,
        audit: AuditRecorder,
        kicker: AlertKicker | None,
        clock: Clock,
        uow: UnitOfWork,
    ) -> None:
        self._log = log
        self._directory = directory
        self._audit = audit
        self._kicker = kicker
        self._clock = clock
        self._uow = uow

    async def page(
        self, cohort_id: uuid.UUID, query: DeliveryLogQuery, *, search: str | None = None
    ) -> DeliveryPage:
        names = await self._names(cohort_id)
        text = (search or "").strip() or None
        limit = max(1, min(query.limit, MAX_LIMIT))
        query = DeliveryLogQuery(
            tab=query.tab,
            filter=query.filter,
            text=text,
            student_ids=(
                tuple(sid for sid, name in names.items() if text.casefold() in name.casefold())
                if text
                else ()
            ),
            before=query.before,
            limit=limit + 1,
        )
        entries = await self._log.list(cohort_id, query)
        more = len(entries) > limit
        entries = entries[:limit]
        counts, tabs = await self._log.counts(cohort_id, query)
        return DeliveryPage(
            items=[DeliveryView(entry=e, people=_people(e, names)) for e in entries],
            counts=counts,
            tab_counts=tabs,
            next_cursor=encode_cursor(entries[-1]) if more and entries else None,
        )

    async def get(self, cohort_id: uuid.UUID, delivery_id: str) -> DeliveryView:
        entry = await self._log.get(cohort_id, delivery_id)
        if entry is None:
            raise _not_found()
        return await self._view(entry)

    async def review(
        self,
        cohort_id: uuid.UUID,
        delivery_id: str,
        action: ReviewAction,
        *,
        actor_id: uuid.UUID,
    ) -> DeliveryView:
        now = self._clock.now()
        async with self._uow:
            entry = await self._log.get(cohort_id, delivery_id)
            if entry is None:
                raise _not_found()
            check_review(entry, action)
            changed = await self._log.review(
                cohort_id, delivery_id, action, actor_id=actor_id, now=now
            )
            if not changed:
                raise ConflictError(
                    "그사이 발송 상태가 바뀌었습니다. 다시 확인해 주세요.",
                    code="attendance_delivery_not_reviewable",
                )
            await self._audit.record(
                actor_user_id=actor_id,
                action=f"attendance.delivery.{action.value.lower()}",
                target_type=TARGET_TYPE,
                target_id=None,  # 발송 id는 uuid가 아니라 해시다
                before={
                    "delivery_id": delivery_id,
                    "status": entry.status.value,
                    "manual_retries": entry.manual_retries,
                },
                after={"delivery_id": delivery_id, "action": action.value},
            )
            kicker = self._kicker
            if action is ReviewAction.RESEND and kicker is not None:
                self._uow.on_commit(kicker.kick)
        return await self.get(cohort_id, delivery_id)

    async def _names(self, cohort_id: uuid.UUID) -> dict[uuid.UUID, str]:
        return {s.student_id: s.name for s in await self._directory.roster(cohort_id)}

    async def _view(self, entry: DeliveryLogEntry) -> DeliveryView:
        names = await self._names(entry.cohort_id)
        reviewer = None
        if entry.reviewed_by_id is not None:
            member = await self._directory.staff_member(entry.reviewed_by_id)
            reviewer = member.name if member is not None else None
        return DeliveryView(entry=entry, people=_people(entry, names), reviewed_by_name=reviewer)


def _people(entry: DeliveryLogEntry, names: dict[uuid.UUID, str]) -> list[str] | None:
    if entry.student_id is not None:
        return [names.get(entry.student_id, "(이름 없음)")]
    if entry.student_ids is None:
        return None
    return sorted(names.get(sid, "(이름 없음)") for sid in entry.student_ids)
