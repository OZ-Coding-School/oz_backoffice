"""운영진 휴가 신청 API (VA-3a, decisions V7·V13·V14). 실제 DB, 파일 저장소는 가짜."""

from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from app.contexts.academy.domain.entities import Cohort
from app.contexts.audit.infrastructure.models import AuditLogModel
from app.contexts.identity.domain.entities import User
from app.contexts.identity.infrastructure.repositories import TortoiseUserRepository
from app.core.clock import FixedClock
from app.core.config import Settings
from tests.api.test_my_vacations import NOW, _student, _submit, bearer
from tests.factories.academy import create_cohort
from tests.factories.access import give_permissions
from tests.factories.staff_review import create_applicant
from tests.fakes.educator import FakeFileStorage

pytestmark = pytest.mark.api

READ = "attendance.vacation.read"
MANAGE = "attendance.vacation.manage"


def url(cohort: Cohort, suffix: str = "") -> str:
    return f"/api/v1/admin/cohorts/{cohort.id}/vacations{suffix}"


@pytest.fixture
def storage(app: FastAPI) -> FakeFileStorage:
    app.state.clock = FixedClock(NOW)
    fake = FakeFileStorage()
    app.state.storage = fake
    return fake


async def _staff(
    settings: Settings, cohort: Cohort, *codes: str, name: str = "운영진"
) -> tuple[User, dict[str, str]]:
    user = await create_applicant()
    user.approve(now=datetime.now(UTC))
    user.name = name
    await TortoiseUserRepository().save(user)
    await give_permissions(user.id, set(codes), cohort_ids=(cohort.id,))
    return user, bearer(settings, user)


async def _request(
    client: AsyncClient, settings: Settings, cohort: Cohort, start: str, end: str
) -> dict[str, Any]:
    """수강생 한 명을 만들어 신청하고, 응답에 그 수강생 헤더를 `_headers`로 붙인다."""
    headers = bearer(settings, await _student(cohort))
    code, body = await _submit(client, headers, cohort, start, end)
    assert code == 201, body
    return {**body, "_headers": headers}


async def test_list_counts_and_permissions(
    client: AsyncClient, settings: Settings, storage: FakeFileStorage
) -> None:
    cohort = await create_cohort("VA")
    other_cohort = await create_cohort("VB")
    first = await _request(client, settings, cohort, "2027-01-05", "2027-01-06")
    second = await _request(client, settings, cohort, "2027-01-07", "2027-01-07")
    elsewhere = await _request(client, settings, other_cohort, "2027-01-05", "2027-01-05")
    _, reader = await _staff(settings, cohort, READ)
    _, outsider = await _staff(settings, other_cohort, READ, MANAGE)

    assert (await client.get(url(cohort))).status_code == 401
    assert (await client.get(url(cohort), headers=outsider)).status_code == 403
    page = await client.get(url(cohort, "?limit=1"), headers=reader)
    assert page.status_code == 200, page.text
    body = page.json()
    assert [i["id"] for i in body["items"]] == [second["id"]]
    assert body["items"][0]["student"]["name"] == "김오즈"
    assert body["counts"] == {"PENDING": 2, "APPROVED": 0, "REJECTED": 0, "CANCELED": 0}
    rest = await client.get(url(cohort, f"?cursor={body['next_cursor']}"), headers=reader)
    assert [i["id"] for i in rest.json()["items"]] == [first["id"]]
    filtered = await client.get(url(cohort, "?status=APPROVED&status=REJECTED"), headers=reader)
    assert filtered.json()["items"] == []

    one = await client.get(url(cohort, f"/{first['id']}"), headers=reader)
    assert (one.json()["day_count"], one.json()["hrd_pending"]) == (2, False)
    # 다른 기수의 신청은 이 기수 경로로 볼 수 없다
    assert (await client.get(url(cohort, f"/{elsewhere['id']}"), headers=reader)).status_code == 404
    link = await client.post(url(cohort, f"/{first['id']}/pdf-link"), headers=reader)
    assert link.status_code == 200
    # 조회 권한만으로는 처리할 수 없다
    assert (
        await client.post(url(cohort, f"/{first['id']}/approve"), headers=reader)
    ).status_code == 403


async def test_approve_reject_cancel_and_hrd(
    client: AsyncClient, settings: Settings, storage: FakeFileStorage
) -> None:
    cohort = await create_cohort("VC")
    first = await _request(client, settings, cohort, "2027-01-05", "2027-01-06")
    second = await _request(client, settings, cohort, "2027-01-07", "2027-01-07")
    _, manager = await _staff(settings, cohort, READ, MANAGE, name="박매니저")

    no_reason = await client.post(
        url(cohort, f"/{second['id']}/reject"), headers=manager, json={"reason": " "}
    )
    assert no_reason.json()["error"]["code"] == "vacation_reject_reason_required"
    rejected = await client.post(
        url(cohort, f"/{second['id']}/reject"), headers=manager, json={"reason": "증빙 없음"}
    )
    assert rejected.status_code == 200, rejected.text
    assert (rejected.json()["status"], rejected.json()["decided_by_name"]) == (
        "REJECTED",
        "박매니저",
    )
    again = await client.post(url(cohort, f"/{second['id']}/approve"), headers=manager)
    assert (again.status_code, again.json()["error"]["code"]) == (409, "vacation_not_pending")

    early_hrd = await client.post(url(cohort, f"/{first['id']}/hrd-processed"), headers=manager)
    assert early_hrd.json()["error"]["code"] == "vacation_not_approved"
    approved = await client.post(url(cohort, f"/{first['id']}/approve"), headers=manager)
    assert (approved.json()["status"], approved.json()["hrd_pending"]) == ("APPROVED", True)
    hrd = await client.post(url(cohort, f"/{first['id']}/hrd-processed"), headers=manager)
    assert (hrd.json()["hrd_processed_by_name"], hrd.json()["hrd_pending"]) == ("박매니저", False)
    twice = await client.post(url(cohort, f"/{first['id']}/hrd-processed"), headers=manager)
    assert twice.json()["error"]["code"] == "vacation_hrd_already_processed"

    cancel = url(cohort, f"/{first['id']}/cancel")
    missing = await client.post(cancel, headers=manager, json={"dates": ["2027-01-06"]})
    assert missing.status_code == 422  # 사유 필수
    canceled = await client.post(
        cancel, headers=manager, json={"dates": ["2027-01-06"], "reason": "수강생 요청"}
    )
    assert canceled.status_code == 200, canceled.text
    cancellation = canceled.json()["cancellations"][0]
    assert cancellation["canceled_by_staff"] is True
    assert (cancellation["reason"], cancellation["canceled_by_name"]) == ("수강생 요청", "박매니저")
    assert (cancellation["requires_hrd"], cancellation["refund_pending"]) == (True, True)
    assert canceled.json()["hrd_pending"] is True

    done = await client.post(
        url(cohort, f"/{first['id']}/cancellations/{cancellation['id']}/hrd-processed"),
        headers=manager,
    )
    assert done.status_code == 200, done.text
    assert done.json()["cancellations"][0]["refund_pending"] is False
    assert done.json()["hrd_pending"] is False

    logs = await AuditLogModel.filter(target_type="vacation_request")
    actions = {log.action for log in logs}
    assert actions == {
        "attendance.vacation.reject",
        "attendance.vacation.approve",
        "attendance.vacation.hrd_process",
        "attendance.vacation.cancel",
        "attendance.vacation.cancellation_hrd_process",
    }

    # 수강생 응답에도 운영진 취소와 사유가 보인다
    mine = await client.get(f"/api/v1/me/vacations/{first['id']}", headers=first["_headers"])
    shown = mine.json()["cancellations"][0]
    assert (shown["canceled_by_staff"], shown["reason"]) == (True, "수강생 요청")
