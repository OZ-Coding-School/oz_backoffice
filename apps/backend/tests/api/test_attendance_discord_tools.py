"""출결 수강생 디스코드 도구 API (AT-4b, decisions T10·T31)."""

import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from app.contexts.academy.domain.entities import Cohort, StudentAttendanceLink
from app.contexts.academy.infrastructure.repositories import (
    TortoiseCohortRepository,
    TortoiseStudentRepository,
)
from app.contexts.attendance.application.connection import AttendanceConnectionService
from app.contexts.attendance.domain.messaging import DirectoryChannel, DirectoryMember
from app.contexts.attendance.presentation.connection_router import get_connection_service
from app.contexts.identity.domain.entities import User
from app.contexts.identity.infrastructure.repositories import TortoiseUserRepository
from app.contexts.organization.infrastructure.repositories import TortoiseEmployeeRepository
from app.core.config import Settings
from app.core.security import JWTService
from tests.factories.academy import create_cohort, make_student
from tests.factories.access import give_permissions
from tests.factories.organization import create_employee
from tests.factories.staff_review import create_applicant

pytestmark = pytest.mark.api

GUILD = "900000000000000001"
STAFF_DISCORD = "100000000000000001"
STUDENT_DISCORD = "222222222222222222"


@dataclass
class FakeDiscord:
    sent: list[tuple[str, str]] = field(default_factory=list)

    async def bot_name(self) -> str:
        return "봇"

    async def guild_count(self) -> int:
        return 1

    async def text_channels(self, guild_id: str) -> list[DirectoryChannel]:
        return []

    async def guild_name(self, guild_id: str) -> str | None:
        return "AH 7기" if guild_id == GUILD else None

    async def guild_members(self, guild_id: str) -> list[DirectoryMember]:
        return [
            DirectoryMember(id=STUDENT_DISCORD, name="길동", real_name="gildong"),
            DirectoryMember(id="111111111111111111", name="가나", real_name="gana"),
        ]

    async def send_direct_message(self, user_id: str, content: str) -> None:
        self.sent.append((user_id, content))


@pytest.fixture
def discord(app: FastAPI) -> Iterator[FakeDiscord]:
    fake = FakeDiscord()
    app.dependency_overrides[get_connection_service] = lambda: AttendanceConnectionService(
        slack_state="console",
        slack=None,
        expected_team_id="",
        discord_state="ready",
        discord=fake,
    )
    yield fake
    app.dependency_overrides.pop(get_connection_service, None)


def bearer(settings: Settings, user: User) -> dict[str, str]:
    token, _ = JWTService(settings).encode(str(user.id), "access", now=datetime.now(UTC))
    return {"Authorization": f"Bearer {token}"}


async def staff(
    settings: Settings, codes: set[str], cohort: Cohort, discord_id: str | None = None
) -> dict[str, str]:
    user = await create_applicant(name="김운영")
    user.approve(now=datetime.now(UTC))
    await TortoiseUserRepository().save(user)
    employee = await create_employee(user)
    employee.change_discord_user_id(discord_id)
    await TortoiseEmployeeRepository().save(employee)
    await give_permissions(user.id, codes, cohort_ids=(cohort.id,))
    return bearer(settings, user)


async def guild_cohort() -> Cohort:
    cohort = await create_cohort("AH", cohort_number=7)
    cohort.discord_guild_id = GUILD
    await TortoiseCohortRepository().save(cohort)
    return cohort


def base(cohort: Cohort) -> str:
    return f"/api/v1/admin/cohorts/{cohort.id}/attendance/discord"


async def test_members(client: AsyncClient, settings: Settings, discord: FakeDiscord) -> None:
    cohort = await guild_cohort()
    student = make_student(cohort_id=cohort.id, name="홍길동")
    repo = TortoiseStudentRepository()
    await repo.add(student)
    await repo.save_attendance_link(
        student.id, StudentAttendanceLink(discord_user_id=STUDENT_DISCORD)
    )
    reader = await staff(settings, {"attendance.roster.read"}, cohort)

    assert (await client.get(f"{base(cohort)}/members")).status_code == 401
    res = await client.get(f"{base(cohort)}/members", headers=reader)
    assert res.status_code == 200, res.text
    items = res.json()["items"]
    assert [(m["name"], m["student_name"]) for m in items] == [("가나", None), ("길동", "홍길동")]
    assert items[1]["student_id"] == str(student.id)

    unlinked = await create_cohort()
    other = await staff(settings, {"attendance.roster.read"}, unlinked)
    res = await client.get(f"{base(unlinked)}/members", headers=other)
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "discord_guild_not_linked"
    assert (await client.get(f"{base(unlinked)}/members", headers=reader)).status_code == 403


async def test_send_test(client: AsyncClient, settings: Settings, discord: FakeDiscord) -> None:
    cohort = await guild_cohort()
    student = make_student(cohort_id=cohort.id, name="홍길동")
    await TortoiseStudentRepository().add(student)
    codes = {"attendance.roster.read", "attendance.roster.manage"}
    manager = await staff(settings, codes, cohort, discord_id=STAFF_DISCORD)
    url = f"{base(cohort)}/test"

    res = await client.post(
        url, json={"template": "LATE_ENTRY", "student_id": str(student.id)}, headers=manager
    )
    assert res.status_code == 200, res.text
    assert res.json()["sent"] is True
    assert discord.sent == [(STAFF_DISCORD, res.json()["content"])]
    content = res.json()["content"]
    assert content.startswith("[시험] ## [오즈코딩스쿨 ")
    assert "홍길동 님, " in content
    assert "지각 입실로 확인되어" in content

    bad = await client.post(url, json={"template": "NORMAL_EXIT"}, headers=manager)
    assert bad.status_code == 422
    missing = await client.post(
        url, json={"template": "LATE_ENTRY", "student_id": str(uuid.uuid4())}, headers=manager
    )
    assert missing.status_code == 404

    no_id = await staff(settings, codes, cohort)
    res = await client.post(url, json={"template": "LATE_ENTRY"}, headers=no_id)
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "staff_discord_id_missing"

    reader = await staff(settings, {"attendance.roster.read"}, cohort)
    assert (
        await client.post(url, json={"template": "LATE_ENTRY"}, headers=reader)
    ).status_code == 403
