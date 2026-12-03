"""역할부여 명단 (DB-11a, decisions G21): 과정-기수는 students, 베이스캠프는 CRM Base."""

from typing import Any

import pytest

from app.composition.discord_role_roster import (
    DiscordGraduateRoster,
    DiscordRoleRoster,
    selection_formula,
)
from app.contexts.academy.domain.enums import EnrollmentStatus, StudentStatus
from app.contexts.academy.infrastructure.repositories import TortoiseStudentRepository
from app.contexts.discord.domain.role_automation import RosterUnavailableError
from app.integrations.airtable.client import AirtableError, AirtableRecord
from tests.factories.academy import create_cohort, make_student

pytestmark = pytest.mark.integration


class FakeAirtable:
    def __init__(self, records: list[AirtableRecord] | None = None) -> None:
        self.records = records or []
        self.calls: list[tuple[str, Any]] = []
        self.error: AirtableError | None = None

    async def list_records(
        self, table: str, *, formula: str | None = None, fields: list[str] | None = None
    ) -> list[AirtableRecord]:
        self.calls.append(("list", (table, formula, fields)))
        if self.error:
            raise self.error
        return self.records

    async def update_records(self, table: str, updates: list[tuple[str, dict[str, Any]]]) -> None:
        self.calls.append(("update", (table, updates)))


def _roster(fake: FakeAirtable, bases: list[str]) -> DiscordRoleRoster:
    def client(base_id: str) -> Any:
        bases.append(base_id)
        return fake

    return DiscordRoleRoster(token="pat", client=client)


async def test_course_students_skip_excluded_enrollments() -> None:
    cohort = await create_cohort()
    other = await create_cohort()
    repo = TortoiseStudentRepository()
    rows = [
        make_student(cohort_id=cohort.id, name=" 홍길동 "),
        make_student(cohort_id=cohort.id, name="수료생", status=EnrollmentStatus.COMPLETED),
        make_student(cohort_id=cohort.id, name="중도", status=EnrollmentStatus.DROPPED),
        make_student(cohort_id=cohort.id, name="이동", status=EnrollmentStatus.TRANSFERRED),
        make_student(cohort_id=cohort.id, name="철회", hrd_net_status=StudentStatus.WITHDRAWAL),
        make_student(cohort_id=cohort.id, name="제적", hrd_net_status=StudentStatus.EXPELLED),
        make_student(cohort_id=cohort.id, name="삭제", is_removed_in_source=True),
        make_student(cohort_id=other.id, name="다른기수"),
    ]
    for row in rows:
        await repo.add(row)

    names = await _roster(FakeAirtable(), []).course_students(cohort.id)

    assert names == {"홍길동": [], "수료생": []}


async def test_basecamp_students_and_mark() -> None:
    fake = FakeAirtable(
        [
            AirtableRecord("rec1", {"이름": ["홍길동"], "기수": 3}),
            AirtableRecord("rec2", {"이름": "김철수", "디코": True}),  # 이미 체크
            AirtableRecord("rec3", {"이름": "홍길동"}),  # 같은 이름 두 레코드
            AirtableRecord("rec4", {}),
        ]
    )
    bases: list[str] = []
    roster = _roster(fake, bases)

    students = await roster.basecamp_students("appCrm", 3)
    await roster.mark_discord_joined("appCrm", ["rec1", "rec3"])

    assert students == {"홍길동": ["rec1", "rec3"], "김철수": []}
    assert bases == ["appCrm", "appCrm"]
    assert fake.calls[0] == ("list", ("최종선발", selection_formula(3), ["이름", "기수", "디코"]))
    assert fake.calls[1] == (
        "update",
        ("최종선발", [("rec1", {"디코": True}), ("rec3", {"디코": True})]),
    )
    assert selection_formula(3).startswith("AND({기수}=3, NOT(OR({현재상태}='미달', ")

    fake.error = AirtableError("Airtable 요청이 실패했습니다 (HTTP 401).")
    with pytest.raises(RosterUnavailableError, match="401"):
        await roster.basecamp_students("appCrm", 3)


async def test_graduates_are_completed_enrollments_without_early_employment() -> None:
    cohort = await create_cohort(code="AH", cohort_number=6)
    repo = TortoiseStudentRepository()
    rows = [
        make_student(cohort_id=cohort.id, name="수료", status=EnrollmentStatus.COMPLETED),
        make_student(cohort_id=cohort.id, name="HRD수료", hrd_net_status=StudentStatus.COMPLETED),
        make_student(
            cohort_id=cohort.id, name="80%", hrd_net_status=StudentStatus.COMPLETED_80_PERCENT
        ),
        make_student(
            cohort_id=cohort.id,
            name="수료후취업",
            hrd_net_status=StudentStatus.COMPLETED_AND_EMPLOYED,
        ),
        make_student(
            cohort_id=cohort.id,
            name="조기취업",
            status=EnrollmentStatus.COMPLETED,
            hrd_net_status=StudentStatus.EARLY_EMPLOYED,
        ),
        make_student(
            cohort_id=cohort.id,
            name="조기취업2",
            status=EnrollmentStatus.EARLY_EMPLOYED,
            hrd_net_status=StudentStatus.COMPLETED,
        ),
        make_student(cohort_id=cohort.id, name="수강중"),
        make_student(
            cohort_id=cohort.id,
            name="삭제",
            status=EnrollmentStatus.COMPLETED,
            is_removed_in_source=True,
        ),
    ]
    for row in rows:
        await repo.add(row)

    graduates = await DiscordGraduateRoster().graduates()

    assert sorted(g.name for g in graduates) == sorted(["수료", "HRD수료", "80%", "수료후취업"])
    first = graduates[0]
    assert (first.course_code, first.cohort_number, first.cohort_end) == (
        "AH",
        6,
        cohort.end_date,
    )
