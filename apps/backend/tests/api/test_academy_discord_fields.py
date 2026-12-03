"""학사 과정·기수의 디스코드 칸 (DB-2, decisions G5·G6): 응답·수정·검사·권한."""

from datetime import UTC, date, datetime

import pytest
from httpx import AsyncClient

from app.cli import create_super_admin
from app.contexts.academy.infrastructure.models import CohortModel
from app.contexts.identity.domain.entities import User
from app.contexts.identity.infrastructure.repositories import TortoiseUserRepository
from app.core.config import Settings
from app.core.security import JWTService
from tests.factories.academy import create_cohort
from tests.factories.access import give_permissions
from tests.factories.staff_review import create_applicant

pytestmark = pytest.mark.api

API = "/api/v1/admin"
BASE_ID = "appABCDEFGHIJKLMN"


def bearer(settings: Settings, user: User) -> dict[str, str]:
    token, _ = JWTService(settings).encode(str(user.id), "access", now=datetime.now(UTC))
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
async def admin(settings: Settings) -> dict[str, str]:
    result = await create_super_admin("boss@nextrunners.co.kr", settings=settings)
    return bearer(settings, result.user)


async def test_bootcamp_fields_save_clear_and_check(
    client: AsyncClient, admin: dict[str, str]
) -> None:
    cohort = await create_cohort()
    path = f"{API}/bootcamps/{cohort.bootcamp_id}"
    before = (await client.get(path, headers=admin)).json()
    assert before["crm_base_id"] is None
    assert "employment_sheet_alias" not in before  # G24: 칸을 없앴다

    saved = await client.patch(path, json={"crm_base_id": f" {BASE_ID} "}, headers=admin)
    assert saved.status_code == 200, saved.text
    assert saved.json()["crm_base_id"] == BASE_ID
    listed = (await client.get(f"{API}/bootcamps", headers=admin)).json()
    assert listed[0]["crm_base_id"] == BASE_ID

    # 보내지 않은 칸은 그대로, null은 비움
    kept = await client.patch(path, json={"is_active": True}, headers=admin)
    assert kept.json()["crm_base_id"] == BASE_ID
    cleared = await client.patch(path, json={"crm_base_id": None}, headers=admin)
    assert cleared.json()["crm_base_id"] is None

    for bad in ("app123", "base12345678901234", "appABCDEFGHIJKLM!"):
        response = await client.patch(path, json={"crm_base_id": bad}, headers=admin)
        assert response.status_code == 422, bad
        assert response.json()["error"]["code"] == "invalid_bootcamp"


async def test_recruitment_start_date(client: AsyncClient, admin: dict[str, str]) -> None:
    cohort = await create_cohort()  # 개강 2026-11-01
    path = f"{API}/cohorts/{cohort.id}"
    assert (await client.get(path, headers=admin)).json()["recruitment_start_date"] is None

    saved = await client.patch(path, json={"recruitment_start_date": "2026-11-01"}, headers=admin)
    assert saved.status_code == 200, saved.text  # 개강일과 같아도 된다
    assert saved.json()["recruitment_start_date"] == "2026-11-01"
    listed = (
        await client.get(f"{API}/bootcamps/{cohort.bootcamp_id}/cohorts", headers=admin)
    ).json()
    assert listed[0]["recruitment_start_date"] == "2026-11-01"

    late = await client.patch(path, json={"recruitment_start_date": "2026-11-02"}, headers=admin)
    assert late.status_code == 422
    assert late.json()["error"]["code"] == "invalid_cohort"
    # 개강일만 앞당겨 모집 시작일보다 앞서게 해도 막는다
    earlier = await client.patch(path, json={"start_date": "2026-10-31"}, headers=admin)
    assert earlier.status_code == 422

    cleared = await client.patch(path, json={"recruitment_start_date": None}, headers=admin)
    assert cleared.json()["recruitment_start_date"] is None
    assert (
        await client.patch(path, json={"start_date": "2026-10-31"}, headers=admin)
    ).status_code == 200


async def test_other_updates_keep_new_fields(client: AsyncClient, admin: dict[str, str]) -> None:
    """기존 수정(상태 등)은 새 칸을 바꾸지 않는다 (T13·G10)."""
    cohort = await create_cohort()
    await CohortModel.filter(id=cohort.id).update(recruitment_start_date=date(2026, 9, 1))
    response = await client.patch(
        f"{API}/cohorts/{cohort.id}", json={"status": "ONGOING"}, headers=admin
    )
    assert response.status_code == 200, response.text
    assert response.json()["recruitment_start_date"] == "2026-09-01"


async def test_permissions(client: AsyncClient, settings: Settings) -> None:
    cohort = await create_cohort()
    user = await create_applicant()
    user.approve(now=datetime.now(UTC))
    await TortoiseUserRepository().save(user)
    await give_permissions(user.id, {"academy.cohort.read"}, cohort_ids=(cohort.id,))
    reader = bearer(settings, user)
    assert (
        await client.patch(
            f"{API}/cohorts/{cohort.id}", json={"recruitment_start_date": None}, headers=reader
        )
    ).status_code == 403
    assert (
        await client.patch(
            f"{API}/bootcamps/{cohort.bootcamp_id}", json={"crm_base_id": None}, headers=reader
        )
    ).status_code == 403
