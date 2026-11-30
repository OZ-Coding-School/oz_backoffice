"""멘토링 팀 API (실제 DB, A39)."""

from datetime import UTC, datetime
from typing import Any

import pytest
from httpx import AsyncClient

from app.cli import create_super_admin
from app.contexts.academy.domain.enums import EnrollmentStatus
from app.contexts.academy.infrastructure.repositories import TortoiseStudentRepository
from app.contexts.educator.domain.enums import DisplayNamePreference
from app.contexts.identity.domain.entities import User
from app.contexts.identity.infrastructure.repositories import TortoiseUserRepository
from app.core.config import Settings
from app.core.security import JWTService
from tests.factories.academy import create_cohort, make_student
from tests.factories.access import ASSISTANT, give_role
from tests.factories.educator import create_mentor, create_mentor_contract, create_user
from tests.factories.staff_review import create_applicant

pytestmark = pytest.mark.api


def bearer(settings: Settings, user: User) -> dict[str, str]:
    token, _ = JWTService(settings).encode(str(user.id), "access", now=datetime.now(UTC))
    return {"Authorization": f"Bearer {token}"}


async def _approved(**overrides: Any) -> User:
    user = await create_user(**overrides)
    user.approve(now=datetime.now(UTC))
    await TortoiseUserRepository().save(user)
    return user


async def _setup(client: AsyncClient, settings: Settings) -> dict[str, Any]:
    admin = bearer(
        settings, (await create_super_admin("boss@nextrunners.co.kr", settings=settings)).user
    )
    cohort = await create_cohort()
    api = f"/api/v1/admin/cohorts/{cohort.id}"
    mentor_user = await _approved(name="김멘토")
    mentor = await create_mentor(
        mentor_user, nickname="멘토K", display_name_preference=DisplayNamePreference.NICKNAME
    )
    await client.post(
        f"{api}/mentor-assignments",
        json={
            "mentor_id": str(mentor.id),
            "start_date": "2026-11-01",
            "contract_id": str(
                (
                    await create_mentor_contract(
                        mentor.id, bootcamp_id=cohort.bootcamp_id, cohort_id=cohort.id
                    )
                ).id
            ),
        },
        headers=admin,
    )
    await client.put(
        f"{api}/mentoring-settings",
        json={"allow_team_mentoring": True},
        headers=admin,
    )
    student_user = await _approved()
    repo = TortoiseStudentRepository()
    signed = make_student(cohort_id=cohort.id, name="가수강", user_id=student_user.id)
    pending = make_student(cohort_id=cohort.id, name="나수강")
    dropped = make_student(cohort_id=cohort.id, name="다수강", status=EnrollmentStatus.DROPPED)
    for s in (signed, pending, dropped):
        await repo.add(s)
    return {
        "admin": admin,
        "cohort": cohort,
        "path": f"{api}/mentoring-teams",
        "mentor": mentor,
        "mentor_h": bearer(settings, mentor_user),
        "student_h": bearer(settings, student_user),
        "signed": signed,
        "pending": pending,
        "dropped": dropped,
    }


async def test_team_lifecycle(client: AsyncClient, settings: Settings) -> None:
    ctx = await _setup(client, settings)
    path, admin = ctx["path"], ctx["admin"]

    unassigned = await client.get(f"{path}/unassigned-students", headers=admin)
    assert [(s["name"], s["is_signed_up"]) for s in unassigned.json()] == [
        ("가수강", True),
        ("나수강", False),
    ]
    created = await client.post(
        path,
        json={
            "mentor_id": str(ctx["mentor"].id),
            "student_ids": [str(ctx["signed"].id)],
        },
        headers=admin,
    )
    assert created.status_code == 201, created.text
    team = created.json()
    assert (team["team_number"], team["label"]) == (1, "1팀")
    assert (team["mentor"]["name"], team["mentor"]["display_name"]) == ("김멘토", "멘토K")
    team_url = f"{path}/{team['id']}"

    dropped = await client.post(
        f"{team_url}/members", json={"student_id": str(ctx["dropped"].id)}, headers=admin
    )
    assert dropped.json()["error"]["code"] == "student_not_enrolled"
    added = await client.post(
        f"{team_url}/members", json={"student_id": str(ctx["pending"].id)}, headers=admin
    )
    assert [m["name"] for m in added.json()["members"]] == ["가수강", "나수강"]
    second = await client.post(
        path,
        json={
            "mentor_id": str(ctx["mentor"].id),
            "student_ids": [str(ctx["pending"].id)],
        },
        headers=admin,
    )
    assert second.json()["error"]["code"] == "student_in_other_team"

    renamed = await client.patch(team_url, json={"name": "알파"}, headers=admin)
    assert renamed.json()["label"] == "알파"
    removed = await client.delete(f"{team_url}/members/{ctx['pending'].id}", headers=admin)
    assert [m["name"] for m in removed.json()["members"]] == ["가수강"]
    listed = await client.get(path, headers=admin)
    assert [t["id"] for t in listed.json()] == [team["id"]]
    # 팀 관리 목록 집계 (A108): 지급 전에는 계좌 없음, 건수 0
    first = listed.json()[0]
    assert first["account"] is None
    assert (
        first["pending_request_count"],
        first["upcoming_session_count"],
        first["completed_session_count"],
    ) == (0, 0, 0)

    mine = (await client.get("/api/v1/me/mentoring-teams", headers=ctx["student_h"])).json()
    (my_team,) = mine["as_student"]
    assert my_team["mentor"] == {
        "mentor_id": str(ctx["mentor"].id),
        "display_name": "멘토K",
        "headline": None,
        "expertise": None,
        "accepting_requests": False,
    }
    assert [(m["name"], m["status"]) for m in my_team["members"]] == [("가수강", "ENROLLED")]
    assert my_team["created_at"] is not None
    assert my_team["stats"] == {
        "completed_sessions": 0,
        "completed_minutes": 0,
        "upcoming_sessions": 0,
        "next_session_at": None,
        "pending_requests": 0,
        "pending_requester_name": None,
    }
    assert "name" not in my_team["mentor"]
    assert mine["as_mentor"] == []
    as_mentor = (await client.get("/api/v1/me/mentoring-teams", headers=ctx["mentor_h"])).json()
    assert [t["label"] for t in as_mentor["as_mentor"]] == ["알파"]

    assert (await client.delete(team_url, headers=admin)).status_code == 204
    assert (await client.get(path, headers=admin)).json() == []


async def test_admin_team_list_includes_account(client: AsyncClient, settings: Settings) -> None:
    """팀 관리 목록의 팀 계좌 (A108): 지급하면 잔여가 보인다."""
    ctx = await _setup(client, settings)
    path, admin = ctx["path"], ctx["admin"]
    created = await client.post(
        path,
        json={"mentor_id": str(ctx["mentor"].id), "student_ids": [str(ctx["signed"].id)]},
        headers=admin,
    )
    assert created.status_code == 201, created.text
    granted = await client.post(
        f"/api/v1/admin/cohorts/{ctx['cohort'].id}/mentoring-balances/grants",
        json={"target": "ALL_TEAMS", "minutes": 120, "reason": "팀 기본 지급"},
        headers={**admin, "Idempotency-Key": "team-grant-1"},
    )
    assert granted.status_code == 200, granted.text
    (team,) = (await client.get(path, headers=admin)).json()
    assert (team["account"]["total_minutes"], team["account"]["remaining_minutes"]) == (120, 120)
    assert team["pending_request_count"] == 0

    # 단건 조회 (A116): 목록 항목과 같은 응답, 다른 기수·없는 팀은 404
    one = await client.get(f"{path}/{team['id']}", headers=admin)
    assert one.status_code == 200, one.text
    assert one.json() == team
    other = f"/api/v1/admin/cohorts/{(await create_cohort()).id}/mentoring-teams/{team['id']}"
    missing = await client.get(other, headers=admin)
    assert (missing.status_code, missing.json()["error"]["code"]) == (404, "team_not_found")
    assert (await client.get(f"{path}/{team['id']}", headers=ctx["student_h"])).status_code == 403


async def test_team_rules_and_permissions(client: AsyncClient, settings: Settings) -> None:
    ctx = await _setup(client, settings)
    path, admin = ctx["path"], ctx["admin"]
    other_mentor = await create_mentor()
    unassigned = await client.post(path, json={"mentor_id": str(other_mentor.id)}, headers=admin)
    assert unassigned.json()["error"]["code"] == "mentor_not_assigned"

    await client.put(
        f"/api/v1/admin/cohorts/{ctx['cohort'].id}/mentoring-settings",
        json={"allow_1_on_1": True},
        headers=admin,
    )
    not_allowed = await client.post(path, json={"mentor_id": str(ctx["mentor"].id)}, headers=admin)
    assert not_allowed.json()["error"]["code"] == "team_mentoring_not_allowed"
    assistant_user = await create_applicant()
    assistant_user.approve(now=datetime.now(UTC))
    await TortoiseUserRepository().save(assistant_user)
    await give_role(assistant_user.id, ASSISTANT, cohort_id=ctx["cohort"].id)
    assistant = bearer(settings, assistant_user)
    assert (await client.get(path, headers=assistant)).status_code == 200  # 조교도 팀 구성
    other_path = f"/api/v1/admin/cohorts/{(await create_cohort()).id}/mentoring-teams"
    assert (await client.get(other_path, headers=assistant)).status_code == 403
    assert (await client.get(path, headers=ctx["student_h"])).status_code == 403
    assert (await client.get(path)).status_code == 401
