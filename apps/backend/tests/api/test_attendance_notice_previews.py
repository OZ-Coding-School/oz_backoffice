"""출결 알림·DM 미리보기·시험 발송 API (decisions T91)."""

from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from app.contexts.academy.domain.entities import Cohort
from app.contexts.academy.infrastructure.models import BootcampModel
from app.contexts.attendance.application.connection import AttendanceConnectionService
from app.contexts.attendance.application.notice_previews import NoticePreviewService
from app.contexts.attendance.domain.messaging import DirectoryChannel, DirectoryMember
from app.contexts.attendance.infrastructure.repositories import (
    TortoiseAttendanceSettingsRepository,
)
from app.contexts.attendance.presentation.notice_router import get_notice_preview_service
from app.contexts.identity.infrastructure.repositories import TortoiseUserRepository
from app.contexts.organization.infrastructure.repositories import TortoiseEmployeeRepository
from app.core.clock import SystemClock
from app.core.config import Settings
from app.core.security import JWTService
from tests.factories.academy import create_cohort
from tests.factories.access import give_permissions
from tests.factories.organization import create_employee
from tests.factories.staff_review import create_applicant

pytestmark = pytest.mark.api

STAFF_DISCORD = "100000000000000001"
MANAGE = {"attendance.settings.read", "attendance.settings.manage"}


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
        return None

    async def guild_members(self, guild_id: str) -> list[DirectoryMember]:
        return []

    async def send_direct_message(self, user_id: str, content: str) -> None:
        self.sent.append((user_id, content))


@pytest.fixture(autouse=True)
def discord(app: FastAPI, settings: Settings) -> Iterator[FakeDiscord]:
    """Slack은 console, Discord는 가짜 (앱 http 클라이언트 없이 서비스를 만든다)."""
    fake = FakeDiscord()
    connection = AttendanceConnectionService(
        slack_state="console",
        slack=None,
        expected_team_id="",
        discord_state="ready",
        discord=fake,
    )
    app.dependency_overrides[get_notice_preview_service] = lambda: NoticePreviewService(
        settings=TortoiseAttendanceSettingsRepository(),
        directory=app.state.attendance_cohorts,
        discord=connection,
        slack=None,
        slack_console=True,
        clock=SystemClock(),
        frontend_base_url=settings.frontend_base_url,
    )
    yield fake
    app.dependency_overrides.pop(get_notice_preview_service, None)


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
    token, _ = JWTService(settings).encode(str(user.id), "access", now=datetime.now(UTC))
    return {"Authorization": f"Bearer {token}"}


def base(cohort: Cohort) -> str:
    return f"/api/v1/admin/cohorts/{cohort.id}/attendance"


async def test_previews(client: AsyncClient, settings: Settings) -> None:
    cohort = await create_cohort("AH", cohort_number=8)
    manager = await staff(settings, MANAGE, cohort)

    res = await client.get(f"{base(cohort)}/notice-previews", headers=manager)
    assert res.status_code == 200, res.text
    body = res.json()
    assert [p["kind"] for p in body["slack"]] == [
        "BREAK_OVER_LIMIT",
        "DAILY_BREAK_OVER",
        "NON_PARTICIPATION",
        "ABSENCE_TARGET",
        "END_SUMMARY",
        "NO_CHECKOUT_SHARE",
        "VACATION_REQUESTED",
        "VACATION_CANCELED",
    ]
    assert [p["kind"] for p in body["dm"]][-4:] == [
        "VACATION_APPROVED",
        "VACATION_REJECTED",
        "VACATION_STAFF_CANCELED",
        "VACATION_REFUNDED",
    ]
    assert len(body["dm"]) == 15
    vacation = body["slack"][6]
    assert vacation["label"] == "휴가 신청"
    detail = vacation["blocks"][-1]["elements"][0]["url"]
    assert detail.endswith(f"/admin/attendance/vacations?cohort={cohort.id}")
    over = body["slack"][0]
    assert over["label"] == "1회 휴식 제한 초과"
    assert over["color"] == "#E8912D"
    assert over["blocks"][0]["type"] == "section"
    assert body["dm"][0]["content"].startswith("## [오즈코딩스쿨 ")
    assert body["mention_names"] == {}

    reader = await staff(settings, {"attendance.settings.read"}, cohort)
    assert (await client.get(f"{base(cohort)}/notice-previews", headers=reader)).status_code == 403
    assert (await client.get(f"{base(cohort)}/notice-previews")).status_code == 401


async def test_slack_test(client: AsyncClient, settings: Settings) -> None:
    cohort = await create_cohort("AH", cohort_number=8)
    manager = await staff(settings, MANAGE, cohort)
    url = f"{base(cohort)}/slack/test"

    res = await client.post(url, json={"kind": "END_SUMMARY"}, headers=manager)
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "attendance_slack_channel_missing"

    await BootcampModel.filter(id=cohort.bootcamp_id).update(attendance_slack_channel_id="C0ALERT")
    res = await client.post(url, json={"kind": "END_SUMMARY"}, headers=manager)
    assert res.status_code == 200, res.text
    assert res.json() == {"sent": False, "channel_id": "C0ALERT"}  # 테스트 설정은 console
    assert (await client.post(url, json={"kind": "NOPE"}, headers=manager)).status_code == 422
    for kind in ("VACATION_REQUESTED", "VACATION_CANCELED"):  # 휴가 알림도 (V16)
        res = await client.post(url, json={"kind": kind}, headers=manager)
        assert res.status_code == 200, res.text

    reader = await staff(settings, {"attendance.settings.read"}, cohort)
    res = await client.post(url, json={"kind": "END_SUMMARY"}, headers=reader)
    assert res.status_code == 403


async def test_discord_test(client: AsyncClient, settings: Settings, discord: FakeDiscord) -> None:
    cohort = await create_cohort("AH", cohort_number=8)
    manager = await staff(settings, MANAGE, cohort, discord_id=STAFF_DISCORD)
    url = f"{base(cohort)}/discord/test"

    res = await client.post(url, json={"kind": "ZEP_ABSENT"}, headers=manager)
    assert res.status_code == 200, res.text
    assert res.json()["sent"] is True
    assert discord.sent == [(STAFF_DISCORD, res.json()["content"])]
    assert res.json()["content"].startswith("## [테스트] [오즈코딩스쿨 ")

    res = await client.post(url, json={"kind": "VACATION_APPROVED"}, headers=manager)
    assert res.status_code == 200, res.text
    assert res.json()["content"].startswith("## [테스트] [오즈코딩스쿨 휴가 승인 안내]")

    no_id = await staff(settings, MANAGE, cohort)
    res = await client.post(url, json={"kind": "ZEP_ABSENT"}, headers=no_id)
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "staff_discord_id_missing"

    roster = await staff(
        settings,
        {"attendance.roster.read", "attendance.roster.manage"},
        cohort,
        "100000000000000002",
    )
    res = await client.post(url, json={"kind": "ZEP_ABSENT"}, headers=roster)
    assert res.status_code == 403  # 설정 관리 권한으로 바뀜 (T91 ⑤)
