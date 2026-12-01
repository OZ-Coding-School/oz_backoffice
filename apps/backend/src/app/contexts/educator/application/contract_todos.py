"""운영진 홈의 계약 할 일 건수 (decisions A124).

작성 중 · 진행 중(서명 대기) · 곧 끝나는 계약(서명 완료·이행 중이면서 종료일이 오늘부터
30일 안). 담당 범위(A109⑦) 안의 계약만 센다.
"""

import uuid
from dataclasses import dataclass
from datetime import date, timedelta

from app.contexts.educator.application.ports import ContractPermissions
from app.contexts.educator.domain.enums import ContractStatus
from app.contexts.educator.domain.repositories import (
    ContractFilter,
    ContractVisibility,
    EducatorContractRepository,
)
from app.core.clock import Clock
from app.shared.time import business_date

READ = "educator.contract.read"
ENDING_SOON_DAYS = 30


@dataclass(frozen=True, slots=True)
class ContractTodoCounts:
    draft: int
    in_progress: int
    ending_soon: int


class ContractTodoQueries:
    def __init__(
        self,
        *,
        contracts: EducatorContractRepository,
        permissions: ContractPermissions,
        clock: Clock,
    ) -> None:
        self._contracts = contracts
        self._permissions = permissions
        self._clock = clock

    async def counts(self, actor_id: uuid.UUID) -> ContractTodoCounts:
        scope = await self._permissions.scope_of(actor_id, READ)
        visible = (
            None
            if scope.is_global
            else ContractVisibility(bootcamp_ids=scope.bootcamp_ids, cohort_ids=scope.cohort_ids)
        )
        today = business_date(self._clock.now())

        ending = (today, today + timedelta(days=ENDING_SOON_DAYS))

        async def count(
            statuses: set[ContractStatus], ends_between: tuple[date, date] | None = None
        ) -> int:
            f = ContractFilter(
                statuses=frozenset(statuses), visible=visible, ends_between=ends_between
            )
            return sum((await self._contracts.count_by_types(f)).values())

        return ContractTodoCounts(
            draft=await count({ContractStatus.DRAFT}),
            in_progress=await count({ContractStatus.IN_PROGRESS}),
            ending_soon=await count({ContractStatus.SIGNED, ContractStatus.ACTIVE}, ending),
        )
