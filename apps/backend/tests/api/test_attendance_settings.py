"""출결 감시 설정·시작/중지·운영 상태·과정 알림 채널 API (AT-3a, decisions T4·T9·T15·T19)."""

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from app.cli import create_super_admin
from app.contexts.academy.domain.entities import Cohort
from app.contexts.academy.infrastructure.models import BootcampModel
from app.contexts.academy.infrastructure.repositories import TortoiseCohortRepository
from app.contexts.attendance.application.connection import AttendanceConnectionService
from app.contexts.attendance.domain.messaging import (
    DirectoryChannel,
    DirectoryMember,
    MessagingError,
    SlackIdentity,
)
from app.contexts.attendance.presentation.connection_router import get_connection_service
from app.contexts.audit.infrastructure.models import AuditLogModel
from app.contexts.identity.domain.entities import User
from app.contexts.identity.infrastructure.repositories import TortoiseUserRepository
from app.contexts.organization.domain.entities import BootcampStaff, CohortStaff
from app.contexts.organization.infrastructure.models import EmployeeModel
from app.contexts.organization.infrastructure.repositories import (
    TortoiseBootcampStaffRepository,
    TortoiseCohortStaffRepository,
)
from app.core.config import Settings
from app.core.security import JWTService
from tests.factories.academy import create_cohort
from tests.factories.access import give_permissions
from tests.factories.identity import make_user
from tests.factories.organization import create_employee, create_position
from tests.factories.staff_review import create_applicant

pytestmark = pytest.mark.api

ZEP_CHANNEL = "C0ZEPLOG01"
ALERT_CHANNEL = "C0ALERT001"


def bearer(settings: Settings, user: User) -> dict[str, str]:
    token, _ = JWTService(settings).encode(str(user.id), "access", now=datetime.now(UTC))
    return {"Authorization": f"Bearer {token}"}


def url(cohort: Cohort, tail: str = "settings") -> str:
    return f"/api/v1/admin/cohorts/{cohort.id}/attendance/{tail}"


def channel_url(bootcamp_id: uuid.UUID) -> str:
    return f"/api/v1/admin/bootcamps/{bootcamp_id}/attendance/slack-channel"


@pytest.fixture
async def http_client(app: FastAPI) -> AsyncIterator[None]:
    app.state.http_client = httpx.AsyncClient()
    yield
    await app.state.http_client.aclose()


@pytest.fixture
async def admin(settings: Settings) -> dict[str, str]:
    result = await create_super_admin("boss@nextrunners.co.kr", settings=settings)
    return bearer(settings, result.user)


class _Slack:
    def __init__(self, team_id: str) -> None:
        self.team_id = team_id
        self.created: list[str] = []
        self.invited: list[tuple[str, list[str]]] = []
        self.create_error: str | None = None
        self.invite_failures: dict[str, str] = {}

    async def identity(self) -> SlackIdentity:
        return SlackIdentity(team_id=self.team_id, team_name="오즈", bot_name="zep-bot")

    async def channels(self) -> list[DirectoryChannel]:
        return []

    async def members(self) -> list[DirectoryMember]:
        return []

    async def channel(self, channel_id: str) -> DirectoryChannel | None:
        return None

    async def create_private_channel(self, name: str) -> DirectoryChannel:
        if self.create_error:
            raise MessagingError(self.create_error)
        self.created.append(name)
        return DirectoryChannel(id=f"C0NEW0000{len(self.created)}", name=name, is_private=True)

    async def invite(self, channel_id: str, user_ids: list[str]) -> dict[str, str]:
        self.invited.append((channel_id, user_ids))
        return {u: e for u, e in self.invite_failures.items() if u in user_ids}


def connect_slack(app: FastAPI, team_id: str = "T1") -> _Slack:
    slack = _Slack(team_id)
    app.dependency_overrides[get_connection_service] = lambda: AttendanceConnectionService(
        slack_state="ready",
        slack=slack,
        expected_team_id="T1",
        discord_state="console",
        discord=None,
    )
    return slack


async def _staff(
    settings: Settings,
    codes: set[str],
    *,
    cohort_ids: tuple[uuid.UUID, ...] = (),
    bootcamp_ids: tuple[uuid.UUID, ...] = (),
) -> dict[str, str]:
    user = await create_applicant()
    user.approve(now=datetime.now(UTC))
    await TortoiseUserRepository().save(user)
    await give_permissions(user.id, codes, cohort_ids=cohort_ids, bootcamp_ids=bootcamp_ids)
    return bearer(settings, user)


def body(current: dict[str, Any], **changes: Any) -> dict[str, Any]:
    keys = (
        "notifications_enabled",
        "notify_slack",
        "notify_discord",
        "zep_log_channel_id",
        "class_days",
        "entry_time",
        "exit_time",
        "late_grace_minutes",
        "checkout_deadline_minutes",
        "lunch_start_time",
        "lunch_end_time",
        "closed_days",
        "break_limit_minutes",
        "dm_messages",
        "revision",
    )
    return {k: current[k] for k in keys} | changes


@pytest.mark.usefixtures("http_client")
async def test_default_then_save_and_conflict(client: AsyncClient, admin: dict[str, str]) -> None:
    cohort = await create_cohort()
    first = await client.get(url(cohort), headers=admin)
    assert first.status_code == 200, first.text
    current = first.json()
    assert current["configured"] is False
    assert current["status"] == "DRAFT"
    assert (current["entry_time"], current["exit_time"]) == ("10:00", "18:50")
    assert (current["lunch_start_time"], current["lunch_end_time"]) == ("11:50", "12:50")
    assert (current["late_grace_minutes"], current["checkout_deadline_minutes"]) == (10, 60)
    assert current["break_limit_minutes"] == 20
    assert current["revision"] == 0
    assert set(current["dm_messages"]) == {
        "LATE_ENTRY",
        "NO_ENTRY",
        "EARLY_EXIT",
        "BREAK_OVER_LIMIT",
        "DAILY_BREAK_OVER_LIMIT",
    }
    assert current["alert_staff"] == {"assistants": [], "managers": []}
    assert current["bootcamp_slack_channel_id"] is None

    saved = await client.put(
        url(cohort),
        json=body(
            current,
            zep_log_channel_id=ZEP_CHANNEL,
            entry_time="09:00",
            exit_time="24:00",
            checkout_deadline_minutes=0,
            closed_days=["2026-12-25", "2026-12-24"],
        ),
        headers=admin,
    )
    assert saved.status_code == 200, saved.text
    after = saved.json()
    assert after["configured"] is True
    assert (after["entry_time"], after["exit_time"]) == ("09:00", "24:00")
    assert after["closed_days"] == ["2026-12-24", "2026-12-25"]
    assert after["zep_log_channel_id"] == ZEP_CHANNEL
    assert after["revision"] == 1

    stale = await client.put(url(cohort), json=body(current), headers=admin)
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "attendance_settings_conflict"

    log = await AuditLogModel.filter(target_type="attendance_settings").first()
    assert log is not None
    assert log.action == "attendance.settings.update"
    assert log.before is None
    assert log.after is not None
    assert log.after["zep_log_channel_id"] == ZEP_CHANNEL


@pytest.mark.usefixtures("http_client")
@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"exit_time": "10:05"}, "invalid_attendance_settings"),  # 시작 + 유예보다 이르다
        ({"exit_time": "23:30"}, "invalid_attendance_settings"),  # 퇴실 마감이 24:00을 넘음
        ({"lunch_start_time": "13:00"}, "invalid_attendance_settings"),
        ({"entry_time": "24:30"}, "invalid_attendance_settings"),
        ({"notifications_enabled": True}, "attendance_not_monitoring"),
    ],
)
async def test_save_rule_violations(
    client: AsyncClient, admin: dict[str, str], changes: dict[str, Any], code: str
) -> None:
    cohort = await create_cohort()
    current = (await client.get(url(cohort), headers=admin)).json()
    response = await client.put(url(cohort), json=body(current, **changes), headers=admin)
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == code


@pytest.mark.usefixtures("http_client")
@pytest.mark.parametrize(
    "changes",
    [
        {"zep_log_channel_id": "zep-log"},
        {"entry_time": "9:00"},
        {"class_days": []},
        {"dm_messages": {"LATE_ENTRY": "a", "OTHER": "b"}},
        {"break_limit_minutes": 9},
        {"break_limit_minutes": 31},
        {"checkout_deadline_minutes": -1},
    ],
)
async def test_save_schema_errors(
    client: AsyncClient, admin: dict[str, str], changes: dict[str, Any]
) -> None:
    cohort = await create_cohort()
    current = (await client.get(url(cohort), headers=admin)).json()
    response = await client.put(url(cohort), json=body(current, **changes), headers=admin)
    assert response.status_code == 422


@pytest.mark.usefixtures("http_client")
async def test_start_conditions_then_notifications_and_stop(
    client: AsyncClient, app: FastAPI, admin: dict[str, str]
) -> None:
    cohort = await create_cohort()

    async def start() -> httpx.Response:
        current = (await client.get(url(cohort), headers=admin)).json()
        return await client.post(
            url(cohort, "start"), json={"revision": current["revision"]}, headers=admin
        )

    async def code_of(response: httpx.Response) -> str:
        assert response.status_code == 422, response.text
        return str(response.json()["error"]["code"])

    # console 드라이버(기본)여도 기수 쪽 사유를 먼저 알려 준다
    assert await code_of(await start()) == "attendance_zep_channel_missing"
    current = (await client.get(url(cohort), headers=admin)).json()
    await client.put(url(cohort), json=body(current, zep_log_channel_id=ZEP_CHANNEL), headers=admin)
    assert await code_of(await start()) == "attendance_alert_channel_missing"
    await client.put(
        channel_url(cohort.bootcamp_id), json={"slack_channel_id": ALERT_CHANNEL}, headers=admin
    )
    assert await code_of(await start()) == "attendance_slack_not_connected"
    connect_slack(app, team_id="T9")  # 다른 워크스페이스
    assert await code_of(await start()) == "attendance_slack_not_connected"

    connect_slack(app)
    started = await start()
    assert started.status_code == 200, started.text
    running = started.json()
    assert running["status"] == "RUNNING"
    assert running["monitoring_enabled"] is True
    assert running["activated_at"] is not None
    assert running["bootcamp_slack_channel_id"] == ALERT_CHANNEL

    sending = await client.put(
        url(cohort), json=body(running, notifications_enabled=True), headers=admin
    )
    assert sending.status_code == 200, sending.text
    assert sending.json()["notifications_enabled"] is True

    stopped = await client.post(
        url(cohort, "stop"), json={"revision": sending.json()["revision"]}, headers=admin
    )
    assert stopped.status_code == 200
    assert stopped.json()["status"] == "PAUSED"
    assert stopped.json()["monitoring_enabled"] is False
    assert stopped.json()["notifications_enabled"] is False

    completed = await client.post(
        url(cohort, "status"),
        json={"status": "COMPLETED", "revision": stopped.json()["revision"]},
        headers=admin,
    )
    assert completed.status_code == 200
    assert completed.json()["status"] == "COMPLETED"
    assert await code_of(await start()) == "attendance_closed"

    bad = await client.post(
        url(cohort, "status"),
        json={"status": "RUNNING", "revision": completed.json()["revision"]},
        headers=admin,
    )
    assert bad.status_code == 422
    actions = [
        a.action
        for a in await AuditLogModel.filter(target_type="attendance_settings").order_by("id")
    ]
    assert actions == [
        "attendance.settings.update",
        "attendance.settings.start",
        "attendance.settings.update",
        "attendance.settings.stop",
        "attendance.settings.status",
    ]


@pytest.mark.usefixtures("http_client")
async def test_status_without_saved_settings(client: AsyncClient, admin: dict[str, str]) -> None:
    cohort = await create_cohort()
    response = await client.post(
        url(cohort, "status"), json={"status": "ARCHIVED", "revision": 0}, headers=admin
    )
    assert response.status_code == 200
    assert response.json()["configured"] is True
    assert response.json()["status"] == "ARCHIVED"


@pytest.mark.usefixtures("http_client")
async def test_alert_staff_from_assignments(client: AsyncClient, admin: dict[str, str]) -> None:
    cohort = await create_cohort()
    assistant, manager, course_staff = (
        await create_employee(),
        await create_employee(),
        await create_employee(),
    )
    manager_position = await create_position(name="운영 매니저")
    await EmployeeModel.filter(id=manager.id).update(
        position_id=manager_position.id, slack_member_id="U0MANAGER1"
    )
    await EmployeeModel.filter(id=assistant.id).update(slack_member_id="U0ASSIST01")
    await TortoiseCohortStaffRepository().add(
        CohortStaff(employee_id=assistant.id, cohort_id=cohort.id)
    )
    for e in (manager, course_staff):  # 과정 담당자 중 '운영 매니저'만 매니저
        await TortoiseBootcampStaffRepository().add(
            BootcampStaff(employee_id=e.id, bootcamp_id=cohort.bootcamp_id)
        )
    staff = (await client.get(url(cohort), headers=admin)).json()["alert_staff"]
    assert [(m["employee_id"], m["slack_member_id"]) for m in staff["assistants"]] == [
        (str(assistant.id), "U0ASSIST01")
    ]
    assert [(m["employee_id"], m["slack_member_id"]) for m in staff["managers"]] == [
        (str(manager.id), "U0MANAGER1")
    ]
    assert all(m["name"] for m in staff["assistants"] + staff["managers"])


@pytest.mark.usefixtures("http_client")
async def test_permissions(client: AsyncClient, app: FastAPI, settings: Settings) -> None:
    cohort, other = await create_cohort(), await create_cohort()
    reader = await _staff(settings, {"attendance.settings.read"}, cohort_ids=(cohort.id,))
    manager = await _staff(
        settings,
        {"attendance.settings.read", "attendance.settings.manage"},
        cohort_ids=(cohort.id,),
    )
    monitor = await _staff(settings, {"attendance.monitor.manage"}, cohort_ids=(cohort.id,))

    assert (await client.get(url(cohort))).status_code == 401
    assert (await client.get(url(cohort), headers=reader)).status_code == 200
    assert (await client.get(url(other), headers=reader)).status_code == 403
    current = (await client.get(url(cohort), headers=manager)).json()
    assert (await client.put(url(cohort), json=body(current), headers=reader)).status_code == 403
    assert (await client.put(url(cohort), json=body(current), headers=monitor)).status_code == 403
    assert (await client.put(url(cohort), json=body(current), headers=manager)).status_code == 200
    stop = {"revision": 1}
    assert (await client.post(url(cohort, "stop"), json=stop, headers=manager)).status_code == 403
    assert (await client.post(url(cohort, "stop"), json=stop, headers=monitor)).status_code == 200
    status = {"status": "DRAFT", "revision": 2}
    assert (
        await client.post(url(cohort, "status"), json=status, headers=monitor)
    ).status_code == 403
    assert (
        await client.post(url(cohort, "status"), json=status, headers=manager)
    ).status_code == 200
    missing = f"/api/v1/admin/cohorts/{uuid.uuid4()}/attendance/settings"
    admin = await create_super_admin("boss@nextrunners.co.kr", settings=settings)
    assert (await client.get(missing, headers=bearer(settings, admin.user))).status_code == 404


@pytest.mark.usefixtures("http_client")
async def test_bootcamp_channel_scope(client: AsyncClient, settings: Settings) -> None:
    cohort, other = await create_cohort(), await create_cohort()
    cohort_reader = await _staff(settings, {"attendance.settings.read"}, cohort_ids=(cohort.id,))
    cohort_manager = await _staff(settings, {"attendance.settings.manage"}, cohort_ids=(cohort.id,))
    course_manager = await _staff(
        settings, {"attendance.settings.manage"}, bootcamp_ids=(cohort.bootcamp_id,)
    )
    path = channel_url(cohort.bootcamp_id)

    # 과정에 속한 기수 담당이면 본다, 다른 과정은 못 본다
    seen = await client.get(path, headers=cohort_reader)
    assert seen.status_code == 200
    assert seen.json() == {"bootcamp_id": str(cohort.bootcamp_id), "slack_channel_id": None}
    assert (
        await client.get(channel_url(other.bootcamp_id), headers=cohort_reader)
    ).status_code == 403

    # 수정은 과정 담당(또는 전체)만
    new = {"slack_channel_id": ALERT_CHANNEL}
    assert (await client.put(path, json=new, headers=cohort_manager)).status_code == 403
    saved = await client.put(path, json=new, headers=course_manager)
    assert saved.status_code == 200, saved.text
    assert saved.json()["slack_channel_id"] == ALERT_CHANNEL
    row = await BootcampModel.get(id=cohort.bootcamp_id)
    assert row.attendance_slack_channel_id == ALERT_CHANNEL
    log = await AuditLogModel.get(action="academy.bootcamp.attendance_channel")
    assert log.after is not None
    assert log.after["attendance_slack_channel_id"] == ALERT_CHANNEL

    assert (
        await client.put(path, json={"slack_channel_id": "general"}, headers=course_manager)
    ).status_code == 422
    cleared = await client.put(path, json={"slack_channel_id": None}, headers=course_manager)
    assert cleared.json()["slack_channel_id"] is None
    missing = channel_url(uuid.uuid4())
    admin = await create_super_admin("boss@nextrunners.co.kr", settings=settings)
    assert (await client.get(missing, headers=bearer(settings, admin.user))).status_code == 404


# ---------------------------------------------------------------- 변경 이력·점검 (AT-3b, T29)
@pytest.mark.usefixtures("http_client")
async def test_changes_merge_settings_and_alert_channel(
    client: AsyncClient, admin: dict[str, str], settings: Settings
) -> None:
    cohort, other = await create_cohort(), await create_cohort()
    changes_url = url(cohort, "changes")
    assert (await client.get(changes_url, headers=admin)).json() == {
        "items": [],
        "next_before": None,
    }

    current = (await client.get(url(cohort), headers=admin)).json()
    await client.put(
        url(cohort),
        json=body(current, entry_time="09:00", zep_log_channel_id=ZEP_CHANNEL),
        headers=admin,
    )
    await client.put(
        channel_url(cohort.bootcamp_id), json={"slack_channel_id": ALERT_CHANNEL}, headers=admin
    )
    await client.post(
        url(cohort, "status"), json={"status": "ARCHIVED", "revision": 1}, headers=admin
    )
    # 다른 기수의 설정 변경은 섞이지 않는다
    other_current = (await client.get(url(other), headers=admin)).json()
    await client.put(url(other), json=body(other_current, entry_time="08:00"), headers=admin)

    first = await client.get(changes_url, params={"limit": 2}, headers=admin)
    assert first.status_code == 200, first.text
    page = first.json()
    assert [i["kind"] for i in page["items"]] == ["status", "alert_channel"]
    assert page["items"][0]["actor_name"]
    assert {c["label"]: c["after"] for c in page["items"][0]["changes"]}["운영 상태"] == "보관"
    assert page["items"][1]["changes"] == [
        {
            "field": "attendance_slack_channel_id",
            "label": "과정 알림 채널",
            "before": None,
            "after": ALERT_CHANNEL,
        }
    ]
    assert page["items"][1]["after"] == {"attendance_slack_channel_id": ALERT_CHANNEL}

    rest = (
        await client.get(changes_url, params={"before": page["next_before"]}, headers=admin)
    ).json()
    assert [i["kind"] for i in rest["items"]] == ["update"]
    assert rest["next_before"] is None
    update = {c["field"]: c for c in rest["items"][0]["changes"]}
    assert (update["entry_minute"]["before"], update["entry_minute"]["after"]) == ("10:00", "09:00")
    assert rest["items"][0]["before"] is None

    reader = await _staff(settings, {"attendance.settings.read"}, cohort_ids=(other.id,))
    assert (await client.get(changes_url)).status_code == 401
    assert (await client.get(changes_url, headers=reader)).status_code == 403
    assert (await client.get(url(other, "changes"), headers=reader)).status_code == 200
    assert (await client.get(changes_url, params={"limit": 101}, headers=admin)).status_code == 422


@pytest.mark.usefixtures("http_client")
async def test_setup_check_uses_saved_settings(
    client: AsyncClient, app: FastAPI, admin: dict[str, str], settings: Settings
) -> None:
    cohort = await create_cohort()
    connect_slack(app)
    check_url = url(cohort, "setup-check")

    result = await client.post(check_url, headers=admin)
    assert result.status_code == 200, result.text
    data = result.json()
    assert data["ok"] is False
    assert [(c["key"], c["state"]) for c in data["checks"]] == [
        ("slack", "ok"),
        ("zep_log_channel", "error"),  # 저장된 설정에 채널이 없다
        ("alert_channel", "error"),
        ("alert_staff", "error"),
        ("discord_guild", "skipped"),
    ]

    current = (await client.get(url(cohort), headers=admin)).json()
    await client.put(url(cohort), json=body(current, zep_log_channel_id=ZEP_CHANNEL), headers=admin)
    checks = (await client.post(check_url, headers=admin)).json()["checks"]
    assert checks[1]["detail"].startswith("채널을 찾을 수 없습니다.")  # 가짜 Slack은 채널이 없다

    other = await create_cohort()
    reader = await _staff(settings, {"attendance.settings.read"}, cohort_ids=(other.id,))
    assert (await client.post(check_url, headers=reader)).status_code == 403
    missing = f"/api/v1/admin/cohorts/{uuid.uuid4()}/attendance/setup-check"
    assert (await client.post(missing, headers=admin)).status_code == 404


# ---------------------------------------------------------------- 채널 만들기 (AT-3c, T27)
async def _team_member(
    name: str,
    slack: str | None,
    *,
    cohort: Cohort | None = None,
    bootcamp_id: uuid.UUID | None = None,
) -> None:
    user = make_user(name=name, email=f"emp{uuid.uuid4().hex[:12]}@nextrunners.co.kr")
    await TortoiseUserRepository().add(user)
    employee = await create_employee(user)
    if slack:
        await EmployeeModel.filter(id=employee.id).update(slack_member_id=slack)
    if cohort is not None:
        await TortoiseCohortStaffRepository().add(
            CohortStaff(employee_id=employee.id, cohort_id=cohort.id)
        )
    if bootcamp_id is not None:
        await TortoiseBootcampStaffRepository().add(
            BootcampStaff(employee_id=employee.id, bootcamp_id=bootcamp_id)
        )


@pytest.mark.usefixtures("http_client")
async def test_create_alert_channel_invites_course_team(
    client: AsyncClient, app: FastAPI, admin: dict[str, str]
) -> None:
    cohort = await create_cohort("AL", cohort_number=7)
    sibling = Cohort(  # 같은 과정 다른 기수
        hrd_net_cohort_id=cohort.hrd_net_cohort_id,
        bootcamp_id=cohort.bootcamp_id,
        cohort_number=8,
        start_date=cohort.start_date,
        end_date=cohort.end_date,
    )
    await TortoiseCohortRepository().add(sibling)
    await _team_member("과정담당", "U0COURSE01", bootcamp_id=cohort.bootcamp_id)
    await _team_member("칠기조교", "U0ASSIST07", cohort=cohort)
    await _team_member("팔기조교", "U0ASSIST08", cohort=sibling)
    await _team_member("아이디없음", None, cohort=cohort)
    other = await create_cohort("GM")
    await _team_member("다른과정", "U0OTHER001", cohort=other)
    slack = connect_slack(app)
    slack.invite_failures = {"U0ASSIST08": "user_is_restricted"}

    created = await client.post(channel_url(cohort.bootcamp_id), headers=admin)
    assert created.status_code == 201, created.text
    data = created.json()
    assert slack.created == ["al-출결알림"]
    assert data["channel_name"] == "al-출결알림"
    invited = {i["name"]: i["error"] for i in data["invitees"]}
    assert invited == {
        "과정담당": None,
        "칠기조교": None,
        "팔기조교": "user_is_restricted",
        "아이디없음": "no_slack_id",
    }
    assert sorted(slack.invited[0][1]) == ["U0ASSIST07", "U0ASSIST08", "U0COURSE01"]
    row = await BootcampModel.get(id=cohort.bootcamp_id)
    assert row.attendance_slack_channel_id == data["channel_id"]
    assert await AuditLogModel.filter(action="academy.bootcamp.attendance_channel").count() == 1

    # 이미 있으면 만들지 않는다
    again = await client.post(channel_url(cohort.bootcamp_id), headers=admin)
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "attendance_channel_already_set"
    assert slack.created == ["al-출결알림"]


@pytest.mark.usefixtures("http_client")
async def test_create_zep_log_channel_saves_settings(
    client: AsyncClient, app: FastAPI, admin: dict[str, str]
) -> None:
    cohort = await create_cohort("AH", cohort_number=3)
    slack = connect_slack(app)
    path = url(cohort, "zep-log-channel")

    stale = await client.post(path, json={"revision": 5}, headers=admin)
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "attendance_settings_conflict"
    assert slack.created == []

    created = await client.post(path, json={"revision": 0}, headers=admin)
    assert created.status_code == 201, created.text
    data = created.json()
    assert slack.created == ["ah-3기-zep-monitoring"]
    assert data["revision"] == 1
    assert data["invitees"] == []  # 만든 최고 관리자는 직원이 아니고 담당도 없다
    settings = (await client.get(url(cohort), headers=admin)).json()
    assert settings["zep_log_channel_id"] == data["channel_id"]
    changes = (await client.get(url(cohort, "changes"), headers=admin)).json()["items"]
    assert [c["field"] for c in changes[0]["changes"]] == ["zep_log_channel_id"]

    again = await client.post(path, json={"revision": 1}, headers=admin)
    assert again.json()["error"]["code"] == "attendance_channel_already_set"


@pytest.mark.usefixtures("http_client")
@pytest.mark.parametrize(
    ("error", "status", "code"),
    [
        ("name_taken", 409, "slack_channel_name_taken"),
        ("restricted_action", 422, "slack_restricted_action"),
        ("missing_scope", 422, "slack_missing_scope"),
        ("invalid_name_specials", 422, "slack_channel_name_invalid"),
        ("internal_error", 503, "slack_unavailable"),
    ],
)
async def test_create_channel_slack_errors(
    client: AsyncClient, app: FastAPI, admin: dict[str, str], error: str, status: int, code: str
) -> None:
    cohort = await create_cohort()
    slack = connect_slack(app)
    slack.create_error = error
    response = await client.post(channel_url(cohort.bootcamp_id), headers=admin)
    assert response.status_code == status
    assert response.json()["error"]["code"] == code
    row = await BootcampModel.get(id=cohort.bootcamp_id)
    assert row.attendance_slack_channel_id is None


@pytest.mark.usefixtures("http_client")
async def test_create_channel_needs_slack_and_permission(
    client: AsyncClient, admin: dict[str, str], settings: Settings
) -> None:
    cohort = await create_cohort()
    console = await client.post(
        channel_url(cohort.bootcamp_id), headers=admin
    )  # 테스트 설정은 console
    assert console.status_code == 503
    assert console.json()["error"]["code"] == "slack_not_configured"

    cohort_manager = await _staff(settings, {"attendance.settings.manage"}, cohort_ids=(cohort.id,))
    assert (
        await client.post(channel_url(cohort.bootcamp_id), headers=cohort_manager)
    ).status_code == 403
    reader = await _staff(settings, {"attendance.settings.read"}, cohort_ids=(cohort.id,))
    zep = url(cohort, "zep-log-channel")
    assert (await client.post(zep, json={"revision": 0}, headers=reader)).status_code == 403
    assert (await client.post(zep, json={"revision": 0})).status_code == 401
    missing = f"/api/v1/admin/cohorts/{uuid.uuid4()}/attendance/zep-log-channel"
    assert (await client.post(missing, json={"revision": 0}, headers=admin)).status_code == 404
