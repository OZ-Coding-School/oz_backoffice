"""출결 감시가 쓰는 학사·조직 정보 (decisions T4·T19).

- 기수 → 과정과 과정 Slack 알림 채널(`bootcamps.attendance_slack_channel_id`).
- 알림 담당: 조교 = 기수 담당자(`cohort_staffs`), 매니저 = 그 과정의 과정 담당자
  (`bootcamp_staffs`) 중 직위가 '운영 매니저'인 직원. 이름은 회원, 태그는 직원의 Slack 멤버 ID.
- 과정 알림 채널 변경은 학사 서비스로 하므로 감사 로그는 학사 규칙
  (`academy.bootcamp.attendance_channel`)대로 남는다.
"""

import uuid
from collections.abc import Iterable
from datetime import date

from app.contexts.academy.application.academy_admin import AcademyAdminService
from app.contexts.academy.application.student_attendance import StudentAttendanceService
from app.contexts.academy.application.student_queries import is_active_enrollment
from app.contexts.academy.application.zep_nicknames import ZepNicknameRefresher
from app.contexts.academy.domain.entities import StudentAttendanceLink
from app.contexts.academy.domain.enums import CohortStatus, ZepNicknameSource
from app.contexts.academy.infrastructure.repositories import (
    TortoiseBootcampRepository,
    TortoiseCohortRepository,
    TortoiseHrdNetBootcampCohortRepository,
    TortoiseHrdNetBootcampRepository,
    TortoiseStudentRepository,
)
from app.contexts.attendance.application.roster import RosterLink, RosterStudent
from app.contexts.attendance.application.settings_service import (
    AlertStaff,
    AlertStaffMember,
    AttendanceBootcamp,
    AttendanceCohort,
    BootcampCohort,
)
from app.contexts.attendance.application.vacation_types import VacationCohort, VacationStudent
from app.contexts.attendance.domain.enums import MANAGER_POSITION_NAME
from app.contexts.attendance.infrastructure.vacations import TortoiseApprovedVacationDays
from app.contexts.audit.application.recorder import AuditRecorder
from app.contexts.identity.infrastructure.repositories import TortoiseUserRepository
from app.contexts.mentoring.infrastructure.repositories import TortoisePublicHolidayRepository
from app.contexts.organization.domain.entities import Employee
from app.contexts.organization.infrastructure.repositories import (
    TortoiseBootcampStaffRepository,
    TortoiseCohortStaffRepository,
    TortoiseEmployeePositionRepository,
    TortoiseEmployeeRepository,
)
from app.core.clock import Clock
from app.core.uow import UnitOfWork
from app.shared.errors import NotFoundError


class AttendanceCohortsComposer:
    def __init__(self, audit: AuditRecorder, clock: Clock) -> None:
        self._audit = audit
        self._clock = clock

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
            bootcamp_code=bootcamp.code if bootcamp else "",
            cohort_number=cohort.cohort_number,
            bootcamp_name=bootcamp.name if bootcamp else "",
        )

    async def bootcamp(self, bootcamp_id: uuid.UUID) -> AttendanceBootcamp | None:
        bootcamp = await TortoiseBootcampRepository().get(bootcamp_id)
        if bootcamp is None:
            return None
        return AttendanceBootcamp(
            bootcamp_id=bootcamp.id,
            code=bootcamp.code,
            slack_channel_id=bootcamp.attendance_slack_channel_id,
        )

    async def bootcamp_team(self, bootcamp_id: uuid.UUID) -> tuple[AlertStaffMember, ...]:
        """과정 운영진 전체: 과정 담당자 + 그 과정 모든 기수의 기수 담당자 (T27)."""
        cohort_ids = [c.id for c in await TortoiseCohortRepository().list_by_bootcamp(bootcamp_id)]
        employee_ids = [
            s.employee_id
            for s in await TortoiseBootcampStaffRepository().list_by_bootcamp(bootcamp_id)
        ] + [
            s.employee_id for s in await TortoiseCohortStaffRepository().list_by_cohorts(cohort_ids)
        ]
        return await self._members(list(dict.fromkeys(employee_ids)))

    async def user_names(self, user_ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
        """회원 이름 (확인한 사람 등)."""
        users = await TortoiseUserRepository().list_by_ids(list(user_ids))
        return {u.id: u.name for u in users}

    async def staff_member(self, user_id: uuid.UUID) -> AlertStaffMember | None:
        employee = await TortoiseEmployeeRepository().get_by_user(user_id)
        if employee is None:
            return None
        return (await self._members([employee.id]))[0]

    async def staff_user_by_slack(self, slack_member_id: str) -> uuid.UUID | None:
        """Slack 멤버 ID → 로그인할 수 있는 승인된 직원의 회원 id (Slack 버튼, T88)."""
        employee = await TortoiseEmployeeRepository().get_by_slack_member_id(
            slack_member_id.upper()
        )
        if employee is None:
            return None
        user = await TortoiseUserRepository().get(employee.user_id)
        if user is None or not user.can_login or not user.is_approved:
            return None
        return user.id

    async def _members(self, employee_ids: list[uuid.UUID]) -> tuple[AlertStaffMember, ...]:
        employees = await TortoiseEmployeeRepository().list_by_ids(employee_ids)
        by_id = {e.id: e for e in employees}
        users = await TortoiseUserRepository().list_by_ids(list({e.user_id for e in employees}))
        names = {u.id: u.name for u in users}
        return tuple(
            AlertStaffMember(
                employee_id=by_id[i].id,
                name=names.get(by_id[i].user_id, ""),
                slack_member_id=by_id[i].slack_member_id,
                discord_user_id=by_id[i].discord_user_id,
            )
            for i in employee_ids
            if i in by_id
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

    async def course_manager_user_ids(self, cohort_id: uuid.UUID) -> set[uuid.UUID]:
        """기수 과정의 운영매니저 회원 id (출결 정정 권한, T70 ③)."""
        staff = await self.alert_staff(cohort_id)
        employees = await TortoiseEmployeeRepository().list_by_ids(
            [m.employee_id for m in staff.managers]
        )
        return {e.user_id for e in employees}

    async def bootcamp_channel(self, bootcamp_id: uuid.UUID) -> str | None:
        bootcamp = await TortoiseBootcampRepository().get(bootcamp_id)
        if bootcamp is None:
            raise NotFoundError("과정을 찾을 수 없습니다.", code="bootcamp_not_found")
        return bootcamp.attendance_slack_channel_id

    async def bootcamp_cohort_ids(self, bootcamp_id: uuid.UUID) -> set[uuid.UUID]:
        return {c.id for c in await TortoiseCohortRepository().list_by_bootcamp(bootcamp_id)}

    async def bootcamp_cohorts(self, bootcamp_id: uuid.UUID) -> list[BootcampCohort]:
        return [
            BootcampCohort(
                cohort_id=c.id,
                cohort_number=c.cohort_number,
                start_date=c.start_date,
                end_date=c.end_date,
            )
            for c in await TortoiseCohortRepository().list_by_bootcamp(bootcamp_id)
        ]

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

    # ------------------------------------------------------------------ 수강생 연결 (AT-4a)
    def _student_attendance(self) -> StudentAttendanceService:
        students = TortoiseStudentRepository()
        return StudentAttendanceService(
            students=students,
            nicknames=ZepNicknameRefresher(
                students=students,
                cohorts=TortoiseCohortRepository(),
                bootcamps=TortoiseBootcampRepository(),
                audit=self._audit,
                clock=self._clock,
            ),
            audit=self._audit,
            uow=UnitOfWork(),
        )

    async def roster(self, cohort_id: uuid.UUID) -> list[RosterStudent]:
        rows = await self._student_attendance().cohort_roster(cohort_id)
        vacations = await TortoiseApprovedVacationDays().by_student(cohort_id)
        return [
            RosterStudent(
                student_id=student.id,
                name=student.name,
                status=str(student.status),
                hrd_trainee_id=student.hrd_trainee_id,
                link=RosterLink(
                    zep_nickname=link.zep_nickname,
                    zep_nickname_source=(
                        "auto"
                        if link.zep_nickname_source is ZepNicknameSource.AUTO
                        else "manual"
                        if link.zep_nickname_source is ZepNicknameSource.MANUAL
                        else None
                    ),
                    zep_nickname_changed_at=link.zep_nickname_changed_at,
                    discord_user_id=link.discord_user_id,
                    paused_from=link.paused_from,
                    paused_until=link.paused_until,
                    pause_reason=link.pause_reason,
                ),
                vacation_days=vacations.get(student.id, frozenset()),
            )
            for student, link in rows
        ]

    async def save_roster_link(
        self, student_id: uuid.UUID, link: RosterLink, *, actor_id: uuid.UUID
    ) -> None:
        await self._student_attendance().save_link(
            student_id,
            StudentAttendanceLink(
                zep_nickname=link.zep_nickname,
                zep_nickname_source=(
                    ZepNicknameSource(link.zep_nickname_source.upper())
                    if link.zep_nickname_source
                    else None
                ),
                discord_user_id=link.discord_user_id,
                paused_from=link.paused_from,
                paused_until=link.paused_until,
                pause_reason=link.pause_reason,
            ),
            actor_id=actor_id,
        )

    async def hrd_course(self, cohort_id: uuid.UUID) -> tuple[str, int] | None:
        """기수의 HRD 과정 ID·회차 (T38). 연결된 HRD 회차가 없으면 None."""
        cohort = await TortoiseCohortRepository().get(cohort_id)
        if cohort is None:
            return None
        hrd_cohort = await TortoiseHrdNetBootcampCohortRepository().get(cohort.hrd_net_cohort_id)
        if hrd_cohort is None:
            return None
        hrd = await TortoiseHrdNetBootcampRepository().get(hrd_cohort.hrd_net_bootcamp_id)
        if hrd is None or not hrd.hrd_net_id:
            return None
        return hrd.hrd_net_id, hrd_cohort.cohort_number

    async def ongoing_cohort_ids(self) -> list[uuid.UUID]:
        """진행 중 기수 (매일 HRD 자동 연결 대상, T47)."""
        cohorts = await TortoiseCohortRepository().list_by_statuses([CohortStatus.ONGOING])
        return [c.id for c in cohorts]

    async def vacation_student(
        self, user_id: uuid.UUID, cohort_id: uuid.UUID
    ) -> VacationStudent | None:
        """휴가 신청자: 그 기수 명단에 연결된 본인 수강 등록 (V2)."""
        student = await TortoiseStudentRepository().get_by_user_and_cohort(user_id, cohort_id)
        if student is None:
            return None
        return VacationStudent(
            student_id=student.id,
            name=student.name,
            birth_date=student.birth_date,
            enrolled=is_active_enrollment(student),
        )

    async def vacation_students(
        self, student_ids: Iterable[uuid.UUID]
    ) -> dict[uuid.UUID, VacationStudent]:
        """운영진 휴가 목록·단건의 신청 수강생 (V7)."""
        students = await TortoiseStudentRepository().list_by_ids(list(student_ids))
        return {
            s.id: VacationStudent(
                student_id=s.id,
                name=s.name,
                birth_date=s.birth_date,
                enrolled=is_active_enrollment(s),
            )
            for s in students
        }

    async def vacation_cohort(self, cohort_id: uuid.UUID) -> VacationCohort | None:
        """휴가 기준 기간과 휴가신청서의 훈련과정·차수 (HRD 값, 없으면 과정 이름·기수, V2)."""
        cohort = await TortoiseCohortRepository().get(cohort_id)
        if cohort is None:
            return None
        bootcamp = await TortoiseBootcampRepository().get(cohort.bootcamp_id)
        hrd_cohort = await TortoiseHrdNetBootcampCohortRepository().get(cohort.hrd_net_cohort_id)
        hrd = (
            await TortoiseHrdNetBootcampRepository().get(hrd_cohort.hrd_net_bootcamp_id)
            if hrd_cohort
            else None
        )
        return VacationCohort(
            cohort_id=cohort.id,
            opening=cohort.start_date,
            closing=cohort.end_date,
            course_name=hrd.name if hrd else (bootcamp.name if bootcamp else ""),
            cohort_number=hrd_cohort.cohort_number if hrd_cohort else cohort.cohort_number,
        )

    async def public_holidays(self, start: date, end: date) -> set[date]:
        """법정공휴일 (감시일 계산, `public_holidays` 읽기만)."""
        holidays = await TortoisePublicHolidayRepository().list_between(start, end)
        return {h.holiday_date for h in holidays}

    async def public_holiday_names(self, start: date, end: date) -> dict[date, str]:
        """법정공휴일 이름 (수강생 출결 달력, `public_holidays` 읽기만)."""
        holidays = await TortoisePublicHolidayRepository().list_between(start, end)
        return {h.holiday_date: h.name for h in holidays}
