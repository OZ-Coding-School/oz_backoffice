"""출결 히스토리 조회·확인 API (AT-12a·AT-13c-1, decisions T53·T54 ④·T56·T61)."""

import uuid
from datetime import UTC, date, datetime, timedelta

import pytest
from httpx import AsyncClient

from app.cli import create_super_admin
from app.contexts.academy.domain.entities import Cohort, Student
from app.contexts.academy.infrastructure.repositories import TortoiseStudentRepository
from app.contexts.attendance.domain.enums import (
    BreakKind,
    HistoryType,
)
from app.contexts.attendance.domain.state import HistoryDraft, IntervalRow, Presence, SlackRef
from app.contexts.attendance.infrastructure.models import (
    AttendanceHistoryModel,
)
from app.contexts.attendance.infrastructure.repositories import TortoiseZepRecordStore
from app.contexts.identity.domain.entities import User
from app.contexts.identity.infrastructure.repositories import TortoiseUserRepository
from app.core.config import Settings
from app.core.security import JWTService
from app.shared.time import KST
from tests.factories.academy import create_cohort, make_student
from tests.factories.access import give_permissions
from tests.factories.staff_review import create_applicant

pytestmark = pytest.mark.api

DAY = date(2026, 12, 10)  # 목요일, 기본 일정 · 하루 휴식 80분


NO_ACTION = {"memo": "확인", "action": "NO_ACTION"}


def kst(hour: int, minute: int = 0, day: date = DAY) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=KST)


def bearer(settings: Settings, user: User) -> dict[str, str]:
    token, _ = JWTService(settings).encode(str(user.id), "access", now=datetime.now(UTC))
    return {"Authorization": f"Bearer {token}"}


def url(cohort: Cohort, history_id: uuid.UUID | None = None, suffix: str = "") -> str:
    base = f"/api/v1/admin/cohorts/{cohort.id}/attendance/histories"
    return f"{base}/{history_id}{suffix}" if history_id else base


async def _staff(settings: Settings, codes: set[str], cohort: Cohort) -> dict[str, str]:
    user = await create_applicant()
    user.approve(now=datetime.now(UTC))
    await TortoiseUserRepository().save(user)
    await give_permissions(user.id, codes, cohort_ids=(cohort.id,))
    return bearer(settings, user)


async def _student(cohort: Cohort, name: str = "김수강") -> Student:
    student = make_student(cohort_id=cohort.id, name=name)
    await TortoiseStudentRepository().add(student)
    return student


def _interval(kind: BreakKind, start: datetime, minutes: int) -> IntervalRow:
    return IntervalRow(
        id=uuid.uuid4(),
        kind=kind,
        started_at=start,
        start=SlackRef("1.1", "시작"),
        ended_at=start + timedelta(minutes=minutes),
        end=SlackRef("2.2", "끝"),
        minutes=minutes,
    )


async def _day(student: Student) -> tuple[IntervalRow, IntervalRow]:
    """그날: 09:55 준비, 10:30~11:30 카메라 OFF 60분, 14:00~14:30 ZEP 퇴실(제한 초과) 후 재입실."""
    camera = _interval(BreakKind.CAMERA_OFF, kst(10, 30), 60)
    exit_ = _interval(BreakKind.ZEP_EXIT, kst(14), 30)
    await TortoiseZepRecordStore().save_zep(
        student.cohort_id,
        student.id,
        DAY,
        presence=Presence(online=True, online_at=kst(14, 30), ready_at=kst(9, 55)),
        breaks=[camera, exit_],
        histories=[
            HistoryDraft(
                HistoryType.FIRST_ENTRY, kst(9, 54), False, message=SlackRef("0.1", "입장")
            ),
            HistoryDraft(HistoryType.READY, kst(9, 55), False),
            HistoryDraft(HistoryType.BREAK_OVER_LIMIT, kst(10, 50), False, camera.id),
            HistoryDraft(HistoryType.EXIT_OVER_LIMIT, kst(14, 20), True, exit_.id),
            HistoryDraft(
                HistoryType.REENTRY, kst(14, 30), False, exit_.id, SlackRef("3.3", "재입장")
            ),
        ],
    )
    return camera, exit_


async def _history(student: Student, type_: HistoryType) -> AttendanceHistoryModel:
    return await AttendanceHistoryModel.get(student_id=student.id, type=type_)


@pytest.fixture
async def admin(settings: Settings) -> dict[str, str]:
    result = await create_super_admin("boss@nextrunners.co.kr", settings=settings)
    return bearer(settings, result.user)


async def test_list_counts_filters_and_cursor(client: AsyncClient, settings: Settings) -> None:
    cohort = await create_cohort("AH", cohort_number=7)
    kim = await _student(cohort)
    await _day(kim)
    reader = await _staff(settings, {"attendance.monitor.read"}, cohort)

    res = await client.get(url(cohort), headers=reader)
    assert res.status_code == 200
    body = res.json()
    assert [i["type"] for i in body["items"]] == [
        "REENTRY",
        "EXIT_OVER_LIMIT",
        "BREAK_OVER_LIMIT",
        "READY",
        "FIRST_ENTRY",
    ]
    assert body["counts"] == {"pending": 1, "done": 0, "reference": 4}
    assert body["next_cursor"] is None
    reentry = body["items"][0]
    assert (reentry["student_name"], reentry["needs_check"], reentry["message_text"]) == (
        "김수강",
        False,
        "재입장",
    )
    assert reentry["interval"]["kind"] == "ZEP_EXIT"
    assert reentry["interval"]["minutes"] == 30

    pending = await client.get(url(cohort), params={"check": "pending"}, headers=reader)
    assert [i["type"] for i in pending.json()["items"]] == ["EXIT_OVER_LIMIT"]
    assert pending.json()["counts"]["reference"] == 4  # 건수는 확인 조건을 빼고

    typed = await client.get(
        url(cohort), params=[("type", "READY"), ("type", "FIRST_ENTRY")], headers=reader
    )
    assert [i["type"] for i in typed.json()["items"]] == ["READY", "FIRST_ENTRY"]
    other_day = await client.get(url(cohort), params={"from": "2026-12-11"}, headers=reader)
    assert other_day.json()["items"] == []

    first = await client.get(url(cohort), params={"limit": 3}, headers=reader)
    cursor = first.json()["next_cursor"]
    assert cursor == first.json()["items"][-1]["id"]
    rest = await client.get(url(cohort), params={"limit": 3, "cursor": cursor}, headers=reader)
    assert [i["type"] for i in rest.json()["items"]] == ["READY", "FIRST_ENTRY"]
    assert rest.json()["next_cursor"] is None


async def test_detail_and_not_found(client: AsyncClient, admin: dict[str, str]) -> None:
    cohort, other = (
        await create_cohort("AH", cohort_number=7),
        await create_cohort("AI", cohort_number=8),
    )
    kim = await _student(cohort)
    camera, _ = await _day(kim)
    over = await _history(kim, HistoryType.BREAK_OVER_LIMIT)
    res = await client.get(url(cohort, over.id), headers=admin)
    assert res.status_code == 200
    assert res.json()["interval"]["id"] == str(camera.id)
    assert res.json()["interval"]["kind"] == "CAMERA_OFF"
    missing = await client.get(url(other, over.id), headers=admin)
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "attendance_history_not_found"


async def test_permissions(client: AsyncClient, settings: Settings) -> None:
    cohort, other = (
        await create_cohort("AH", cohort_number=7),
        await create_cohort("AI", cohort_number=8),
    )
    kim = await _student(cohort)
    await _day(kim)
    reentry = await _history(kim, HistoryType.EXIT_OVER_LIMIT)
    assert (await client.get(url(cohort))).status_code == 401
    reader = await _staff(settings, {"attendance.monitor.read"}, cohort)
    assert (await client.get(url(cohort, reentry.id), headers=reader)).status_code == 200
    elsewhere = await _staff(settings, {"attendance.monitor.manage"}, other)
    assert (await client.get(url(cohort), headers=elsewhere)).status_code == 403


async def test_check_api_is_gone(client: AsyncClient, admin: dict[str, str]) -> None:
    """T82: 히스토리 확인 처리 API를 없앴다 (1회 초과 처리는 R-3에서 Slack 버튼으로)."""
    cohort = await create_cohort("AH", cohort_number=7)
    kim = await _student(cohort)
    await _day(kim)
    reentry = await _history(kim, HistoryType.EXIT_OVER_LIMIT)
    res = await client.post(url(cohort, reentry.id, "/check"), json={}, headers=admin)
    assert res.status_code in (404, 405)
