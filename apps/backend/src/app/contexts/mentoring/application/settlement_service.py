"""멘토링 정산 집계·조회·마감 (decisions M16·M29·M30·A55·A120, P14-1).

- 운영진이 기수·월을 골라 수동으로 집계한다. 멘토마다 DRAFT 정산서를 만들거나 새로 계산한다.
- 대상: 그 기수에서 **그 달(KST)에 시작했고** 기록(완료·노쇼)이 끝난 세션 중 다른 정산에 들어가지
  않은 것(A120: 세션 시작 월 기준). 마감 뒤 늦게 기록된 세션은 그 달 정산을 다시 열어 넣는다.
- 명세: 세션 시작일에 유효한 기수 배정의 **근거 계약**에서 정산 기준·단가·노쇼 금액을 읽어
  스냅샷한다(A110). 마감되지 않은 정산은 다시 집계할 때 그때의 계약 값(변경 계약 반영)을 쓴다.
  배정이나 계약 조건을 못 찾은 세션은 건너뛰고 알린다.
- 마감: 기록 미제출 세션이 있으면 목록을 돌려주고, 확인(confirm)하면 마감한다. 마감한 정산은 다시
  집계하지 않는다. 여러 정산서를 고르면 미제출을 모아 한 번 경고하고 한 트랜잭션으로 마감한다(A121).
- 다시 열기(A121): 사유(300자)를 받아 감사 로그에 남기고 DRAFT로 되돌린다.
"""

import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, time
from typing import Protocol

from app.contexts.audit.application.recorder import AuditRecorder
from app.contexts.educator.domain.profiles import Mentor
from app.contexts.mentoring.application.contract_basis import ContractLookup, terms_of
from app.contexts.mentoring.domain.assignment import AssignmentTerms, CohortMentor
from app.contexts.mentoring.domain.enums import MentoringSessionStatus, SettlementItemType
from app.contexts.mentoring.domain.repositories import (
    CohortMentorRepository,
    MentoringRequestRepository,
    MentoringSessionRepository,
    MentoringSettlementRepository,
)
from app.contexts.mentoring.domain.request import MentoringRequest
from app.contexts.mentoring.domain.session import MentoringSession
from app.contexts.mentoring.domain.settlement import (
    MentoringSettlement,
    SettlementItem,
    billable_minutes,
    month_start,
    next_month,
    no_show_amount,
    session_amount,
)
from app.core.clock import Clock
from app.core.uow import UnitOfWork
from app.shared.errors import BusinessRuleViolation, NotFoundError
from app.shared.time import KST, business_date

TARGET = "mentoring_settlement"
UNRECORDED_LIMIT = 100
REOPEN_REASON_MAX = 300


@dataclass(frozen=True, slots=True)
class SkippedSession:
    session_id: uuid.UUID
    code: str


@dataclass(slots=True)
class AggregateResult:
    settlements: list[MentoringSettlement] = field(default_factory=list)
    skipped: list[SkippedSession] = field(default_factory=list)
    closed: list[MentoringSettlement] = field(
        default_factory=list
    )  # 이미 마감돼 다시 집계하지 않음


@dataclass(frozen=True, slots=True)
class CloseResult:
    applied: bool
    settlement: MentoringSettlement
    unrecorded: list[MentoringSession]


@dataclass(frozen=True, slots=True)
class CloseManyResult:
    applied: bool
    settlements: list[MentoringSettlement]  # 고른 순서, 이미 마감된 것 포함
    already_closed: list[uuid.UUID]
    unrecorded: list[MentoringSession]  # 아직 마감하지 않은 정산서들의 미제출 (멘토·시작 순)


def _month_start(month: date) -> datetime:
    """그 달이 시작하는 순간(1일 00:00 KST)."""
    return datetime.combine(month_start(month), time(), KST)


def _month_end(month: date) -> datetime:
    """그 달이 끝나는 순간(다음 달 1일 00:00 KST)."""
    return datetime.combine(next_month(month), time(), KST)


def _assignment_for(
    assignments: list[CohortMentor], cohort_id: uuid.UUID, day: date
) -> CohortMentor | None:
    """세션 시작일에 유효한 기수 배정 (여럿이면 가장 최근에 시작한 것)."""
    covering = [
        a
        for a in assignments
        if a.cohort_id == cohort_id
        and a.start_date <= day
        and (a.end_date is None or day <= a.end_date)
    ]
    return max(covering, key=lambda a: a.start_date, default=None)


class MentorLookup(Protocol):
    """educator `MentorQueries`."""

    async def get_by_user(self, user_id: uuid.UUID) -> Mentor | None: ...


class SettlementService:
    def __init__(
        self,
        *,
        settlements: MentoringSettlementRepository,
        sessions: MentoringSessionRepository,
        requests: MentoringRequestRepository,
        assignments: CohortMentorRepository,
        contracts: ContractLookup,
        mentors: MentorLookup,
        audit: AuditRecorder,
        uow: UnitOfWork,
        clock: Clock,
    ) -> None:
        self._settlements = settlements
        self._sessions = sessions
        self._requests = requests
        self._assignments = assignments
        self._contracts = contracts
        self._mentors = mentors
        self._audit = audit
        self._uow = uow
        self._clock = clock

    # ------------------------------------------------------------------ 집계
    async def aggregate(
        self, cohort_id: uuid.UUID, month: date, *, actor_id: uuid.UUID
    ) -> AggregateResult:
        month = month_start(month)
        candidates = await self._sessions.list_settleable(
            cohort_id, since=_month_start(month), before=_month_end(month)
        )
        by_mentor: dict[uuid.UUID, list[MentoringSession]] = defaultdict(list)
        for session in candidates:
            by_mentor[session.mentor_id].append(session)
        for existing in await self._settlements.list_by_cohort(cohort_id, month=month):
            by_mentor.setdefault(existing.mentor_id, [])  # 대상이 없어져도 DRAFT는 다시 계산
        requests = await self._requests.get_many([s.request_id for s in candidates])
        result = AggregateResult()
        async with self._uow:
            for mentor_id, sessions in by_mentor.items():
                settlement = await self._settlements.get_by_key(mentor_id, cohort_id, month)
                if settlement is not None and settlement.is_closed:
                    result.closed.append(settlement)
                    continue
                is_new = settlement is None
                if settlement is None:
                    settlement = MentoringSettlement(
                        mentor_id=mentor_id, cohort_id=cohort_id, settlement_month=month
                    )
                taken = await self._settlements.settled_session_ids(
                    [s.id for s in sessions], exclude_settlement_id=settlement.id
                )
                assignments = await self._assignments.list_by_mentor(
                    mentor_id, include_inactive=True
                )
                contracts = await self._contracts.get_many([a.contract_id for a in assignments])
                terms = {
                    a.id: t
                    for a in assignments
                    if (c := contracts.get(a.contract_id)) is not None
                    and (t := terms_of(c)) is not None
                }
                items: list[SettlementItem] = []
                for session in sessions:
                    if session.id in taken:
                        continue
                    item = self._item(session, cohort_id, assignments, terms, requests)
                    if isinstance(item, str):
                        result.skipped.append(SkippedSession(session.id, item))
                    else:
                        items.append(item)
                if not items and is_new:
                    continue  # 새로 만들 정산서에 넣을 세션이 없다
                settlement.replace_items(items)
                await self._settlements.save(settlement)
                result.settlements.append(settlement)
                await self._record(actor_id, "aggregate", settlement)
        return result

    @staticmethod
    def _item(
        session: MentoringSession,
        cohort_id: uuid.UUID,
        assignments: list[CohortMentor],
        terms: dict[uuid.UUID, AssignmentTerms],
        requests: dict[uuid.UUID, MentoringRequest],
    ) -> SettlementItem | str:
        """명세 한 줄, 못 만들면 건너뛴 사유 코드."""
        assignment = _assignment_for(assignments, cohort_id, business_date(session.starts_at))
        request = requests.get(session.request_id)
        if assignment is None or request is None:
            return "assignment_not_found"
        term = terms.get(assignment.id)
        if term is None:
            return "contract_terms_not_found"
        if session.status is MentoringSessionStatus.NO_SHOW:
            amount = no_show_amount(term.no_show_pay_amount, term.pay_rate)
            return SettlementItem(
                session_id=session.id,
                cohort_id=cohort_id,
                item_type=SettlementItemType.NO_SHOW,
                settlement_policy=term.settlement_policy,
                billable_minutes=0,
                pay_unit=term.pay_unit,
                pay_rate=amount,
                amount=amount,
                session_starts_at=session.starts_at,
            )
        minutes = billable_minutes(
            term.settlement_policy,
            requested=request.duration,
            recorded=session.record_duration_minutes,
        )
        return SettlementItem(
            session_id=session.id,
            cohort_id=cohort_id,
            item_type=SettlementItemType.SESSION,
            settlement_policy=term.settlement_policy,
            billable_minutes=minutes,
            pay_unit=term.pay_unit,
            pay_rate=term.pay_rate,
            amount=session_amount(term.pay_unit, term.pay_rate, minutes),
            session_starts_at=session.starts_at,
        )

    # ------------------------------------------------------------------ 조회·마감
    async def list_by_cohort(
        self, cohort_id: uuid.UUID, *, month: date | None, with_items: bool = False
    ) -> list[MentoringSettlement]:
        return await self._settlements.list_by_cohort(
            cohort_id, month=month_start(month) if month else None, with_items=with_items
        )

    async def get(self, cohort_id: uuid.UUID, settlement_id: uuid.UUID) -> MentoringSettlement:
        settlement = await self._settlements.get(settlement_id)
        if settlement is None or settlement.cohort_id != cohort_id:
            raise NotFoundError("정산을 찾을 수 없습니다.", code="settlement_not_found")
        return settlement

    async def list_for_mentor(self, user_id: uuid.UUID) -> list[MentoringSettlement]:
        """멘토 본인: 마감된 정산만 (A55)."""
        return await self._settlements.list_closed_by_mentor(await self._mentor_id(user_id))

    async def get_for_mentor(
        self, user_id: uuid.UUID, settlement_id: uuid.UUID
    ) -> MentoringSettlement:
        mentor_id = await self._mentor_id(user_id)
        settlement = await self._settlements.get(settlement_id)
        if settlement is None or settlement.mentor_id != mentor_id or not settlement.is_closed:
            raise NotFoundError("정산을 찾을 수 없습니다.", code="settlement_not_found")
        return settlement

    async def _mentor_id(self, user_id: uuid.UUID) -> uuid.UUID:
        mentor = await self._mentors.get_by_user(user_id)
        if mentor is None:
            raise NotFoundError("멘토 프로필이 없습니다.", code="mentor_profile_not_found")
        return mentor.id

    async def _unrecorded(self, settlement: MentoringSettlement) -> list[MentoringSession]:
        """그 정산서(멘토·기수·월)의 기록 미제출 세션."""
        unrecorded, _ = await self._sessions.list_unrecorded(
            settlement.cohort_id,
            since=_month_start(settlement.settlement_month),
            before=_month_end(settlement.settlement_month),
            limit=UNRECORDED_LIMIT,
            offset=0,
            mentor_id=settlement.mentor_id,
        )
        return unrecorded

    async def close(
        self,
        cohort_id: uuid.UUID,
        settlement_id: uuid.UUID,
        *,
        confirm: bool,
        actor_id: uuid.UUID,
    ) -> CloseResult:
        settlement = await self.get(cohort_id, settlement_id)
        unrecorded = await self._unrecorded(settlement)
        if unrecorded and not confirm:
            return CloseResult(applied=False, settlement=settlement, unrecorded=unrecorded)
        async with self._uow:
            settlement.close(self._clock.now())
            await self._settlements.save(settlement)
            await self._record(actor_id, "close", settlement, unrecorded=len(unrecorded))
        return CloseResult(applied=True, settlement=settlement, unrecorded=unrecorded)

    async def close_many(
        self,
        cohort_id: uuid.UUID,
        settlement_ids: list[uuid.UUID],
        *,
        confirm: bool,
        actor_id: uuid.UUID,
    ) -> CloseManyResult:
        """일괄 마감 (A121): 미제출을 모아 한 번 경고하고, 확인하면 한 트랜잭션으로 마감."""
        ids = list(dict.fromkeys(settlement_ids))
        if not ids:
            raise BusinessRuleViolation(
                "마감할 정산서를 골라 주세요.", code="settlement_ids_required"
            )
        settlements = [await self.get(cohort_id, i) for i in ids]
        targets = [s for s in settlements if not s.is_closed]
        already = [s.id for s in settlements if s.is_closed]
        per_target = [(s, await self._unrecorded(s)) for s in targets]
        unrecorded = [u for _, found in per_target for u in found]
        if unrecorded and not confirm:
            return CloseManyResult(False, settlements, already, unrecorded)
        if targets:
            now = self._clock.now()
            async with self._uow:
                for settlement, found in per_target:
                    settlement.close(now)
                    await self._settlements.save(settlement)
                    await self._record(actor_id, "close", settlement, unrecorded=len(found))
        return CloseManyResult(True, settlements, already, unrecorded)

    async def reopen(
        self,
        cohort_id: uuid.UUID,
        settlement_id: uuid.UUID,
        *,
        reason: str,
        actor_id: uuid.UUID,
    ) -> MentoringSettlement:
        """다시 열기 (A121): 사유 필수, 감사 로그에 남긴다."""
        reason = reason.strip()
        if not reason or len(reason) > REOPEN_REASON_MAX:
            raise BusinessRuleViolation(
                f"다시 여는 사유를 1~{REOPEN_REASON_MAX}자로 적어 주세요.",
                code="invalid_reopen_reason",
            )
        settlement = await self.get(cohort_id, settlement_id)
        async with self._uow:
            settlement.reopen()
            await self._settlements.save(settlement)
            await self._record(actor_id, "reopen", settlement, reason=reason)
        return settlement

    async def _record(
        self,
        actor_id: uuid.UUID,
        action: str,
        settlement: MentoringSettlement,
        *,
        unrecorded: int | None = None,
        reason: str | None = None,
    ) -> None:
        await self._audit.record(
            actor_user_id=actor_id,
            action=f"mentoring.settlement.{action}",
            target_type=TARGET,
            target_id=settlement.id,
            after={
                "status": settlement.status.value,
                "month": settlement.settlement_month.isoformat(),
                "session_count": settlement.session_count,
                "total_amount": settlement.total_amount,
                "unrecorded": unrecorded,
                **({"reason": reason} if reason is not None else {}),
            },
        )
