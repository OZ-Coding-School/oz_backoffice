"""출결 히스토리 조회 API (AT-12a·재설계 R-2, decisions T53·T80·T82·T84)."""

import uuid
from datetime import UTC, date, datetime, timedelta

import pytest
from httpx import AsyncClient

from app.cli import create_super_admin
from app.contexts.academy.domain.entities import Cohort, Student
from app.contexts.academy.infrastructure.repositories import TortoiseStudentRepository
from app.contexts.attendance.domain.enums import (
    BreakEndReason,
    BreakKind,
    HistoryType,
    WarningDecision,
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


def _interval(kind: BreakKind, start: datetime, minutes: int, **values: object) -> IntervalRow:
    return IntervalRow(
        id=uuid.uuid4(),
        kind=kind,
        started_at=start,
        start=SlackRef("1.1", "시작"),
        ended_at=start + timedelta(minutes=minutes),
        end=SlackRef("2.2", "끝"),
        end_reason=BreakEndReason.RETURNED,
        minutes=minutes,
        **values,  # type: ignore[arg-type]  # 테스트용 키워드
    )


async def _day(student: Student) -> tuple[IntervalRow, IntervalRow]:
    """그날: 09:55 준비, 10:30~11:30 카메라 OFF 60분(1회 초과), 13:59 퇴장 ~ 14:30 복귀 31분
    (14:20부터 1일 80분 초과 → 11분 불참)."""
    camera = _interval(
        BreakKind.CAMERA_OFF,
        kst(10, 30),
        60,
        over_limit_at=kst(10, 50),
        warning_decision=WarningDecision.PENDING,
    )
    exit_ = _interval(BreakKind.ZEP_EXIT, kst(13, 59), 31, overflow_minutes=11)
    draft = HistoryDraft
    await TortoiseZepRecordStore().save_zep(
        student.cohort_id,
        student.id,
        DAY,
        presence=Presence(online=True, online_at=kst(14, 30), ready_at=kst(9, 55)),
        breaks=[camera, exit_],
        histories=[
            draft(HistoryType.ZEP_ENTER, kst(9, 54), message=SlackRef("0.1", "입장")),
            draft(HistoryType.READY, kst(9, 55)),
            draft(HistoryType.BREAK_START, kst(10, 30), camera.id),
            draft(HistoryType.BREAK_OVER_LIMIT, kst(10, 50), camera.id),
            draft(HistoryType.BREAK_END, kst(11, 30), camera.id),
            draft(HistoryType.BREAK_START, kst(13, 59), exit_.id, SlackRef("3.3", "퇴장")),
            draft(HistoryType.DAILY_BREAK_OVER, kst(14, 20), exit_.id),
            draft(HistoryType.BREAK_END, kst(14, 30), exit_.id, SlackRef("4.4", "카메라 ON")),
        ],
    )
    return camera, exit_


async def _history(student: Student, type_: HistoryType) -> AttendanceHistoryModel:
    row = await AttendanceHistoryModel.filter(student_id=student.id, type=type_).first()
    assert row is not None
    return row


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
        "BREAK_END",
        "DAILY_BREAK_OVER",
        "BREAK_START",
        "BREAK_END",
        "BREAK_OVER_LIMIT",
        "BREAK_START",
        "READY",
        "ZEP_ENTER",
    ]
    assert body["counts"] == {"record": 6, "entry_check": 0, "alert": 2, "correction": 0}
    assert body["next_cursor"] is None
    end = body["items"][0]
    assert (end["student_name"], end["group"], end["message_text"]) == (
        "김수강",
        "RECORD",
        "카메라 ON",
    )
    assert end["interval"] == {
        "id": end["interval"]["id"],
        "kind": "ZEP_EXIT",
        "started_at": "2026-12-10T04:59:00Z",
        "ended_at": "2026-12-10T05:30:00Z",
        "end_reason": "RETURNED",
        "minutes": 31,
        "overflow_minutes": 11,
        "over_limit_at": None,
        "warning_decision": None,
    }

    alerts = await client.get(url(cohort), params={"group": "ALERT"}, headers=reader)
    assert [i["type"] for i in alerts.json()["items"]] == ["DAILY_BREAK_OVER", "BREAK_OVER_LIMIT"]
    assert alerts.json()["counts"]["record"] == 6  # 건수는 묶음 조건을 빼고

    typed = await client.get(
        url(cohort), params=[("type", "READY"), ("type", "ZEP_ENTER")], headers=reader
    )
    assert [i["type"] for i in typed.json()["items"]] == ["READY", "ZEP_ENTER"]
    other_day = await client.get(url(cohort), params={"from": "2026-12-11"}, headers=reader)
    assert other_day.json()["items"] == []

    first = await client.get(url(cohort), params={"limit": 5}, headers=reader)
    cursor = first.json()["next_cursor"]
    assert cursor == first.json()["items"][-1]["id"]
    rest = await client.get(url(cohort), params={"limit": 5, "cursor": cursor}, headers=reader)
    assert [i["type"] for i in rest.json()["items"]] == ["BREAK_START", "READY", "ZEP_ENTER"]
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
    assert res.json()["interval"]["warning_decision"] == "PENDING"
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
    reentry = await _history(kim, HistoryType.BREAK_OVER_LIMIT)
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
    reentry = await _history(kim, HistoryType.BREAK_OVER_LIMIT)
    res = await client.post(url(cohort, reentry.id, "/check"), json={}, headers=admin)
    assert res.status_code in (404, 405)
