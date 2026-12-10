"""출결 감시가 쓰는 학사·조직 정보 (decisions T4·T19).

- 기수 → 과정과 과정 Slack 알림 채널(`bootcamps.attendance_slack_channel_id`).
- 알림 담당: 조교 = 기수 담당자(`cohort_staffs`), 매니저 = 그 과정의 과정 담당자
  (`bootcamp_staffs`) 중 직위가 '운영 매니저'인 직원. 이름은 회원, 태그는 직원의 Slack 멤버 ID.
- 과정 알림 채널 변경은 학사 서비스로 하므로 감사 로그는 학사 규칙
  (`academy.bootcamp.attendance_channel`)대로 남는다.
"""

import uuid
from collections.abc import Iterable

from app.contexts.academy.application.academy_admin import AcademyAdminService
from app.contexts.academy.infrastructure.repositories import (
    TortoiseBootcampRepository,
    TortoiseCohortRepository,
    TortoiseHrdNetBootcampCohortRepository,
    TortoiseHrdNetBootcampRepository,
)
from app.contexts.attendance.application.settings_service import (
    AlertStaff,
    AlertStaffMember,
    AttendanceCohort,
)
from app.contexts.attendance.domain.enums import MANAGER_POSITION_NAME
from app.contexts.audit.application.recorder import AuditRecorder
from app.contexts.identity.infrastructure.repositories import TortoiseUserRepository
from app.contexts.organization.domain.entities import Employee
from app.contexts.organization.infrastructure.repositories import (
    TortoiseBootcampStaffRepository,
    TortoiseCohortStaffRepository,
    TortoiseEmployeePositionRepository,
    TortoiseEmployeeRepository,
)
from app.core.uow import UnitOfWork
from app.shared.errors import NotFoundError


class AttendanceCohortsComposer:
    def __init__(self, audit: AuditRecorder) -> None:
        self._audit = audit

    async def cohort(self, cohort_id: uuid.UUID) -> AttendanceCohort | None:
        cohort = await TortoiseCohortRepository().get(cohort_id)
        if cohort is None:
            return None
        bootcamp = await TortoiseBootcampRepository().get(cohort.bootcamp_id)
        return AttendanceCohort(
            cohort_id=cohort.id,
            bootcamp_id=cohort.bootcamp_id,
            slack_channel_id=bootcamp.attendance_slack_channel_id if bootcamp else None,
            discord_guild_id=cohort.discord_guild_id,
        )

    async def alert_staff(self, cohort_id: uuid.UUID) -> AlertStaff:
        cohort = await TortoiseCohortRepository().get(cohort_id)
        if cohort is None:
            return AlertStaff()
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
        users = await TortoiseUserRepository().list_by_ids(list({e.user_id for e in employees}))
        names = {u.id: u.name for u in users}

        def members(found: Iterable[Employee]) -> tuple[AlertStaffMember, ...]:
            return tuple(
                AlertStaffMember(
                    employee_id=e.id,
                    name=names.get(e.user_id, ""),
                    slack_member_id=e.slack_member_id,
                )
                for e in found
            )

        return AlertStaff(
            assistants=members(by_id[i] for i in assistant_ids if i in by_id),
            managers=members(
                by_id[i]
                for i in course_ids
                if i in by_id and manager is not None and by_id[i].position_id == manager.id
            ),
        )

    async def bootcamp_channel(self, bootcamp_id: uuid.UUID) -> str | None:
        bootcamp = await TortoiseBootcampRepository().get(bootcamp_id)
        if bootcamp is None:
            raise NotFoundError("과정을 찾을 수 없습니다.", code="bootcamp_not_found")
        return bootcamp.attendance_slack_channel_id

    async def bootcamp_cohort_ids(self, bootcamp_id: uuid.UUID) -> set[uuid.UUID]:
        return {c.id for c in await TortoiseCohortRepository().list_by_bootcamp(bootcamp_id)}

    async def set_bootcamp_channel(
        self, bootcamp_id: uuid.UUID, channel_id: str | None, *, actor_id: uuid.UUID
    ) -> None:
        service = AcademyAdminService(
            hrd_bootcamps=TortoiseHrdNetBootcampRepository(),
            hrd_cohorts=TortoiseHrdNetBootcampCohortRepository(),
            bootcamps=TortoiseBootcampRepository(),
            cohorts=TortoiseCohortRepository(),
            audit=self._audit,
            uow=UnitOfWork(),
        )
        await service.set_bootcamp_attendance_channel(bootcamp_id, channel_id, actor_id=actor_id)
