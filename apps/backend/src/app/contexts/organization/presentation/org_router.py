"""조직 마스터 관리 API (부서·팀·과정 담당 팀·직위·직원). 권한: org.manage (전체 범위).

PATCH는 보낸 필드만 바꾼다. null을 보낼 수 있는 항목(팀 설명, 직위 담당 방식, 직원 팀)은
null을 보내면 값을 비운다 (A62).
"""

import uuid
from collections.abc import Iterable
from typing import Annotated, Any, Protocol, cast

from fastapi import APIRouter, Depends, Query, Request, Response, status
from pydantic import BaseModel, Field

from app.contexts.access.application.permissions import PermissionTarget
from app.contexts.access.application.super_admin import SuperAdminAdministration
from app.contexts.access.domain.catalog import PERMISSIONS
from app.contexts.access.presentation.dependencies import (
    ApprovedUser,
    PermissionCheckerDep,
    require_permission,
)
from app.contexts.access.presentation.super_admin_router import (
    get_service as get_super_admin_service,
)
from app.contexts.identity.application.auth_service import UserQueries
from app.contexts.identity.domain.entities import User
from app.contexts.organization.application.impact import OrgImpact, OrgImpactQueries
from app.contexts.organization.application.org_service import (
    DepartmentChanges,
    EmployeeChanges,
    OrganizationAdminService,
    PositionChanges,
    PositionView,
    TeamChanges,
)
from app.contexts.organization.domain.entities import (
    Department,
    Employee,
    Team,
)
from app.contexts.organization.domain.enums import (
    AssignmentScope,
    DataScope,
    EmployeeRegistrationStatus,
    EmploymentType,
)
from app.contexts.organization.infrastructure.repositories import (
    TortoiseBootcampStaffRepository,
    TortoiseCohortStaffRepository,
    TortoiseEmployeePositionRepository,
)
from app.contexts.organization.presentation.dependencies import (
    get_org_impact_queries,
    get_organization_admin_service,
    get_user_queries,
)
from app.contexts.organization.presentation.schemas import StaffUserSummary
from app.core.uow import UnitOfWork
from app.shared.errors import PermissionDeniedError

router = APIRouter(prefix="/admin", tags=["admin-organization"])

DepartmentReader = Annotated[User, Depends(require_permission("org.department.read"))]
DepartmentManager = Annotated[User, Depends(require_permission("org.department.manage"))]
PositionReader = Annotated[User, Depends(require_permission("org.position.read"))]
PositionManager = Annotated[User, Depends(require_permission("org.position.manage"))]
PermissionManager = Annotated[User, Depends(require_permission("access.role.manage"))]
EmployeeReader = Annotated[User, Depends(require_permission("org.employee.read"))]
EmployeeManager = Annotated[User, Depends(require_permission("org.employee.manage"))]


async def require_employee_editor(user: ApprovedUser, checker: PermissionCheckerDep) -> User:
    """직원 수정: 소속·직위(org.employee.manage) 또는 담당(staff.assignment.manage) 중 하나.

    A89.
    """
    for code in ("org.employee.manage", "staff.assignment.manage"):
        if await checker.has(user.id, code, PermissionTarget.global_()):
            return user
    raise PermissionDeniedError("이 작업을 할 권한이 없습니다.", code="permission_denied")


EmployeeEditor = Annotated[User, Depends(require_employee_editor)]


async def require_position_impact_reader(user: ApprovedUser, checker: PermissionCheckerDep) -> User:
    """직위 영향 조회: 직위 관리(org.position.manage) 또는 권한 관리(access.role.manage) (A93)."""
    for code in ("org.position.manage", "access.role.manage"):
        if await checker.has(user.id, code, PermissionTarget.global_()):
            return user
    raise PermissionDeniedError("이 작업을 할 권한이 없습니다.", code="permission_denied")


PositionImpactReader = Annotated[User, Depends(require_position_impact_reader)]
ImpactDep = Annotated[OrgImpactQueries, Depends(get_org_impact_queries)]
ServiceDep = Annotated[OrganizationAdminService, Depends(get_organization_admin_service)]
UsersDep = Annotated[UserQueries, Depends(get_user_queries)]


# ---------------------------------------------------------------- 스키마
class DepartmentResponse(BaseModel):
    id: uuid.UUID
    name: str
    description: str
    rules: str | None
    employee_count: int = Field(default=0, description="부서의 직원 수 (팀 없는 직원 포함, A92)")

    @classmethod
    def of(cls, d: Department, employee_count: int = 0) -> "DepartmentResponse":
        return cls(
            id=d.id,
            name=d.name,
            description=d.description,
            rules=d.rules,
            employee_count=employee_count,
        )


class DepartmentCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=20)
    description: str = Field(min_length=1, max_length=500)
    rules: str | None = None


class DepartmentUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=20)
    description: str | None = Field(default=None, min_length=1, max_length=500)
    rules: str | None = None


class TeamResponse(BaseModel):
    id: uuid.UUID
    department_id: uuid.UUID
    name: str
    description: str | None
    bootcamp_ids: list[uuid.UUID] = Field(description="담당 과정 (과정당 한 팀)")
    employee_count: int = Field(default=0, description="팀의 직원 수 (A92)")

    @classmethod
    def of(cls, t: Team, bootcamp_ids: list[uuid.UUID], employee_count: int = 0) -> "TeamResponse":
        return cls(
            id=t.id,
            department_id=t.department_id,
            name=t.name,
            description=t.description,
            bootcamp_ids=bootcamp_ids,
            employee_count=employee_count,
        )


class TeamCreateRequest(BaseModel):
    department_id: uuid.UUID
    name: str = Field(min_length=1, max_length=20)
    description: str | None = Field(default=None, max_length=500)


class TeamUpdateRequest(BaseModel):
    department_id: uuid.UUID | None = None
    name: str | None = Field(default=None, min_length=1, max_length=20)
    description: str | None = Field(default=None, max_length=500)


class BootcampTeamRequest(BaseModel):
    team_id: uuid.UUID | None = Field(description="담당 팀. null이면 담당 팀을 없앤다")


class BootcampTeamResponse(BaseModel):
    bootcamp_id: uuid.UUID
    team_id: uuid.UUID | None


class PositionResponse(BaseModel):
    id: uuid.UUID
    name: str
    priority: int
    assignment_scope: AssignmentScope | None
    data_scope: DataScope = Field(
        description="ASSIGNED: 담당 과정·기수만, ALL: 모든 과정·기수 (A87)"
    )
    permissions: list[str] = Field(description="권한 코드 (권한 정의 순서)")
    employee_count: int

    @classmethod
    def of(cls, view: PositionView) -> "PositionResponse":
        p = view.position
        return cls(
            id=p.id,
            name=p.name,
            priority=p.priority,
            assignment_scope=p.assignment_scope,
            data_scope=p.data_scope,
            permissions=[c for c in PERMISSIONS if c in view.permissions],
            employee_count=view.employee_count,
        )


class PositionCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=20)
    priority: int = Field(ge=0, le=32767)
    assignment_scope: AssignmentScope | None = Field(
        default=None,
        description="COURSE: 팀의 과정 여러 개, COHORT: 팀 과정의 기수 하나, null: 담당 없음",
    )
    data_scope: DataScope = DataScope.ASSIGNED


class PositionUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=20)
    priority: int | None = Field(default=None, ge=0, le=32767)
    assignment_scope: AssignmentScope | None = None
    data_scope: DataScope | None = None


class PositionPermissionsRequest(BaseModel):
    permissions: list[str]


class EmployeeAssignmentResponse(BaseModel):
    staff_id: uuid.UUID = Field(description="담당자 행")
    bootcamp_id: uuid.UUID | None = Field(description="과정 담당이면 과정")
    cohort_id: uuid.UUID | None = Field(description="기수 담당이면 기수")
    bootcamp_name: str | None
    cohort_number: int | None


class EmployeeResponse(BaseModel):
    id: uuid.UUID
    user: StaffUserSummary | None
    department_id: uuid.UUID
    team_id: uuid.UUID | None
    position_id: uuid.UUID
    employment_type: EmploymentType
    discord_user_id: str | None = Field(
        default=None, description="메시지 담당자 변수에서 태그할 디스코드 사용자 ID (G13)"
    )
    slack_member_id: str | None = Field(
        default=None, description="출결 알림에서 태그할 Slack 멤버 ID (T4)"
    )
    assignments: list[EmployeeAssignmentResponse] = Field(
        default_factory=list, description="담당 과정·기수 (A83)"
    )
    is_super_admin: bool = Field(default=False, description="최고 관리자 (A87·A90)")
    data_scope: DataScope = Field(
        default=DataScope.ASSIGNED, description="직위의 데이터 범위 (A87·A91)"
    )


class ImpactEmployee(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    name: str
    email: str
    department_name: str
    team_name: str | None
    position_name: str


class ImpactRegistration(BaseModel):
    id: uuid.UUID
    applicant_name: str
    applicant_email: str
    status: EmployeeRegistrationStatus


class ImpactTeam(BaseModel):
    id: uuid.UUID
    name: str
    employee_count: int


class ImpactBootcamp(BaseModel):
    id: uuid.UUID
    name: str


class OrgImpactResponse(BaseModel):
    """지우거나 바꿀 때 영향받는 대상 (A93). 종류마다 없으면 빈 목록."""

    employees: list[ImpactEmployee]
    registrations: list[ImpactRegistration] = Field(description="운영진 가입 신청 (상태 무관)")
    teams: list[ImpactTeam] = Field(default_factory=list, description="부서의 팀")
    bootcamps: list[ImpactBootcamp] = Field(default_factory=list, description="팀의 담당 과정")


class EmployeeUpdateRequest(BaseModel):
    department_id: uuid.UUID | None = None
    team_id: uuid.UUID | None = None
    position_id: uuid.UUID | None = None
    employment_type: EmploymentType | None = None
    discord_user_id: str | None = Field(
        default=None,
        pattern=r"^\d{17,20}$",
        description="디스코드 사용자 ID (null이면 비움, 다른 직원과 같으면 409, G13)",
    )
    slack_member_id: str | None = Field(
        default=None,
        pattern=r"^[UW][A-Z0-9]{2,31}$",
        description="Slack 멤버 ID (null이면 비움, 다른 직원과 같으면 409, T4)",
    )
    bootcamp_ids: list[uuid.UUID] | None = Field(
        default=None, description="담당 과정 (보내면 통째로 교체, 직위가 과정 담당일 때, A89)"
    )
    cohort_ids: list[uuid.UUID] | None = Field(
        default=None, description="담당 기수 (보내면 통째로 교체, 직위가 기수 담당일 때 하나)"
    )
    is_super_admin: bool | None = Field(
        default=None,
        description="최고 관리자 켜기·끄기 (최고 관리자만, 마지막 1명은 끌 수 없음, A90)",
    )


def _sent(body: BaseModel, nullable: tuple[str, ...] = ()) -> dict[str, Any]:
    """보낸 항목만. null을 허용하지 않는 항목의 null은 보내지 않은 것으로 본다."""
    return {
        k: v
        for k, v in body.model_dump(exclude_unset=True).items()
        if v is not None or k in nullable
    }


class AcademyNames(Protocol):
    """academy `AcademyCatalog`: 담당 대상 이름 (A83)."""

    async def bootcamp_names(self, bootcamp_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, str]: ...
    async def cohort_labels(self, cohort_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, Any]: ...


def get_academy_names(request: Request) -> AcademyNames:
    return cast("AcademyNames", request.app.state.academy_catalog)


AcademyDep = Annotated[AcademyNames, Depends(get_academy_names)]


async def _employees(
    employees: list[Employee], users: UserQueries, academy: AcademyNames
) -> list[EmployeeResponse]:
    ids = [e.id for e in employees]
    found = await users.get_many([e.user_id for e in employees])
    bootcamp_staffs = await TortoiseBootcampStaffRepository().list_by_employees(ids)
    cohort_staffs = await TortoiseCohortStaffRepository().list_by_employees(ids)
    names = await academy.bootcamp_names({s.bootcamp_id for s in bootcamp_staffs})
    labels = await academy.cohort_labels({s.cohort_id for s in cohort_staffs})
    scopes = {p.id: p.data_scope for p in await TortoiseEmployeePositionRepository().list_all()}
    assignments: dict[uuid.UUID, list[EmployeeAssignmentResponse]] = {i: [] for i in ids}
    for b in bootcamp_staffs:
        assignments[b.employee_id].append(
            EmployeeAssignmentResponse(
                staff_id=b.id,
                bootcamp_id=b.bootcamp_id,
                cohort_id=None,
                bootcamp_name=names.get(b.bootcamp_id),
                cohort_number=None,
            )
        )
    for c in cohort_staffs:
        label = labels.get(c.cohort_id)
        assignments[c.employee_id].append(
            EmployeeAssignmentResponse(
                staff_id=c.id,
                bootcamp_id=None,
                cohort_id=c.cohort_id,
                bootcamp_name=label.bootcamp_name if label else None,
                cohort_number=label.cohort_number if label else None,
            )
        )
    responses = []
    for e in employees:
        user = found.get(e.user_id)
        responses.append(
            EmployeeResponse(
                id=e.id,
                user=StaffUserSummary(id=user.id, email=user.email, name=user.name)
                if user
                else None,
                department_id=e.department_id,
                team_id=e.team_id,
                position_id=e.position_id,
                employment_type=e.employment_type,
                discord_user_id=e.discord_user_id,
                slack_member_id=e.slack_member_id,
                assignments=assignments.get(e.id, []),
                is_super_admin=bool(user and user.is_super_admin),
                data_scope=scopes.get(e.position_id, DataScope.ASSIGNED),
            )
        )
    return responses


async def _impact(
    impact: OrgImpact, service: OrganizationAdminService, users: UserQueries, academy: AcademyNames
) -> OrgImpactResponse:
    departments = {d.id: d.name for d in await service.list_departments()}
    teams = {t.id: t.name for t, _ in await service.list_teams()}
    positions = {v.position.id: v.position.name for v in await service.list_positions()}
    found = await users.get_many(
        [e.user_id for e in impact.employees] + [r.user_id for r in impact.registrations]
    )
    _by_department, by_team = await service.employee_counts()
    bootcamps = await academy.bootcamp_names(impact.bootcamp_ids)

    def who(user_id: uuid.UUID) -> tuple[str, str]:
        user = found.get(user_id)
        return (user.name, user.email) if user else ("—", "—")

    employees = []
    for e in impact.employees:
        name, email = who(e.user_id)
        employees.append(
            ImpactEmployee(
                id=e.id,
                user_id=e.user_id,
                name=name,
                email=email,
                department_name=departments.get(e.department_id, "—"),
                team_name=teams.get(e.team_id) if e.team_id else None,
                position_name=positions.get(e.position_id, "—"),
            )
        )
    registrations = []
    for r in impact.registrations:
        name, email = who(r.user_id)
        registrations.append(
            ImpactRegistration(id=r.id, applicant_name=name, applicant_email=email, status=r.status)
        )
    return OrgImpactResponse(
        employees=sorted(employees, key=lambda e: e.name),
        registrations=registrations,
        teams=[
            ImpactTeam(id=t.id, name=t.name, employee_count=by_team.get(t.id, 0))
            for t in sorted(impact.teams, key=lambda t: t.name)
        ],
        bootcamps=sorted(
            (ImpactBootcamp(id=b, name=bootcamps.get(b, "—")) for b in impact.bootcamp_ids),
            key=lambda b: b.name,
        ),
    )


# ---------------------------------------------------------------- 부서
@router.get("/departments", response_model=list[DepartmentResponse])
async def list_departments(_: DepartmentReader, service: ServiceDep) -> list[DepartmentResponse]:
    """전체 부서 (이름순), 직원 수 포함 (A92)."""
    by_department, _by_team = await service.employee_counts()
    return [
        DepartmentResponse.of(d, by_department.get(d.id, 0))
        for d in await service.list_departments()
    ]


@router.post("/departments", response_model=DepartmentResponse, status_code=status.HTTP_201_CREATED)
async def create_department(
    body: DepartmentCreateRequest, admin: DepartmentManager, service: ServiceDep
) -> DepartmentResponse:
    department = await service.create_department(
        name=body.name,
        description=body.description,
        rules=body.rules,
        actor_id=admin.id,
    )
    return DepartmentResponse.of(department)


@router.patch("/departments/{department_id}", response_model=DepartmentResponse)
async def update_department(
    department_id: uuid.UUID,
    body: DepartmentUpdateRequest,
    admin: DepartmentManager,
    service: ServiceDep,
) -> DepartmentResponse:
    department = await service.update_department(
        department_id, DepartmentChanges(**_sent(body, ("rules",))), actor_id=admin.id
    )
    by_department, _by_team = await service.employee_counts()
    return DepartmentResponse.of(department, by_department.get(department.id, 0))


@router.get("/departments/{department_id}/impact", response_model=OrgImpactResponse)
async def department_impact(
    department_id: uuid.UUID,
    _: DepartmentManager,
    impact: ImpactDep,
    service: ServiceDep,
    users: UsersDep,
    academy: AcademyDep,
) -> OrgImpactResponse:
    """부서를 지울 때 영향받는 직원·운영진 가입 신청·팀 (A93). 하나라도 있으면 지울 수 없다."""
    return await _impact(await impact.of_department(department_id), service, users, academy)


@router.delete("/departments/{department_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_department(
    department_id: uuid.UUID, admin: DepartmentManager, service: ServiceDep
) -> Response:
    """팀·직원·가입 신청이 참조 중이면 409 in_use."""
    await service.delete_department(department_id, actor_id=admin.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------- 팀
@router.get("/teams", response_model=list[TeamResponse])
async def list_teams(_: DepartmentReader, service: ServiceDep) -> list[TeamResponse]:
    """전체 팀과 담당 과정 (이름순), 직원 수 포함 (A92)."""
    _by_department, by_team = await service.employee_counts()
    return [TeamResponse.of(t, ids, by_team.get(t.id, 0)) for t, ids in await service.list_teams()]


@router.post("/teams", response_model=TeamResponse, status_code=status.HTTP_201_CREATED)
async def create_team(
    body: TeamCreateRequest, admin: DepartmentManager, service: ServiceDep
) -> TeamResponse:
    team = await service.create_team(
        department_id=body.department_id,
        name=body.name,
        description=body.description,
        actor_id=admin.id,
    )
    return TeamResponse.of(team, [])


@router.patch("/teams/{team_id}", response_model=TeamResponse)
async def update_team(
    team_id: uuid.UUID, body: TeamUpdateRequest, admin: DepartmentManager, service: ServiceDep
) -> TeamResponse:
    """부서를 바꾸면 팀이 다른 부서로 옮겨 간다 (담당 과정은 그대로)."""
    team = await service.update_team(
        team_id, TeamChanges(**_sent(body, ("description",))), actor_id=admin.id
    )
    ids = next((ids for t, ids in await service.list_teams() if t.id == team.id), [])
    _by_department, by_team = await service.employee_counts()
    return TeamResponse.of(team, ids, by_team.get(team.id, 0))


@router.get("/teams/{team_id}/impact", response_model=OrgImpactResponse)
async def team_impact(
    team_id: uuid.UUID,
    _: DepartmentManager,
    impact: ImpactDep,
    service: ServiceDep,
    users: UsersDep,
    academy: AcademyDep,
) -> OrgImpactResponse:
    """팀을 지우거나 다른 부서로 옮길 때 영향받는 직원·운영진 가입 신청·담당 과정 (A93)."""
    return await _impact(await impact.of_team(team_id), service, users, academy)


@router.delete("/teams/{team_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_team(
    team_id: uuid.UUID,
    admin: DepartmentManager,
    service: ServiceDep,
    move_to_team_id: Annotated[
        uuid.UUID | None,
        Query(description="직원·가입 신청(이력 포함)·담당 과정을 옮길 팀"),
    ] = None,
) -> Response:
    """팀을 지운다. 참조가 있으면 `move_to_team_id`로 옮긴 뒤 지운다.

    옮길 팀 없이 참조가 남아 있으면 409 `team_in_use`, 같은 팀이면 422 `invalid_move_to_team`.
    """
    await service.delete_team(team_id, move_to_team_id=move_to_team_id, actor_id=admin.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.put("/bootcamps/{bootcamp_id}/team", response_model=BootcampTeamResponse)
async def set_bootcamp_team(
    bootcamp_id: uuid.UUID, body: BootcampTeamRequest, admin: DepartmentManager, service: ServiceDep
) -> BootcampTeamResponse:
    """과정의 담당 팀을 정한다 (과정당 한 팀, A62)."""
    team_id = await service.set_bootcamp_team(bootcamp_id, body.team_id, actor_id=admin.id)
    return BootcampTeamResponse(bootcamp_id=bootcamp_id, team_id=team_id)


# ---------------------------------------------------------------- 직위
@router.get("/positions", response_model=list[PositionResponse])
async def list_positions(_: PositionReader, service: ServiceDep) -> list[PositionResponse]:
    """직위 목록 (우선순위가 높은 직급부터). 직위가 곧 역할이라 권한 묶음·직원 수를 함께 준다."""
    return [PositionResponse.of(p) for p in await service.list_positions()]


@router.post("/positions", response_model=PositionResponse, status_code=status.HTTP_201_CREATED)
async def create_position(
    body: PositionCreateRequest, admin: PositionManager, service: ServiceDep
) -> PositionResponse:
    position = await service.create_position(
        name=body.name,
        priority=body.priority,
        assignment_scope=body.assignment_scope,
        data_scope=body.data_scope,
        actor_id=admin.id,
    )
    return PositionResponse.of(await service.get_position(position.id))


@router.patch("/positions/{position_id}", response_model=PositionResponse)
async def update_position(
    position_id: uuid.UUID, body: PositionUpdateRequest, admin: PositionManager, service: ServiceDep
) -> PositionResponse:
    await service.update_position(
        position_id, PositionChanges(**_sent(body, ("assignment_scope",))), actor_id=admin.id
    )
    return PositionResponse.of(await service.get_position(position_id))


@router.put("/positions/{position_id}/permissions", response_model=PositionResponse)
async def replace_position_permissions(
    position_id: uuid.UUID,
    body: PositionPermissionsRequest,
    admin: PermissionManager,
    service: ServiceDep,
) -> PositionResponse:
    """직위의 권한 묶음 교체 (A87). 조회 없이 관리·동기화·취소·마감만 있으면 422
    `permission_requires_read`, 없는 코드는 422 `permission_not_found`."""
    view = await service.replace_position_permissions(
        position_id, body.permissions, actor_id=admin.id
    )
    return PositionResponse.of(view)


@router.get("/positions/{position_id}/impact", response_model=OrgImpactResponse)
async def position_impact(
    position_id: uuid.UUID,
    _: PositionImpactReader,
    impact: ImpactDep,
    service: ServiceDep,
    users: UsersDep,
    academy: AcademyDep,
) -> OrgImpactResponse:
    """직위를 지우거나 권한·담당 방식·데이터 범위를 바꿀 때 영향받는 직원·운영진 가입 신청 (A93)."""
    return await _impact(await impact.of_position(position_id), service, users, academy)


@router.delete("/positions/{position_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_position(
    position_id: uuid.UUID, admin: PositionManager, service: ServiceDep
) -> Response:
    """직원·가입 신청이 쓰는 직위면 409 in_use."""
    await service.delete_position(position_id, actor_id=admin.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------- 직원
@router.get("/employees", response_model=list[EmployeeResponse])
async def list_employees(
    _: EmployeeReader,
    service: ServiceDep,
    users: UsersDep,
    academy: AcademyDep,
    department_id: uuid.UUID | None = None,
    team_id: uuid.UUID | None = None,
    q: Annotated[str | None, Query(max_length=50, description="이름·이메일")] = None,
) -> list[EmployeeResponse]:
    """직원 전체, 페이지 없음 (A90). 담당자 배정 화면에서 직원을 고를 때도 쓴다. 담당을 함께
    준다 (A83)."""
    employees = await service.list_employees(department_id=department_id, team_id=team_id, query=q)
    return await _employees(employees, users, academy)


@router.get("/employees/{employee_id}", response_model=EmployeeResponse)
async def get_employee(
    employee_id: uuid.UUID,
    _: EmployeeReader,
    service: ServiceDep,
    users: UsersDep,
    academy: AcademyDep,
) -> EmployeeResponse:
    return (await _employees([await service.get_employee(employee_id)], users, academy))[0]


@router.patch("/employees/{employee_id}", response_model=EmployeeResponse)
async def update_employee(
    employee_id: uuid.UUID,
    body: EmployeeUpdateRequest,
    admin: EmployeeEditor,
    checker: PermissionCheckerDep,
    service: ServiceDep,
    users: UsersDep,
    academy: AcademyDep,
    super_admins: Annotated[SuperAdminAdministration, Depends(get_super_admin_service)],
) -> EmployeeResponse:
    """소속·직위·고용 형태(org.employee.manage), 담당(staff.assignment.manage, A89), 최고
    관리자(최고 관리자만, A90)를 한 트랜잭션에서 바꾼다. 담당은 직위의 담당 방식을 따른다(422
    `invalid_staff_assignment`). 마지막 최고 관리자는 끌 수 없다(409 `last_super_admin`). 직원
    생성은 가입 승인으로만 한다."""
    sent = body.model_fields_set
    org_fields = {
        "department_id",
        "team_id",
        "position_id",
        "employment_type",
        "discord_user_id",
        "slack_member_id",
    }
    if sent & org_fields:
        await checker.require(admin.id, "org.employee.manage", PermissionTarget.global_())
    if sent & {"bootcamp_ids", "cohort_ids"}:
        await checker.require(admin.id, "staff.assignment.manage", PermissionTarget.global_())
    super_admin = body.is_super_admin if "is_super_admin" in sent else None
    if super_admin is not None and not admin.is_super_admin:
        raise PermissionDeniedError("최고 관리자만 할 수 있습니다.", code="super_admin_only")
    changes = _sent(body, ("team_id", "discord_user_id", "slack_member_id"))
    changes.pop("is_super_admin", None)
    async with UnitOfWork():
        employee = (
            await service.update_employee(
                employee_id, EmployeeChanges(**changes), actor_id=admin.id
            )
            if changes
            else await service.get_employee(employee_id)
        )
        if super_admin is not None:
            await super_admins.set(employee.user_id, super_admin, actor_id=admin.id)
    return (await _employees([employee], users, academy))[0]
