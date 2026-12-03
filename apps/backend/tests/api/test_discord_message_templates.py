"""메시지 템플릿·변수 목록·미리보기 API (DB-5b, decisions G9·G12)."""

from datetime import UTC, datetime
from typing import Any

import pytest
from httpx import AsyncClient

from app.cli import create_super_admin
from app.contexts.academy.domain.entities import Cohort
from app.contexts.audit.infrastructure.models import AuditLogModel
from app.contexts.identity.domain.entities import User
from app.contexts.identity.infrastructure.repositories import TortoiseUserRepository
from app.contexts.organization.infrastructure.repositories import TortoiseEmployeeRepository
from app.core.config import Settings
from app.core.security import JWTService
from tests.factories.academy import create_cohort
from tests.factories.access import assign, give_permissions
from tests.factories.organization import create_employee, create_position
from tests.factories.staff_review import create_applicant

pytestmark = pytest.mark.api

API = "/api/v1/admin/discord"
READ, MANAGE = "discord.message_template.read", "discord.message_template.manage"
AT = "2026-11-27T01:00:00Z"  # 서울 11월 27일(금) 10:00 — 개강(11월 1일) 27일차


def bearer(settings: Settings, user: User) -> dict[str, str]:
    token, _ = JWTService(settings).encode(str(user.id), "access", now=datetime.now(UTC))
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
async def admin(settings: Settings) -> dict[str, str]:
    result = await create_super_admin("boss@nextrunners.co.kr", settings=settings)
    return bearer(settings, result.user)


async def _staff(settings: Settings, codes: set[str], **scope: Any) -> dict[str, str]:
    user = await create_applicant()
    user.approve(now=datetime.now(UTC))
    await TortoiseUserRepository().save(user)
    await give_permissions(user.id, codes, **scope)
    return bearer(settings, user)


def _body(name: str, body: str = "{기수} 여러분 안녕하세요", **extra: Any) -> dict[str, Any]:
    return {"name": name, "body": body, **extra}


async def _create(client: AsyncClient, headers: dict[str, str], **body: Any) -> dict[str, Any]:
    response = await client.post(f"{API}/message-templates", json=body, headers=headers)
    assert response.status_code == 201, response.text
    return dict(response.json())


async def test_crud_order_and_rules(client: AsyncClient, admin: dict[str, str]) -> None:
    cohort = await create_cohort()
    variables = [
        {"name": "설문 링크", "type": "URL", "input": "COHORT"},
        {"name": "반", "type": "SELECT", "options": ["A반", "B반"], "default": "A반"},
    ]
    cohort_t = await _create(
        client,
        admin,
        **_body("만족도", "{설문 링크} {반}", variables=variables),
        cohort_id=str(cohort.id),
    )
    assert (cohort_t["scope"], cohort_t["variables"][0]["type"]) == ("COHORT", "URL")
    await _create(client, admin, **_body("공지"), bootcamp_id=str(cohort.bootcamp_id))
    everyone = await _create(client, admin, **_body("공지", category="SCHEDULE_NOTICE"))

    listed = (await client.get(f"{API}/message-templates", headers=admin)).json()
    assert [(t["scope"], t["name"]) for t in listed["items"]] == [
        ("ALL", "공지"),
        ("BOOTCAMP", "공지"),
        ("COHORT", "만족도"),
    ]
    assert listed["total"] == 3
    only = await client.get(
        f"{API}/message-templates", params={"category": "SCHEDULE_NOTICE"}, headers=admin
    )
    assert [t["id"] for t in only.json()["items"]] == [everyone["id"]]

    # 같은 범위 같은 이름 409, 본문 검사 422, 범위 둘 다 422
    dup = await client.post(f"{API}/message-templates", json=_body("공지"), headers=admin)
    assert dup.json()["error"]["code"] == "message_template_name_taken"
    bad = await client.post(
        f"{API}/message-templates", json=_body("x", "{없는 변수}"), headers=admin
    )
    assert bad.status_code == 422
    assert bad.json()["error"]["code"] == "invalid_message_template"
    assert "정의되지 않은 변수가 있습니다: 없는 변수" in bad.json()["error"]["message"]
    both = _body("y", bootcamp_id=str(cohort.bootcamp_id), cohort_id=str(cohort.id))
    assert (
        await client.post(f"{API}/message-templates", json=both, headers=admin)
    ).status_code == 422

    path = f"{API}/message-templates/{everyone['id']}"
    updated = await client.put(path, json=_body("새 이름", "{과정명}"), headers=admin)
    assert updated.status_code == 200, updated.text
    assert (updated.json()["name"], updated.json()["scope"]) == ("새 이름", "ALL")
    assert (await client.get(path, headers=admin)).json()["body"] == "{과정명}"
    assert (await client.delete(path, headers=admin)).status_code == 204
    assert (await client.get(path, headers=admin)).status_code == 404
    actions = sorted(
        log.action for log in await AuditLogModel.filter(target_type="discord_message_template")
    )
    assert actions == [
        "discord.message_template.create",
        "discord.message_template.create",
        "discord.message_template.create",
        "discord.message_template.delete",
        "discord.message_template.update",
    ]


async def test_list_labels_search_and_counts(client: AsyncClient, admin: dict[str, str]) -> None:
    """응답의 과정 이름·기수 번호, 이름 검색, 범위 필터만 뺀 범위별 건수 (G26)."""
    cohort = await create_cohort()
    course = await _create(client, admin, **_body("개강 공지"), bootcamp_id=str(cohort.bootcamp_id))
    mine = await _create(client, admin, **_body("개강 만족도"), cohort_id=str(cohort.id))
    everyone = await _create(client, admin, **_body("주간 안내"))
    assert (course["bootcamp_name"], course["cohort_number"]) == (mine["bootcamp_name"], None)
    assert str(mine["bootcamp_name"]).startswith("운영과정 ")
    assert mine["cohort_number"] == cohort.cohort_number
    assert (everyone["bootcamp_name"], everyone["cohort_number"]) == (None, None)
    one = (await client.get(f"{API}/message-templates/{mine['id']}", headers=admin)).json()
    assert one["cohort_number"] == cohort.cohort_number

    listed = (await client.get(f"{API}/message-templates", headers=admin)).json()
    assert listed["counts"] == {"ALL": 1, "BOOTCAMP": 1, "COHORT": 1}
    searched = await client.get(
        f"{API}/message-templates", params={"q": " 개강 ", "scope": "COHORT"}, headers=admin
    )
    body = searched.json()
    assert [t["name"] for t in body["items"]] == ["개강 만족도"]
    assert body["items"][0]["cohort_number"] == cohort.cohort_number
    assert (body["total"], body["counts"]) == (1, {"ALL": 0, "BOOTCAMP": 1, "COHORT": 1})


async def test_scope_visibility_and_write(
    client: AsyncClient, settings: Settings, admin: dict[str, str]
) -> None:
    mine, other = await create_cohort(), await create_cohort()
    global_t = await _create(client, admin, **_body("전체"))
    my_course = await _create(client, admin, **_body("내 과정"), bootcamp_id=str(mine.bootcamp_id))
    await _create(client, admin, **_body("남 과정"), bootcamp_id=str(other.bootcamp_id))
    my_cohort = await _create(client, admin, **_body("내 기수"), cohort_id=str(mine.id))
    other_cohort = await _create(client, admin, **_body("남 기수"), cohort_id=str(other.id))

    # 기수 담당 직원: 전체 + 그 기수가 속한 과정의 과정 템플릿(조회) + 그 기수 템플릿
    staff = await _staff(settings, {READ, MANAGE}, cohort_ids=(mine.id,))
    listed = (await client.get(f"{API}/message-templates", headers=staff)).json()
    assert [t["name"] for t in listed["items"]] == ["전체", "내 과정", "내 기수"]
    assert (
        await client.get(f"{API}/message-templates/{other_cohort['id']}", headers=staff)
    ).status_code == 404
    assert (
        await client.get(f"{API}/message-templates/{my_course['id']}", headers=staff)
    ).status_code == 200

    # 쓰기: 기수 템플릿은 되고, 과정·전체 템플릿은 403
    await _create(client, staff, **_body("새 기수 공지"), cohort_id=str(mine.id))
    for scope in ({}, {"bootcamp_id": str(mine.bootcamp_id)}, {"cohort_id": str(other.id)}):
        response = await client.post(
            f"{API}/message-templates", json=_body("안됨", **scope), headers=staff
        )
        assert response.status_code == 403, scope
    put = await client.put(
        f"{API}/message-templates/{global_t['id']}", json=_body("바꿈"), headers=staff
    )
    assert put.status_code == 403
    assert (
        await client.put(
            f"{API}/message-templates/{my_cohort['id']}", json=_body("바꿈"), headers=staff
        )
    ).status_code == 200

    # 이 기수에 쓸 수 있는 템플릿: 전체 + 그 과정 + 그 기수
    usable = await client.get(
        f"{API}/message-templates", params={"usable_for_cohort_id": str(other.id)}, headers=admin
    )
    assert [t["name"] for t in usable.json()["items"]] == ["전체", "남 과정", "남 기수"]
    assert (await client.get(f"{API}/message-templates")).status_code == 401
    nobody = await _staff(settings, {"discord.guild.read"}, all_data=True)
    assert (await client.get(f"{API}/message-templates", headers=nobody)).status_code == 403


async def _staffed_cohort() -> Cohort:
    """조교(디스코드 ID 있음)·운영 매니저(없음)·다른 직위의 과정 담당자가 있는 기수."""
    cohort = await create_cohort(code="AH", cohort_number=3)
    employees = TortoiseEmployeeRepository()
    manager_position = await create_position("운영 매니저")
    for name, discord_id, position, target in (
        ("김조교", "222222222222222222", None, "cohort"),
        ("박매니저", None, manager_position.id, "bootcamp"),
        ("최리드", "333333333333333333", None, "bootcamp"),  # 운영 매니저가 아님 → 제외
    ):
        employee = await create_employee(await create_applicant(name=name))
        if position is not None:
            employee.transfer(
                department_id=employee.department_id, team_id=None, position_id=position
            )
        employee.change_discord_user_id(discord_id)
        await employees.save(employee)
        if target == "cohort":
            await assign(employee, cohort_ids=(cohort.id,))
        else:
            await assign(employee, bootcamp_ids=(cohort.bootcamp_id,))
    return cohort


async def test_variables_with_cohort_values(client: AsyncClient, admin: dict[str, str]) -> None:
    plain = await client.get(f"{API}/message-variables", headers=admin)
    assert plain.status_code == 200, plain.text
    body = plain.json()
    assert body["values"] is None
    assert [v["name"] for v in body["variables"]][:3] == ["과정 코드", "과정명", "기수"]
    assert body["default_date_format"] == "M월 D일"
    assert body["max_user_variables"] == 20

    cohort = await _staffed_cohort()
    response = await client.get(
        f"{API}/message-variables", params={"cohort_id": str(cohort.id), "at": AT}, headers=admin
    )
    values = response.json()["values"]
    assert (values["기수"], values["기수 역할"], values["개강일"]) == (
        "3기",
        "<@&role:AH 3기>",
        "11월 1일",
    )
    assert (values["발송일"], values["요일"], values["일차"]) == ("11월 27일", "금요일", "27일차")
    assert values["조교"] == "<@222222222222222222>"
    assert values["운영 매니저"] == "박매니저"


async def test_preview(client: AsyncClient, settings: Settings, admin: dict[str, str]) -> None:
    cohort = await _staffed_cohort()
    request = {
        "body": (
            "{기수 역할} {개강일+2주:M/D(요일)} {설문 링크} {@역할:운영진} {#채널:공지} 문의 {조교}"
        ),
        "variables": [{"name": "설문 링크", "type": "URL", "input": "COHORT"}],
        "target_values": {"설문 링크": "https://forms.gle/x"},
        "cohort_id": str(cohort.id),
        "at": AT,
    }
    response = await client.post(f"{API}/message-previews", json=request, headers=admin)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["errors"] == []
    assert result["body"] == (
        "<@&role:AH 3기> 11/15(일) https://forms.gle/x <@&role:운영진> <#channel:공지> "
        "문의 <@222222222222222222>"
    )
    assert result["mentions"] == {
        "roles": ["AH 3기", "운영진"],
        "channels": ["공지"],
        "users": ["222222222222222222"],
        "user_names": {"222222222222222222": "김조교"},
    }
    assert (result["missing"], result["too_long"]) == ([], False)

    # 값 유형 오류·본문 오류는 errors로, 기수가 없으면 검사만
    bad = {**request, "target_values": {"설문 링크": "forms.gle"}}
    assert (await client.post(f"{API}/message-previews", json=bad, headers=admin)).json()[
        "errors"
    ] == ["설문 링크: http:// 또는 https://로 시작하는 링크여야 합니다."]
    check_only = await client.post(
        f"{API}/message-previews", json={"body": "{기수}"}, headers=admin
    )
    assert (check_only.json()["errors"], check_only.json()["body"]) == ([], None)

    # 봇 작업 조회 권한으로도 쓸 수 있고, 범위 밖 기수는 403, 권한이 없으면 403
    task_reader = await _staff(settings, {"discord.task.read"}, cohort_ids=(cohort.id,))
    assert (
        await client.post(f"{API}/message-previews", json=request, headers=task_reader)
    ).status_code == 200
    outsider = await _staff(settings, {READ}, cohort_ids=((await create_cohort()).id,))
    assert (
        await client.post(f"{API}/message-previews", json=request, headers=outsider)
    ).status_code == 403
    nobody = await _staff(settings, {"discord.guild.read"}, all_data=True)
    assert (await client.get(f"{API}/message-variables", headers=nobody)).status_code == 403


async def test_bootcamp_with_template_cannot_be_deleted(
    client: AsyncClient, admin: dict[str, str]
) -> None:
    """DB-2 결정: 디스코드 데이터가 참조하는 과정·기수 삭제는 409 in_use."""
    cohort = await create_cohort()
    await _create(client, admin, **_body("기수 공지"), cohort_id=str(cohort.id))
    response = await client.delete(f"/api/v1/admin/cohorts/{cohort.id}", headers=admin)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "in_use"
