"""출결 메모 API와 하루·월 응답의 메모·경고 결정 정보 (R-5b, decisions T90 ⑤⑥)."""

import uuid
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from app.cli import create_super_admin
from app.contexts.academy.domain.entities import Cohort, Student
from app.contexts.academy.infrastructure.repositories import TortoiseStudentRepository
from app.contexts.attendance.domain.enums import BreakEndReason, BreakKind, WarningDecision
from app.contexts.attendance.domain.state import IntervalRow
from app.contexts.attendance.infrastructure.models import AttendanceBreakModel
from app.contexts.attendance.infrastructure.repositories import TortoiseZepRecordStore
from app.contexts.audit.infrastructure.models import AuditLogModel
from app.contexts.identity.domain.entities import User
from app.contexts.identity.infrastructure.repositories import TortoiseUserRepository
from app.core.clock import FixedClock
from app.core.config import Settings
from app.core.security import JWTService
from app.shared.time import KST
from tests.factories.academy import create_cohort, make_student
from tests.factories.access import give_permissions
from tests.factories.staff_review import create_applicant

pytestmark = pytest.mark.api

DAY = date(2026, 12, 17)


def kst(hour: int, minute: int = 0) -> datetime:
    return datetime(DAY.year, DAY.month, DAY.day, hour, minute, tzinfo=KST)


def bearer(settings: Settings, user: User) -> dict[str, str]:
    token, _ = JWTService(settings).encode(str(user.id), "access", now=datetime.now(UTC))
    return {"Authorization": f"Bearer {token}"}


def url(cohort: Cohort, student_id: object, suffix: str = "") -> str:
    return f"/api/v1/admin/cohorts/{cohort.id}/attendance/students/{student_id}{suffix}"


async def _staff(settings: Settings, cohort: Cohort, *codes: str) -> tuple[User, dict[str, str]]:
    user = await create_applicant()
    user.approve(now=datetime.now(UTC))
    await TortoiseUserRepository().save(user)
    await give_permissions(user.id, set(codes), cohort_ids=(cohort.id,))
    return user, bearer(settings, user)


async def _student(cohort: Cohort) -> Student:
    kim = make_student(cohort_id=cohort.id, name="김수강")
    await TortoiseStudentRepository().add(kim)
    return kim


async def test_notes_crud(app: FastAPI, client: AsyncClient, settings: Settings) -> None:
    app.state.clock = FixedClock(kst(18, 0))
    cohort = await create_cohort("NT", cohort_number=1)
    kim = await _student(cohort)
    writer, writer_h = await _staff(
        settings, cohort, "attendance.monitor.read", "attendance.monitor.manage"
    )
    _, other_h = await _staff(
        settings, cohort, "attendance.monitor.read", "attendance.monitor.manage"
    )
    notes = url(cohort, kim.id, "/days/2026-12-17/notes")

    created = await client.post(notes, headers=writer_h, json={"body": "  병원 진료로 늦음  "})
    assert created.status_code == 201, created.text
    note = created.json()
    assert (note["body"], note["mine"], note["author_id"]) == (
        "병원 진료로 늦음",
        True,
        str(writer.id),
    )
    assert note["author_name"] == writer.name
    await client.post(notes, headers=other_h, json={"body": "다른 운영진 메모"})

    # 하루 응답에 쓴 순서로, 보는 사람 기준 mine
    day = (await client.get(url(cohort, kim.id, "/days/2026-12-17"), headers=other_h)).json()
    assert [(n["body"], n["mine"]) for n in day["notes"]] == [
        ("병원 진료로 늦음", False),
        ("다른 운영진 메모", True),
    ]
    month = (await client.get(url(cohort, kim.id), headers=writer_h)).json()
    counts = {d["date"]: d["note_count"] for d in month["days"]}
    assert (counts["2026-12-17"], counts["2026-12-16"]) == (2, 0)

    # 작성자 본인만 고치고 지운다
    one = f"{notes}/{note['id']}"
    denied = await client.patch(one, headers=other_h, json={"body": "남의 메모"})
    assert (denied.status_code, denied.json()["error"]["code"]) == (403, "note_not_author")
    assert (await client.delete(one, headers=other_h)).status_code == 403
    admin = await create_super_admin("boss@nextrunners.co.kr", settings=settings)
    admin_h = bearer(settings, admin.user)
    assert (await client.delete(one, headers=admin_h)).status_code == 403

    updated = await client.patch(one, headers=writer_h, json={"body": "병원 진료 (확인서 받음)"})
    assert updated.status_code == 200, updated.text
    assert updated.json()["body"] == "병원 진료 (확인서 받음)"

    # 다른 날짜 경로로는 찾지 못한다
    wrong = url(cohort, kim.id, f"/days/2026-12-16/notes/{note['id']}")
    assert (await client.delete(wrong, headers=writer_h)).status_code == 404
    assert (await client.delete(one, headers=writer_h)).status_code == 204
    assert (await client.delete(one, headers=writer_h)).status_code == 404

    logs = await AuditLogModel.filter(target_id=uuid.UUID(note["id"])).order_by("created_at")
    assert [log.action for log in logs] == [
        "attendance.note.create",
        "attendance.note.update",
        "attendance.note.delete",
    ]
    assert logs[1].before["body"] == "병원 진료로 늦음"  # type: ignore[index]  # JSON 칸
    assert logs[2].after is None


async def test_notes_validation_and_permissions(client: AsyncClient, settings: Settings) -> None:
    cohort = await create_cohort("NT", cohort_number=2)
    other = await create_cohort("NU", cohort_number=1)
    kim = await _student(cohort)
    notes = url(cohort, kim.id, "/days/2026-12-17/notes")
    _, manager = await _staff(settings, cohort, "attendance.monitor.manage")
    _, reader = await _staff(settings, cohort, "attendance.monitor.read")

    assert (await client.post(notes, json={"body": "메모"})).status_code == 401
    assert (await client.post(notes, headers=reader, json={"body": "메모"})).status_code == 403
    blank = await client.post(notes, headers=manager, json={"body": "   "})
    assert (blank.status_code, blank.json()["error"]["code"]) == (422, "note_body_required")
    long = await client.post(notes, headers=manager, json={"body": "가" * 1001})
    assert (long.status_code, long.json()["error"]["code"]) == (422, "note_body_too_long")
    assert (
        await client.post(notes, headers=manager, json={"body": "가" * 1000})
    ).status_code == 201

    # 다른 기수의 수강생에는 쓰지 못한다
    _, other_manager = await _staff(settings, other, "attendance.monitor.manage")
    elsewhere = url(other, kim.id, "/days/2026-12-17/notes")
    missing = await client.post(elsewhere, headers=other_manager, json={"body": "메모"})
    assert (missing.status_code, missing.json()["error"]["code"]) == (404, "student_not_found")


async def test_day_break_decision_fields(
    app: FastAPI, client: AsyncClient, settings: Settings
) -> None:
    app.state.clock = FixedClock(kst(18, 0))
    cohort = await create_cohort("NT", cohort_number=3)
    kim = await _student(cohort)
    decider, reader = await _staff(settings, cohort, "attendance.monitor.read")
    row = IntervalRow(
        id=uuid.uuid4(),
        kind=BreakKind.CAMERA_OFF,
        started_at=kst(14, 0),
        start=None,
        ended_at=kst(14, 30),
        end_reason=BreakEndReason.RETURNED,
        minutes=30,
        over_limit_at=kst(14, 20),
        warning_decision=WarningDecision.PENDING,
    )
    await TortoiseZepRecordStore().save_zep(
        cohort.id, kim.id, DAY, presence=None, breaks=[row], histories=[]
    )
    decided = kst(15, 0) + timedelta(minutes=1)
    await AttendanceBreakModel.filter(id=row.id).update(
        warning_decision=WarningDecision.WARNED,
        warning_reason="반복 초과",
        decided_by_id=decider.id,
        decided_at=decided,
    )

    body = (await client.get(url(cohort, kim.id, "/days/2026-12-17"), headers=reader)).json()
    (b,) = body["breaks"]
    assert (b["warning_decision"], b["warning_reason"], b["decided_by_name"]) == (
        "WARNED",
        "반복 초과",
        decider.name,
    )
    assert datetime.fromisoformat(b["decided_at"]) == decided
    assert body["notes"] == []
