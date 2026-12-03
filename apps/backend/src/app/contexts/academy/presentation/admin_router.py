"""학사 마스터 관리 API (HRD 과정·회차, 운영과정, 기수). 권한: org.manage (전체 범위).

PATCH는 보낸 필드만 바꾼다(null을 보내면 그 값을 비운다). 소속 FK는 바꿀 수 없다.
"""

import uuid
from collections import Counter
from datetime import date
from typing import Annotated, Any, Literal, cast

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field

from app.contexts.academy.application.academy_admin import AcademyAdminService
from app.contexts.academy.application.cohort_summary import CohortSummary, CohortSummaryReader
from app.contexts.academy.domain.entities import (
    Bootcamp,
    Cohort,
    HrdNetBootcamp,
    HrdNetBootcampCohort,
)
from app.contexts.academy.domain.enums import (
    CohortStatus,
    DayNightSeType,
    HRDNetTrainType,
    WeekendSeType,
)
from app.contexts.academy.infrastructure.models import (
    BootcampModel,
    CohortModel,
    HrdNetBootcampCohortModel,
    HrdNetBootcampModel,
)
from app.contexts.academy.infrastructure.repositories import (
    TortoiseBootcampRepository,
    TortoiseCohortRepository,
    TortoiseHrdNetBootcampCohortRepository,
    TortoiseHrdNetBootcampRepository,
)
from app.contexts.access.presentation.dependencies import require_permission
from app.contexts.audit.application.recorder import AuditRecorder
from app.contexts.identity.domain.entities import User
from app.core.uow import UnitOfWork

router = APIRouter(prefix="/admin", tags=["admin-academy"])


def get_academy_admin_service(request: Request) -> AcademyAdminService:
    return AcademyAdminService(
        hrd_bootcamps=TortoiseHrdNetBootcampRepository(),
        hrd_cohorts=TortoiseHrdNetBootcampCohortRepository(),
        bootcamps=TortoiseBootcampRepository(),
        cohorts=TortoiseCohortRepository(),
        audit=cast("AuditRecorder", request.app.state.audit_recorder),
        uow=UnitOfWork(),
    )


HrdReader = Annotated[User, Depends(require_permission("academy.hrd.read"))]
HrdManager = Annotated[User, Depends(require_permission("academy.hrd.manage"))]
BootcampReader = Annotated[User, Depends(require_permission("academy.bootcamp.read"))]
BootcampManager = Annotated[User, Depends(require_permission("academy.bootcamp.manage"))]
BootcampCohortReader = Annotated[
    User, Depends(require_permission("academy.cohort.read", bootcamp_param="bootcamp_id"))
]
BootcampCohortManager = Annotated[
    User, Depends(require_permission("academy.cohort.manage", bootcamp_param="bootcamp_id"))
]
CohortReader = Annotated[
    User, Depends(require_permission("academy.cohort.read", cohort_param="cohort_id"))
]
CohortManager = Annotated[
    User, Depends(require_permission("academy.cohort.manage", cohort_param="cohort_id"))
]
ServiceDep = Annotated[AcademyAdminService, Depends(get_academy_admin_service)]
NonNegative = Annotated[int, Field(ge=0)]
SmallPositive = Annotated[int, Field(ge=1, le=32767)]


def _sent(body: BaseModel) -> dict[str, Any]:
    return body.model_dump(exclude_unset=True)


# ---------------------------------------------------------------- 스키마
class _FromEntity(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class HrdBootcampFields(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    hrd_net_id: str | None = Field(default=None, max_length=100)
    train_type: HRDNetTrainType | None = None
    ncs1_se: str | None = Field(default=None, max_length=10)
    ncs2_se: str | None = Field(default=None, max_length=10)
    ncs3_se: str | None = Field(default=None, max_length=10)
    weekend_se: WeekendSeType = WeekendSeType.WEEKDAY
    day_night_se: DayNightSeType = DayNightSeType.DAY
    total_train_fee: NonNegative | None = None
    train_fee_per_hour: NonNegative | None = None
    total_train_hours: NonNegative | None = None
    total_train_days: NonNegative | None = None


class HrdBootcampUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    hrd_net_id: str | None = Field(default=None, max_length=100)
    train_type: HRDNetTrainType | None = None
    ncs1_se: str | None = Field(default=None, max_length=10)
    ncs2_se: str | None = Field(default=None, max_length=10)
    ncs3_se: str | None = Field(default=None, max_length=10)
    weekend_se: WeekendSeType | None = None
    day_night_se: DayNightSeType | None = None
    total_train_fee: NonNegative | None = None
    train_fee_per_hour: NonNegative | None = None
    total_train_hours: NonNegative | None = None
    total_train_days: NonNegative | None = None


class HrdLinkedBootcamp(BaseModel):
    id: uuid.UUID
    name: str
    code: str


class HrdBootcampResponse(HrdBootcampFields, _FromEntity):
    id: uuid.UUID
    bootcamps: list[HrdLinkedBootcamp] = Field(
        default_factory=list, description="이 HRD 과정을 대표로 둔 운영과정 (A98)"
    )
    cohort_count: int = Field(default=0, description="회차 수 (A98)")


class HrdCohortFields(BaseModel):
    cohort_number: SmallPositive
    train_start_date: date | None = None
    train_end_date: date | None = None
    self_pay_amount: NonNegative | None = None


class HrdCohortUpdate(BaseModel):
    cohort_number: SmallPositive | None = None
    train_start_date: date | None = None
    train_end_date: date | None = None
    self_pay_amount: NonNegative | None = None


class HrdLinkedCohort(BaseModel):
    id: uuid.UUID
    bootcamp_id: uuid.UUID
    bootcamp_name: str
    cohort_number: int


class HrdCohortResponse(HrdCohortFields, _FromEntity):
    id: uuid.UUID
    hrd_net_bootcamp_id: uuid.UUID
    linked_cohorts: list[HrdLinkedCohort] = Field(
        default_factory=list, description="이 회차에 연결된 기수 (D6·A98)"
    )


async def _hrd_bootcamps_out(items: list[HrdNetBootcamp]) -> list[HrdBootcampResponse]:
    """대표로 둔 운영과정·회차 수를 붙인다 (A98)."""
    ids = [b.id for b in items]
    bootcamps = (
        await BootcampModel.filter(hrd_net_bootcamp_id__in=ids).order_by("name") if ids else []
    )
    owners = (
        await HrdNetBootcampCohortModel.filter(hrd_net_bootcamp_id__in=ids).values_list(
            "hrd_net_bootcamp_id", flat=True
        )
        if ids
        else []
    )
    counts = Counter(uuid.UUID(str(owner)) for owner in owners)
    out = []
    for b in items:
        linked = [
            HrdLinkedBootcamp(id=row.id, name=row.name, code=row.code)
            for row in bootcamps
            if row.hrd_net_bootcamp_id == b.id  # type: ignore[attr-defined]
        ]
        out.append(
            HrdBootcampResponse.model_validate(b).model_copy(
                update={"bootcamps": linked, "cohort_count": counts.get(b.id, 0)}
            )
        )
    return out


async def _hrd_cohorts_out(items: list[HrdNetBootcampCohort]) -> list[HrdCohortResponse]:
    """연결된 기수를 붙인다 (A98)."""
    ids = [c.id for c in items]
    rows = (
        await CohortModel.filter(hrd_net_cohort_id__in=ids)
        .prefetch_related("bootcamp")
        .order_by("cohort_number")
        if ids
        else []
    )
    out = []
    for c in items:
        linked = [
            HrdLinkedCohort(
                id=row.id,
                bootcamp_id=row.bootcamp.id,
                bootcamp_name=row.bootcamp.name,
                cohort_number=row.cohort_number,
            )
            for row in rows
            if row.hrd_net_cohort_id == c.id  # type: ignore[attr-defined]
        ]
        out.append(
            HrdCohortResponse.model_validate(c).model_copy(update={"linked_cohorts": linked})
        )
    return out


class BootcampCreate(BaseModel):
    hrd_net_bootcamp_id: uuid.UUID
    name: str = Field(min_length=1, max_length=50)
    code: str = Field(min_length=1, max_length=20)
    is_active: bool = True
    airtable_cohort_prefix: str | None = Field(default=None, max_length=50)


class BootcampUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=50)
    code: str | None = Field(default=None, min_length=1, max_length=20)
    is_active: bool | None = None
    airtable_cohort_prefix: str | None = Field(default=None, max_length=50)
    crm_base_id: str | None = Field(
        default=None,
        max_length=100,
        description="베이스캠프 역할부여용 CRM 모집 Base ID (app + 14자, null이면 비움, G6)",
    )
    employment_sheet_alias: str | None = Field(
        default=None, max_length=50, description="수료생 역할부여용 취업운영시트 과정명 (G6)"
    )


class BootcampResponse(_FromEntity):
    id: uuid.UUID
    hrd_net_bootcamp_id: uuid.UUID
    name: str
    code: str
    is_active: bool
    airtable_cohort_prefix: str | None
    crm_base_id: str | None = Field(default=None, description="CRM 모집 Base ID (G6)")
    employment_sheet_alias: str | None = Field(default=None, description="취업운영시트 과정명 (G6)")
    hrd_net_id: str | None = Field(default=None, description="HRD 훈련과정 ID (A97)")
    hrd_bootcamp_name: str | None = Field(default=None, description="HRD 과정 이름 (A97)")


class CohortCreate(BaseModel):
    hrd_net_cohort_id: uuid.UUID
    cohort_number: SmallPositive
    start_date: date
    end_date: date
    status: CohortStatus = CohortStatus.PLANNED
    discord_guild_id: str | None = Field(default=None, max_length=32, pattern=r"^\d+$")


class CohortUpdate(BaseModel):
    hrd_net_cohort_id: uuid.UUID | None = None
    cohort_number: SmallPositive | None = None
    start_date: date | None = None
    end_date: date | None = None
    status: CohortStatus | None = None
    discord_guild_id: str | None = Field(default=None, max_length=32, pattern=r"^\d+$")
    recruitment_start_date: date | None = Field(
        default=None, description="모집 시작일, 개강일 이전 (null이면 비움, G5)"
    )


class CohortResponse(_FromEntity):
    id: uuid.UUID
    bootcamp_id: uuid.UUID
    hrd_net_cohort_id: uuid.UUID
    cohort_number: int
    start_date: date
    end_date: date
    status: CohortStatus
    discord_guild_id: str | None
    recruitment_start_date: date | None = Field(default=None, description="모집 시작일 (G5)")
    hrd_net_id: str | None = Field(default=None, description="연결된 HRD 회차의 훈련과정 ID (A97)")
    hrd_cohort_number: int | None = Field(default=None, description="HRD 회차 번호 (A97)")


async def _bootcamps_out(bootcamps: list[Bootcamp]) -> list[BootcampResponse]:
    """HRD 훈련과정 ID·이름을 붙인다 (A97)."""
    ids = {b.hrd_net_bootcamp_id for b in bootcamps}
    hrd = {row.id: row for row in await HrdNetBootcampModel.filter(id__in=ids)} if ids else {}
    out = []
    for b in bootcamps:
        row = hrd.get(b.hrd_net_bootcamp_id)
        out.append(
            BootcampResponse.model_validate(b).model_copy(
                update={
                    "hrd_net_id": row.hrd_net_id if row else None,
                    "hrd_bootcamp_name": row.name if row else None,
                }
            )
        )
    return out


async def _cohorts_out(cohorts: list[Cohort]) -> list[CohortResponse]:
    """HRD 훈련과정 ID·회차 번호를 붙인다 (A97)."""
    ids = {c.hrd_net_cohort_id for c in cohorts}
    rows = (
        await HrdNetBootcampCohortModel.filter(id__in=ids).prefetch_related("hrd_net_bootcamp")
        if ids
        else []
    )
    hrd = {row.id: row for row in rows}
    out = []
    for c in cohorts:
        row = hrd.get(c.hrd_net_cohort_id)
        out.append(
            CohortResponse.model_validate(c).model_copy(
                update={
                    "hrd_net_id": row.hrd_net_bootcamp.hrd_net_id if row else None,
                    "hrd_cohort_number": row.cohort_number if row else None,
                }
            )
        )
    return out


def _not_null(changes: dict[str, Any], *fields: str) -> dict[str, Any]:
    """비울 수 없는 필드에 null을 보내면 무시한다 (선택 필드처럼 다룬다)."""
    return {k: v for k, v in changes.items() if not (k in fields and v is None)}


# ---------------------------------------------------------------- HRD 과정
@router.get("/hrd-bootcamps", response_model=list[HrdBootcampResponse])
async def list_hrd_bootcamps(_: HrdReader, service: ServiceDep) -> list[HrdBootcampResponse]:
    return await _hrd_bootcamps_out(list(await service.list_hrd_bootcamps()))


@router.post(
    "/hrd-bootcamps", response_model=HrdBootcampResponse, status_code=status.HTTP_201_CREATED
)
async def create_hrd_bootcamp(
    body: HrdBootcampFields, admin: HrdManager, service: ServiceDep
) -> HrdBootcampResponse:
    created = await service.create_hrd_bootcamp(body.model_dump(), actor_id=admin.id)
    return (await _hrd_bootcamps_out([created]))[0]


@router.get("/hrd-bootcamps/{hrd_bootcamp_id}", response_model=HrdBootcampResponse)
async def get_hrd_bootcamp(
    hrd_bootcamp_id: uuid.UUID, _: HrdReader, service: ServiceDep
) -> HrdBootcampResponse:
    return (await _hrd_bootcamps_out([await service.get_hrd_bootcamp(hrd_bootcamp_id)]))[0]


@router.patch("/hrd-bootcamps/{hrd_bootcamp_id}", response_model=HrdBootcampResponse)
async def update_hrd_bootcamp(
    hrd_bootcamp_id: uuid.UUID, body: HrdBootcampUpdate, admin: HrdManager, service: ServiceDep
) -> HrdBootcampResponse:
    changes = _not_null(_sent(body), "name", "weekend_se", "day_night_se")
    updated = await service.update_hrd_bootcamp(hrd_bootcamp_id, changes, actor_id=admin.id)
    return (await _hrd_bootcamps_out([updated]))[0]


@router.delete("/hrd-bootcamps/{hrd_bootcamp_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_hrd_bootcamp(
    hrd_bootcamp_id: uuid.UUID, admin: HrdManager, service: ServiceDep
) -> Response:
    """운영과정·HRD 회차가 참조 중이면 409 in_use."""
    await service.delete_hrd_bootcamp(hrd_bootcamp_id, actor_id=admin.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------- HRD 회차
@router.get("/hrd-bootcamps/{hrd_bootcamp_id}/cohorts", response_model=list[HrdCohortResponse])
async def list_hrd_cohorts(
    hrd_bootcamp_id: uuid.UUID, _: HrdReader, service: ServiceDep
) -> list[HrdCohortResponse]:
    return await _hrd_cohorts_out(list(await service.list_hrd_cohorts(hrd_bootcamp_id)))


@router.post(
    "/hrd-bootcamps/{hrd_bootcamp_id}/cohorts",
    response_model=HrdCohortResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_hrd_cohort(
    hrd_bootcamp_id: uuid.UUID, body: HrdCohortFields, admin: HrdManager, service: ServiceDep
) -> HrdCohortResponse:
    created = await service.create_hrd_cohort(hrd_bootcamp_id, body.model_dump(), actor_id=admin.id)
    return (await _hrd_cohorts_out([created]))[0]


@router.patch("/hrd-cohorts/{hrd_cohort_id}", response_model=HrdCohortResponse)
async def update_hrd_cohort(
    hrd_cohort_id: uuid.UUID, body: HrdCohortUpdate, admin: HrdManager, service: ServiceDep
) -> HrdCohortResponse:
    changes = _not_null(_sent(body), "cohort_number")
    updated = await service.update_hrd_cohort(hrd_cohort_id, changes, actor_id=admin.id)
    return (await _hrd_cohorts_out([updated]))[0]


@router.delete("/hrd-cohorts/{hrd_cohort_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_hrd_cohort(
    hrd_cohort_id: uuid.UUID, admin: HrdManager, service: ServiceDep
) -> Response:
    """기수가 참조 중이면 409 in_use."""
    await service.delete_hrd_cohort(hrd_cohort_id, actor_id=admin.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------- 운영과정
@router.get("/bootcamps", response_model=list[BootcampResponse])
async def list_bootcamps(
    _: BootcampReader, service: ServiceDep, include_inactive: bool = False
) -> list[BootcampResponse]:
    """운영과정 목록. 기본은 활성 과정만."""
    bootcamps = await service.list_bootcamps(include_inactive=include_inactive)
    return await _bootcamps_out(list(bootcamps))


@router.post("/bootcamps", response_model=BootcampResponse, status_code=status.HTTP_201_CREATED)
async def create_bootcamp(
    body: BootcampCreate, admin: BootcampManager, service: ServiceDep
) -> BootcampResponse:
    created = await service.create_bootcamp(body.model_dump(), actor_id=admin.id)
    return (await _bootcamps_out([created]))[0]


@router.get("/bootcamps/{bootcamp_id}", response_model=BootcampResponse)
async def get_bootcamp(
    bootcamp_id: uuid.UUID, _: BootcampReader, service: ServiceDep
) -> BootcampResponse:
    return (await _bootcamps_out([await service.get_bootcamp(bootcamp_id)]))[0]


@router.patch("/bootcamps/{bootcamp_id}", response_model=BootcampResponse)
async def update_bootcamp(
    bootcamp_id: uuid.UUID, body: BootcampUpdate, admin: BootcampManager, service: ServiceDep
) -> BootcampResponse:
    """이름·코드·활성 여부·Airtable 기수 별칭. 운영을 멈출 때는 삭제 대신 is_active=false.

    airtable_cohort_prefix를 null로 보내면 명단 동기화 대상에서 뺀다.
    """
    changes = _not_null(_sent(body), "name", "code", "is_active")
    updated = await service.update_bootcamp(bootcamp_id, changes, actor_id=admin.id)
    return (await _bootcamps_out([updated]))[0]


@router.delete("/bootcamps/{bootcamp_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_bootcamp(
    bootcamp_id: uuid.UUID, admin: BootcampManager, service: ServiceDep
) -> Response:
    """기수·담당자가 있으면 409 in_use."""
    await service.delete_bootcamp(bootcamp_id, actor_id=admin.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------- 기수
@router.get("/bootcamps/{bootcamp_id}/cohorts", response_model=list[CohortResponse])
async def list_cohorts(
    bootcamp_id: uuid.UUID, _: BootcampCohortReader, service: ServiceDep
) -> list[CohortResponse]:
    return await _cohorts_out(await service.list_cohorts(bootcamp_id))


@router.post(
    "/bootcamps/{bootcamp_id}/cohorts",
    response_model=CohortResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_cohort(
    bootcamp_id: uuid.UUID, body: CohortCreate, admin: BootcampCohortManager, service: ServiceDep
) -> CohortResponse:
    """기수는 HRD 회차에 연결한다 (운영과정의 대표 HRD 과정과 달라도 된다, decisions D6)."""
    created = await service.create_cohort(bootcamp_id, body.model_dump(), actor_id=admin.id)
    return (await _cohorts_out([created]))[0]


@router.get("/cohorts/{cohort_id}", response_model=CohortResponse)
async def get_cohort(cohort_id: uuid.UUID, _: CohortReader, service: ServiceDep) -> CohortResponse:
    return (await _cohorts_out([await service.get_cohort(cohort_id)]))[0]


class CohortStudentCountsResponse(BaseModel):
    total: int
    linked: int = Field(description="가입해 회원과 연결된 수강생")
    by_status: dict[str, int] = Field(description="수강 상태(EnrollmentStatus)별 수")


class CohortSummaryMentorResponse(BaseModel):
    mentor_id: uuid.UUID
    name: str
    start_date: date


class CohortSummaryStaffResponse(BaseModel):
    employee_id: uuid.UUID
    name: str
    position_name: str | None
    scope: Literal["COHORT", "COURSE"] = Field(description="기수 담당 / 과정 담당")


class CohortSummaryResponse(BaseModel):
    students: CohortStudentCountsResponse
    mentors: list[CohortSummaryMentorResponse]
    staff: list[CohortSummaryStaffResponse]

    @classmethod
    def of(cls, s: CohortSummary) -> "CohortSummaryResponse":
        return cls(
            students=CohortStudentCountsResponse(
                total=s.students.total, linked=s.students.linked, by_status=s.students.by_status
            ),
            mentors=[
                CohortSummaryMentorResponse(
                    mentor_id=m.mentor_id, name=m.name, start_date=m.start_date
                )
                for m in s.mentors
            ],
            staff=[
                CohortSummaryStaffResponse(
                    employee_id=x.employee_id,
                    name=x.name,
                    position_name=x.position_name,
                    scope=x.scope,
                )
                for x in s.staff
            ],
        )


@router.get("/cohorts/{cohort_id}/summary", response_model=CohortSummaryResponse)
async def get_cohort_summary(
    cohort_id: uuid.UUID, _: CohortReader, service: ServiceDep, request: Request
) -> CohortSummaryResponse:
    """수강생 상태별 인원·활성 배정 멘토·담당자(기수·과정 담당) (A96)."""
    cohort = await service.get_cohort(cohort_id)
    reader = cast("CohortSummaryReader", request.app.state.cohort_summary)
    return CohortSummaryResponse.of(await reader.summary_of(cohort.id, cohort.bootcamp_id))


@router.patch("/cohorts/{cohort_id}", response_model=CohortResponse)
async def update_cohort(
    cohort_id: uuid.UUID, body: CohortUpdate, admin: CohortManager, service: ServiceDep
) -> CohortResponse:
    changes = _not_null(
        _sent(body), "hrd_net_cohort_id", "cohort_number", "start_date", "end_date", "status"
    )
    updated = await service.update_cohort(cohort_id, changes, actor_id=admin.id)
    return (await _cohorts_out([updated]))[0]


@router.delete("/cohorts/{cohort_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_cohort(
    cohort_id: uuid.UUID, admin: CohortManager, service: ServiceDep
) -> Response:
    """수강생·담당자가 있으면 409 in_use. 운영이 끝나면 상태를 ENDED·ARCHIVED로 바꾼다."""
    await service.delete_cohort(cohort_id, actor_id=admin.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
