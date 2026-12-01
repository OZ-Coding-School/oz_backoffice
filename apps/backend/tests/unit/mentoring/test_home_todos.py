"""운영진 홈 정산 대기·계약 할 일 건수 (인메모리 + 고정 시계, A124)."""

import uuid
from datetime import UTC, date, datetime, timedelta
from unittest.mock import AsyncMock

import pytest

from app.contexts.access.application.permissions import PermissionScope
from app.contexts.educator.application.contract_todos import ContractTodoQueries
from app.contexts.educator.domain.enums import ContractStatus
from app.contexts.mentoring.application.home_todos import MentoringHomeTodos
from app.core.clock import FixedClock
from app.shared.ids import new_id
from tests.factories.educator import make_mentor_contract
from tests.fakes.educator import (
    FakeAcademyDirectory,
    FakeContractPermissions,
    InMemoryContractRepository,
)
from tests.unit.mentoring.test_settlement_service import NOV, Harness

pytestmark = pytest.mark.unit

OCT = date(2026, 10, 1)


def _home(h: Harness) -> MentoringHomeTodos:
    h.sessions.settlements = h.settlements
    return MentoringHomeTodos(
        dashboard=AsyncMock(),
        requests=h.requests,
        sessions=h.sessions,
        settlements=h.settlements,
        clock=h.clock,  # 2026-12-02
    )


async def test_settlement_backlog_counts_unsettled_and_open_by_month() -> None:
    h = Harness()
    home = _home(h)
    await h.session(5, month=10)
    await h.session(3)
    await h.session(10, no_show=True)
    await h.session(12, recorded=None)  # 기록 전 → 세지 않는다
    await h.session(1, month=12)  # 이번 달 → 세지 않는다
    other = new_id()  # 세션 없는 기수는 나오지 않는다
    rows = await home.settlement_backlog([h.cohort_id, other])
    assert [(r.month, r.open_settlements, r.unsettled_sessions) for r in rows] == [
        (OCT, 0, 1),
        (NOV, 0, 2),
    ]

    await h.service.aggregate(h.cohort_id, NOV, actor_id=new_id())
    rows = await home.settlement_backlog([h.cohort_id])
    assert [(r.month, r.open_settlements, r.unsettled_sessions) for r in rows] == [
        (OCT, 0, 1),
        (NOV, 1, 0),
    ]

    (settlement,) = await h.settlements.list_by_cohort(h.cohort_id, month=NOV)
    await h.service.close(h.cohort_id, settlement.id, actor_id=new_id(), confirm=True)
    assert [r.month for r in await home.settlement_backlog([h.cohort_id])] == [OCT]


async def test_contract_todos_count_by_status_and_ending_window() -> None:
    today = date(2026, 12, 2)
    clock = FixedClock(datetime(2026, 12, 2, 3, tzinfo=UTC))
    mine, others = new_id(), new_id()
    contracts = InMemoryContractRepository()

    def add(status: ContractStatus, end: date | None = None, bootcamp: uuid.UUID = mine) -> None:
        c = make_mentor_contract(
            new_id(), bootcamp_id=bootcamp, status=status, start_date=date(2026, 1, 1), end_date=end
        )
        contracts.items[c.id] = c

    add(ContractStatus.DRAFT)
    add(ContractStatus.IN_PROGRESS)
    add(ContractStatus.IN_PROGRESS, bootcamp=others)  # 담당 범위 밖
    add(ContractStatus.ACTIVE, today)  # 오늘 끝남 → 셈
    add(ContractStatus.SIGNED, today + timedelta(days=30))  # 30일째 → 셈
    add(ContractStatus.ACTIVE, today + timedelta(days=31))
    add(ContractStatus.ACTIVE, today - timedelta(days=1))
    add(ContractStatus.ACTIVE)  # 종료일 없음
    add(ContractStatus.ENDED, today + timedelta(days=3))  # 이미 끝난 상태

    permissions = FakeContractPermissions(FakeAcademyDirectory())
    permissions.scopes["educator.contract.read"] = PermissionScope(bootcamp_ids=frozenset({mine}))
    counts = await ContractTodoQueries(
        contracts=contracts, permissions=permissions, clock=clock
    ).counts(new_id())
    assert (counts.draft, counts.in_progress, counts.ending_soon) == (1, 1, 2)

    permissions.scopes = {}  # 전체 범위
    counts = await ContractTodoQueries(
        contracts=contracts, permissions=permissions, clock=clock
    ).counts(new_id())
    assert counts.in_progress == 2
