"""직원 Slack 멤버 ID (AT-3a, decisions T4): 저장·비우기·형식·중복·권한·다른 수정."""

from datetime import UTC, datetime

import pytest
from httpx import AsyncClient

from app.cli import create_super_admin
from app.contexts.identity.domain.entities import User
from app.contexts.identity.infrastructure.repositories import TortoiseUserRepository
from app.contexts.organization.domain.enums import EmploymentType
from app.contexts.organization.infrastructure.models import EmployeeModel
from app.core.config import Settings
from app.core.security import JWTService
from tests.factories.access import give_permissions
from tests.factories.organization import create_employee
from tests.factories.staff_review import create_applicant

pytestmark = pytest.mark.api

SLACK_ID = "U012ABCDEF"


def bearer(settings: Settings, user: User) -> dict[str, str]:
    token, _ = JWTService(settings).encode(str(user.id), "access", now=datetime.now(UTC))
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
async def admin(settings: Settings) -> dict[str, str]:
    result = await create_super_admin("boss@nextrunners.co.kr", settings=settings)
    return bearer(settings, result.user)


async def test_save_clear_format_and_taken(client: AsyncClient, admin: dict[str, str]) -> None:
    a, b = await create_employee(), await create_employee()
    url = f"/api/v1/admin/employees/{a.id}"

    saved = await client.patch(url, json={"slack_member_id": SLACK_ID}, headers=admin)
    assert saved.status_code == 200, saved.text
    assert saved.json()["slack_member_id"] == SLACK_ID
    listed = (await client.get("/api/v1/admin/employees", headers=admin)).json()
    assert {e["id"]: e["slack_member_id"] for e in listed}[str(a.id)] == SLACK_ID

    # 다른 수정은 칸을 바꾸지 않는다
    other = await client.patch(
        url, json={"employment_type": EmploymentType.CONTRACT.value}, headers=admin
    )
    assert other.json()["slack_member_id"] == SLACK_ID

    taken = await client.patch(
        f"/api/v1/admin/employees/{b.id}", json={"slack_member_id": SLACK_ID}, headers=admin
    )
    assert taken.status_code == 409
    assert taken.json()["error"]["code"] == "employee_slack_id_taken"
    # 자기 자신에게 같은 값은 된다
    assert (
        await client.patch(url, json={"slack_member_id": SLACK_ID}, headers=admin)
    ).status_code == 200

    for bad in ("abc", "C012ABCDEF", "U", "u012abcdef"):
        response = await client.patch(url, json={"slack_member_id": bad}, headers=admin)
        assert response.status_code == 422, bad

    cleared = await client.patch(url, json={"slack_member_id": None}, headers=admin)
    assert cleared.json()["slack_member_id"] is None
    assert (await EmployeeModel.get(id=a.id)).slack_member_id is None


async def test_requires_employee_manage(client: AsyncClient, settings: Settings) -> None:
    employee = await create_employee()
    user = await create_applicant()
    user.approve(now=datetime.now(UTC))
    await TortoiseUserRepository().save(user)
    await give_permissions(user.id, {"staff.assignment.manage"}, all_data=True)
    response = await client.patch(
        f"/api/v1/admin/employees/{employee.id}",
        json={"slack_member_id": SLACK_ID},
        headers=bearer(settings, user),
    )
    assert response.status_code == 403
