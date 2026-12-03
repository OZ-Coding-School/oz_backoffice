"""메시지 변수 치환에 쓰는 기수 정보 (decisions G12·G13, 출결 T4와 같은 담당자 기준).

과정·기수는 학사, 담당자는 조직(조교 = 기수 담당자, 운영 매니저 = 과정 담당자 중 직위가
'운영 매니저'), 이름은 회원, 태그는 직원의 디스코드 사용자 ID에서 모은다.
"""

import uuid
from collections.abc import Iterable

from app.contexts.academy.infrastructure.repositories import (
    TortoiseBootcampRepository,
    TortoiseCohortRepository,
)
from app.contexts.attendance.domain.enums import MANAGER_POSITION_NAME
from app.contexts.discord.application.message_templates import CohortLabel, TemplateLabels
from app.contexts.discord.domain.message_variables import CohortContext, StaffMember
from app.contexts.identity.infrastructure.repositories import TortoiseUserRepository
from app.contexts.organization.domain.entities import Employee
from app.contexts.organization.infrastructure.repositories import (
    TortoiseBootcampStaffRepository,
    TortoiseCohortStaffRepository,
    TortoiseEmployeePositionRepository,
    TortoiseEmployeeRepository,
)


class DiscordMessageContextComposer:
    async def context(self, cohort_id: uuid.UUID) -> CohortContext | None:
        cohort = await TortoiseCohortRepository().get(cohort_id)
        if cohort is None:
            return None
        bootcamp = await TortoiseBootcampRepository().get(cohort.bootcamp_id)
        assistant_ids = [
            s.employee_id for s in await TortoiseCohortStaffRepository().list_by_cohort(cohort_id)
        ]
        course_ids = [
            s.employee_id
            for s in await TortoiseBootcampStaffRepository().list_by_bootcamp(cohort.bootcamp_id)
        ]
        employees = await TortoiseEmployeeRepository().list_by_ids(
            list(dict.fromkeys(assistant_ids + course_ids))
        )
        by_id = {e.id: e for e in employees}
        manager = await TortoiseEmployeePositionRepository().get_by_name(MANAGER_POSITION_NAME)
        manager_positions = {manager.id} if manager else set()
        users = await TortoiseUserRepository().list_by_ids(list({e.user_id for e in employees}))
        names = {u.id: u.name for u in users}

        def members(
            ids: Iterable[uuid.UUID], keep: set[uuid.UUID] | None = None
        ) -> tuple[StaffMember, ...]:
            found: list[Employee] = [by_id[i] for i in ids if i in by_id]
            if keep is not None:
                found = [e for e in found if e.position_id in keep]
            return tuple(StaffMember(names.get(e.user_id, ""), e.discord_user_id) for e in found)

        return CohortContext(
            bootcamp_code=bootcamp.code if bootcamp else "",
            bootcamp_name=bootcamp.name if bootcamp else "",
            cohort_number=cohort.cohort_number,
            start_date=cohort.start_date,
            end_date=cohort.end_date,
            managers=members(course_ids, manager_positions),
            assistants=members(assistant_ids),
        )

    async def bootcamp_exists(self, bootcamp_id: uuid.UUID) -> bool:
        return await TortoiseBootcampRepository().get(bootcamp_id) is not None

    async def bootcamp_ids_of(self, cohort_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, uuid.UUID]:
        """기수 → 과정 (권한 범위의 기수가 속한 과정 템플릿을 보이게 할 때)."""
        cohorts = await TortoiseCohortRepository().list_by_ids(set(cohort_ids))
        return {c.id: c.bootcamp_id for c in cohorts}

    async def labels(
        self, bootcamp_ids: Iterable[uuid.UUID], cohort_ids: Iterable[uuid.UUID]
    ) -> TemplateLabels:
        """템플릿 응답의 과정 이름·기수 번호 (기수 템플릿은 그 기수의 과정)."""
        cohorts = await TortoiseCohortRepository().list_by_ids(set(cohort_ids))
        wanted = set(bootcamp_ids) | {c.bootcamp_id for c in cohorts}
        # 과정은 수가 적어 한 번에 읽고 고른다
        bootcamps = await TortoiseBootcampRepository().list_all() if wanted else []
        return TemplateLabels(
            bootcamp_names={b.id: b.name for b in bootcamps if b.id in wanted},
            cohorts={c.id: CohortLabel(c.bootcamp_id, c.cohort_number) for c in cohorts},
        )
