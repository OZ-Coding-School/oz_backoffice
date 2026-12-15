"""출결 수강생 연결 API (AT-4a, decisions T3·T18·T31)."""

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime

import httpx
import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from app.cli import create_super_admin, fill_zep_nicknames
from app.contexts.academy.domain.entities import Cohort
from app.contexts.academy.domain.enums import EnrollmentStatus
from app.contexts.academy.infrastructure.models import HrdNetBootcampModel
from app.contexts.academy.infrastructure.repositories import (
    TortoiseHrdNetBootcampCohortRepository,
    TortoiseStudentRepository,
)
from app.contexts.audit.infrastructure.models import AuditLogModel
from app.contexts.identity.domain.entities import User
from app.contexts.identity.infrastructure.repositories import TortoiseUserRepository
from app.core.config import Settings
from app.core.security import JWTService
from tests.factories.academy import create_cohort, make_student
from tests.factories.access import give_permissions
from tests.factories.staff_review import create_applicant

pytestmark = pytest.mark.api

DISCORD = "123456789012345678"


def bearer(settings: Settings, user: User) -> dict[str, str]:
    token, _ = JWTService(settings).encode(str(user.id), "access", now=datetime.now(UTC))
    return {"Authorization": f"Bearer {token}"}


def url(cohort: Cohort, student_id: uuid.UUID | None = None) -> str:
    base = f"/api/v1/admin/cohorts/{cohort.id}/attendance/roster"
    return f"{base}/{student_id}" if student_id else base


def link(**values: object) -> dict[str, object]:
    return {
        "zep_nickname": None,
        "discord_user_id": None,
        "paused_from": None,
        "paused_until": None,
        "pause_reason": None,
    } | values


@pytest.fixture
async def admin(settings: Settings) -> dict[str, str]:
    result = await create_super_admin("boss@nextrunners.co.kr", settings=settings)
    return bearer(settings, result.user)


async def _staff(settings: Settings, codes: set[str], cohort: Cohort) -> dict[str, str]:
    user = await create_applicant()
    user.approve(now=datetime.now(UTC))
    await TortoiseUserRepository().save(user)
    await give_permissions(user.id, codes, cohort_ids=(cohort.id,))
    return bearer(settings, user)


async def _students(
    cohort: Cohort,
    *names: str,
    status: EnrollmentStatus = EnrollmentStatus.ENROLLED,
    birth_date: date | None = None,
) -> list[uuid.UUID]:
    repo = TortoiseStudentRepository()
    ids = []
    for name in names:
        s = make_student(cohort_id=cohort.id, name=name, status=status, birth_date=birth_date)
        await repo.add(s)
        ids.append(s.id)
    return ids


async def test_roster_list_and_update(client: AsyncClient, admin: dict[str, str]) -> None:
    cohort = await create_cohort("AH", cohort_number=7)
    kim, hong_a, hong_b = await _students(cohort, "김수강", "홍길동", "홍길동")
    (park,) = await _students(cohort, "박하차", status=EnrollmentStatus.DROPPED)
    removed = make_student(cohort_id=cohort.id, name="삭제됨", is_removed_in_source=True)
    await TortoiseStudentRepository().add(removed)
    await fill_zep_nicknames()

    listed = await client.get(url(cohort), headers=admin)
    assert listed.status_code == 200, listed.text
    data = listed.json()
    assert data["counts"] == {
        "total": 4,
        "monitored": 3,
        "duplicate_name": 2,
        "no_nickname": 0,
        "hrd_unlinked": 4,
    }
    rows = {r["student_id"]: r for r in data["items"]}
    assert str(removed.id) not in rows
    assert (rows[str(kim)]["zep_nickname"], rows[str(kim)]["zep_nickname_source"]) == (
        "AH_07_김수강",
        "auto",
    )
    assert (rows[str(hong_a)]["zep_nickname"], rows[str(hong_a)]["duplicate_name"]) == (
        "AH_07_홍길동A",
        True,
    )
    assert rows[str(hong_b)]["zep_nickname"] == "AH_07_홍길동B"
    assert rows[str(kim)]["zep_nickname_changed_at"] is None
    assert (rows[str(park)]["monitored"], rows[str(park)]["excluded_reason"]) == (
        False,
        "not_enrolled",
    )

    saved = await client.put(
        url(cohort, hong_a),
        json=link(
            zep_nickname="길동이",
            discord_user_id=DISCORD,
            paused_from="2026-12-01",
            pause_reason="병가",
        ),
        headers=admin,
    )
    assert saved.status_code == 200, saved.text
    row = saved.json()
    assert (row["zep_nickname"], row["zep_nickname_source"]) == ("길동이", "manual")
    assert (row["monitored"], row["excluded_reason"]) == (False, "paused")
    assert (
        await AuditLogModel.filter(action="academy.student.attendance", target_id=hong_a).count()
        == 1
    )

    # 남의 닉네임(대소문자 무시)·Discord ID
    for body, code in [
        (link(zep_nickname="길동이"), "attendance_nickname_taken"),
        (link(zep_nickname="ah_07_김수강"), "attendance_nickname_taken"),
        (link(discord_user_id=DISCORD), "attendance_discord_taken"),
    ]:
        conflict = await client.put(url(cohort, hong_b), json=body, headers=admin)
        assert conflict.status_code == 409
        assert conflict.json()["error"]["code"] == code

    # 비우면 자동으로 되돌린다
    back = await client.put(url(cohort, hong_a), json=link(), headers=admin)
    assert (back.json()["zep_nickname"], back.json()["zep_nickname_source"]) == (
        "AH_07_홍길동A",
        "auto",
    )

    bad = await client.put(url(cohort, kim), json=link(paused_from="2026-12-01"), headers=admin)
    assert bad.status_code == 422
    assert bad.json()["error"]["code"] == "invalid_student_attendance"
    assert (
        await client.put(url(cohort, kim), json=link(discord_user_id="12"), headers=admin)
    ).status_code == 422

    other = await create_cohort()
    assert (await client.put(url(other, kim), json=link(), headers=admin)).status_code == 404
    missing = f"/api/v1/admin/cohorts/{uuid.uuid4()}/attendance/roster"
    assert (await client.get(missing, headers=admin)).status_code == 404


async def test_roster_permissions(client: AsyncClient, settings: Settings) -> None:
    cohort, other = await create_cohort(), await create_cohort()
    (kim,) = await _students(cohort, "김수강")
    reader = await _staff(settings, {"attendance.roster.read"}, cohort)
    manager = await _staff(settings, {"attendance.roster.read", "attendance.roster.manage"}, cohort)

    assert (await client.get(url(cohort))).status_code == 401
    assert (await client.get(url(cohort), headers=reader)).status_code == 200
    assert (await client.get(url(other), headers=reader)).status_code == 403
    assert (await client.put(url(cohort, kim), json=link(), headers=reader)).status_code == 403
    assert (await client.put(url(cohort, kim), json=link(), headers=manager)).status_code == 200


# ---------------------------------------------------------------- HRD 훈련생 ID (T50)
async def test_roster_shows_hrd_trainee_id(client: AsyncClient, admin: dict[str, str]) -> None:
    """명단 동기화가 채운 HRD 훈련생 ID를 보여 주기만 한다 (예전 연결 API는 없앰)."""
    cohort = await create_cohort()
    repo = TortoiseStudentRepository()
    kim = make_student(cohort_id=cohort.id, name="김오즈", hrd_trainee_id="100000000001")
    lee = make_student(cohort_id=cohort.id, name="이오즈")
    for s in (kim, lee):
        await repo.add(s)
    data = (await client.get(url(cohort), headers=admin)).json()
    rows = {r["student_id"]: r["hrd_trainee_id"] for r in data["items"]}
    assert rows == {str(kim.id): "100000000001", str(lee.id): None}
    assert data["counts"]["hrd_unlinked"] == 1
    for removed in ("link", "trainees"):
        method = client.post if removed == "link" else client.get
        assert (await method(hrd(cohort, removed), headers=admin)).status_code in (404, 405)


# 테스트 설정은 HRD_DRIVER=console (출결 행 없음)
@pytest.fixture
async def http_client(app: FastAPI) -> AsyncIterator[None]:
    """HRD 의존성이 꺼내는 공용 HTTP 클라이언트 (console 드라이버라 호출하지 않는다)."""
    app.state.http_client = httpx.AsyncClient()
    yield
    await app.state.http_client.aclose()


def hrd(cohort: Cohort, path: str) -> str:
    return f"/api/v1/admin/cohorts/{cohort.id}/attendance/hrd/{path}"


# ---------------------------------------------------------------- HRD 다시 동기화 (AT-8b, T49)
@pytest.mark.usefixtures("http_client")
async def test_hrd_resync(client: AsyncClient, admin: dict[str, str]) -> None:
    cohort = await create_cohort()
    ok = await client.post(hrd(cohort, "sync"), json={"date": "2026-01-05"}, headers=admin)
    assert ok.status_code == 200, ok.text
    assert ok.json() == {
        "date": "2026-01-05",
        "hrd_rows": 0,  # console 드라이버는 출결 행이 없다
        "created": 0,
        "updated": 0,
        "unlinked": 0,
        "recheck_match": 0,
        "recheck_mismatch": 0,
    }
    assert (
        await AuditLogModel.filter(action="attendance.hrd.resync", target_id=cohort.id).count() == 1
    )

    future = await client.post(hrd(cohort, "sync"), json={"date": "2100-01-01"}, headers=admin)
    assert future.status_code == 422
    assert future.json()["error"]["code"] == "attendance_hrd_sync_future"

    hrd_cohort = await TortoiseHrdNetBootcampCohortRepository().get(cohort.hrd_net_cohort_id)
    assert hrd_cohort is not None
    await HrdNetBootcampModel.filter(id=hrd_cohort.hrd_net_bootcamp_id).update(hrd_net_id=None)
    missing = await client.post(hrd(cohort, "sync"), json={"date": "2026-01-05"}, headers=admin)
    assert missing.json()["error"]["code"] == "hrd_course_missing"


@pytest.mark.usefixtures("http_client")
async def test_hrd_resync_permissions(client: AsyncClient, settings: Settings) -> None:
    cohort, other = await create_cohort(), await create_cohort()
    reader = await _staff(settings, {"attendance.monitor.read"}, cohort)
    manager = await _staff(
        settings, {"attendance.monitor.read", "attendance.monitor.manage"}, cohort
    )
    body = {"date": "2026-01-05"}

    assert (await client.post(hrd(cohort, "sync"), json=body)).status_code == 401
    assert (await client.post(hrd(cohort, "sync"), json=body, headers=reader)).status_code == 403
    assert (await client.post(hrd(other, "sync"), json=body, headers=manager)).status_code == 403
    assert (await client.post(hrd(cohort, "sync"), json=body, headers=manager)).status_code == 200
