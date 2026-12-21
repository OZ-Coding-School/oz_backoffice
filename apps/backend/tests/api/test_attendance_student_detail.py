"""수강생 출결 상세 API (AT-14d, decisions T70)."""

import uuid
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from app.cli import create_super_admin
from app.contexts.academy.domain.entities import Cohort, Student
from app.contexts.academy.infrastructure.repositories import TortoiseStudentRepository
from app.contexts.attendance.domain.correction import CorrectionStatus
from app.contexts.attendance.domain.enums import BreakKind, HistoryType
from app.contexts.attendance.domain.hrd_sync import HrdDayValues
from app.contexts.attendance.domain.state import HistoryDraft, IntervalRow
from app.contexts.attendance.infrastructure.models import AttendanceCorrectionModel
from app.contexts.attendance.infrastructure.repositories import (
    TortoiseAttendanceRecordStore,
    TortoiseZepRecordStore,
)
from app.contexts.identity.domain.entities import User
from app.contexts.identity.infrastructure.repositories import TortoiseUserRepository
from app.contexts.mentoring.infrastructure.models.settings import PublicHolidayModel
from app.core.clock import FixedClock
from app.core.config import Settings
from app.core.security import JWTService
from app.shared.time import KST
from tests.factories.academy import create_cohort, make_student
from tests.factories.access import give_permissions
from tests.factories.staff_review import create_applicant

pytestmark = pytest.mark.api

DAY = date(2026, 12, 17)  # 목요일


def kst(hour: int, minute: int = 0, day: date = DAY) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=KST)


def bearer(settings: Settings, user: User) -> dict[str, str]:
    token, _ = JWTService(settings).encode(str(user.id), "access", now=datetime.now(UTC))
    return {"Authorization": f"Bearer {token}"}


def url(cohort: Cohort, student_id: object, suffix: str = "") -> str:
    return f"/api/v1/admin/cohorts/{cohort.id}/attendance/students/{student_id}{suffix}"


async def _reader(settings: Settings, cohort: Cohort) -> dict[str, str]:
    user = await create_applicant()
    user.approve(now=datetime.now(UTC))
    await TortoiseUserRepository().save(user)
    await give_permissions(user.id, {"attendance.monitor.read"}, cohort_ids=(cohort.id,))
    return bearer(settings, user)


def _interval(
    kind: BreakKind, start: datetime, minutes: int, *, seq: int | None = None, counted: bool = False
) -> IntervalRow:
    return IntervalRow(
        id=uuid.uuid4(),
        kind=kind,
        started_at=start,
        start=None,
        ended_at=start + timedelta(minutes=minutes),
        minutes=minutes,
        over_limit_seq=seq,
        counted_as_break=counted,
    )


async def _hrd(cohort: Cohort, student: Student, day: date, values: HrdDayValues) -> None:
    await TortoiseAttendanceRecordStore().save_hrd(
        cohort.id,
        day,
        created={student.id: values},
        changed={},
        seen=[student.id],
        now=kst(18, 0, day),
        recheck=False,
    )


async def _correction(cohort: Cohort, student: Student, day: date, status: str) -> None:
    await AttendanceCorrectionModel.create(
        cohort_id=cohort.id,
        student_id=student.id,
        attend_date=day,
        status=status,
        requested_codes=["03"],
        reason="사유",
        requested_at=kst(9, 0, day + timedelta(days=1)),
        reflected_at=kst(9, 0, day + timedelta(days=2)) if status == "REFLECTED" else None,
        reflected_hrd_status_code="03" if status == "REFLECTED" else None,
    )


async def _setup(cohort: Cohort) -> tuple[Student, IntervalRow, IntervalRow]:
    kim = make_student(cohort_id=cohort.id, name="김수강")
    kim.hrd_trainee_id = "T1"
    await TortoiseStudentRepository().add(kim)
    await PublicHolidayModel.create(holiday_date=date(2026, 12, 25), name="성탄절")
    zep = TortoiseZepRecordStore()
    wed = date(2026, 12, 16)
    await zep.save_zep(
        cohort.id,
        kim.id,
        wed,
        presence=None,
        breaks=[_interval(BreakKind.CAMERA_OFF, kst(11, 0, wed), 20)],
        histories=[
            HistoryDraft(HistoryType.FIRST_ENTRY, kst(9, 50, wed), False),
            HistoryDraft(HistoryType.READY, kst(9, 55, wed), False),
        ],
    )
    camera = _interval(BreakKind.CAMERA_OFF, kst(14, 20), 28, seq=1)
    away = _interval(BreakKind.ZEP_EXIT, kst(15, 5), 37, counted=True)
    await zep.save_zep(
        cohort.id,
        kim.id,
        DAY,
        presence=None,
        breaks=[camera, away],
        histories=[
            HistoryDraft(HistoryType.FIRST_ENTRY, kst(9, 52), False),
            HistoryDraft(HistoryType.READY, kst(9, 58), False),
            HistoryDraft(HistoryType.BREAK_OVER_LIMIT, kst(14, 30), True, break_id=camera.id),
            HistoryDraft(HistoryType.MID_EXIT, kst(15, 5), False),
            HistoryDraft(HistoryType.EXIT_OVER_LIMIT, kst(15, 15), True, break_id=away.id),
            HistoryDraft(HistoryType.REENTRY, kst(15, 40), False, break_id=away.id),
        ],
    )
    # 지난달 확인 대기도 날짜 무관 건수에 든다
    await zep.save_zep(
        cohort.id,
        kim.id,
        date(2026, 11, 30),
        presence=None,
        breaks=[],
        histories=[HistoryDraft(HistoryType.NO_CHECKOUT, kst(23, 59, date(2026, 11, 30)), True)],
    )
    await _hrd(cohort, kim, date(2026, 12, 15), HrdDayValues(615, 1130, "02", "지각"))
    await _hrd(cohort, kim, wed, HrdDayValues(596, 1130, "01", "출석"))
    await _hrd(cohort, kim, DAY, HrdDayValues(596, None, "01", "출석"))
    await _correction(cohort, kim, date(2026, 12, 15), CorrectionStatus.PENDING)
    await _correction(cohort, kim, date(2026, 12, 9), CorrectionStatus.REFLECTED)
    return kim, camera, away


async def test_student_month(app: FastAPI, client: AsyncClient, settings: Settings) -> None:
    app.state.clock = FixedClock(kst(18, 0))
    cohort = await create_cohort("SD", cohort_number=8)
    kim, _, _ = await _setup(cohort)
    reader = await _reader(settings, cohort)

    res = await client.get(url(cohort, kim.id), headers=reader)
    assert res.status_code == 200, res.text
    body = res.json()
    assert (body["month"], body["today"]) == ("2026-12", "2026-12-17")
    student = body["student"]
    assert (student["name"], student["hrd_trainee_id"], student["month_break_warnings"]) == (
        "김수강",
        "T1",
        1,
    )
    days = {d["date"]: d for d in body["days"]}
    assert len(days) == 31
    assert days["2026-12-25"]["no_class_reason"] == "public_holiday"
    assert days["2026-12-25"]["holiday_name"] == "성탄절"
    assert days["2026-12-19"]["no_class_reason"] == "not_class_day"
    assert days["2026-12-15"]["hrd"] == {
        "status_code": "02",
        "status_name": "지각",
        "entry_time": "10:15",
        "exit_time": "18:50",
    }
    assert days["2026-12-15"]["correction"] == "PENDING"
    assert days["2026-12-09"]["correction"] == "REFLECTED"
    assert days["2026-12-17"]["pending_checks"] == 2
    assert days["2026-12-18"]["hrd"] is None
    assert body["summary"] == {
        "class_days": 22,
        "class_days_elapsed": 13,
        "hrd": [
            {"code": "01", "name": "출석", "count": 2},
            {"code": "02", "name": "지각", "count": 1},
        ],
        "pending_total": 3,
        "pending_today": 2,
        "break_warnings": 1,
        "break_average_minutes": 43,  # (20 + 65) / 2 반올림
        "break_max_minutes": 65,
        "break_limit_minutes": 80,
        "corrections_pending": 1,
        "corrections_reflected": 1,
    }
    assert body["viewer"] == {"can_check": False, "can_correct": False}

    admin = await create_super_admin("boss@nextrunners.co.kr", settings=settings)
    admin_view = await client.get(url(cohort, kim.id), headers=bearer(settings, admin.user))
    assert admin_view.json()["viewer"] == {"can_check": True, "can_correct": True}

    november = await client.get(url(cohort, kim.id), headers=reader, params={"month": "2026-11"})
    nov = november.json()
    assert len(nov["days"]) == 30
    assert nov["student"]["month_break_warnings"] == 1  # 이번 달 기준
    assert nov["summary"]["break_warnings"] == 0
    assert nov["summary"]["pending_total"] == 3
    assert nov["days"][29]["pending_checks"] == 1

    bad = await client.get(url(cohort, kim.id), headers=reader, params={"month": "2026-13"})
    assert bad.json()["error"]["code"] == "invalid_attendance_month"
    missing = await client.get(url(cohort, uuid.uuid4()), headers=reader)
    assert missing.status_code == 404


async def test_student_day(app: FastAPI, client: AsyncClient, settings: Settings) -> None:
    app.state.clock = FixedClock(kst(18, 0))
    cohort = await create_cohort("SD", cohort_number=9)
    kim, camera, away = await _setup(cohort)
    reader = await _reader(settings, cohort)

    res = await client.get(url(cohort, kim.id, "/days/2026-12-17"), headers=reader)
    assert res.status_code == 200, res.text
    body = res.json()
    assert (body["class_day"], body["schedule"]["start"], body["schedule"]["end"]) == (
        True,
        "10:00",
        "18:50",
    )
    assert body["hrd"]["entry_time"] == "09:56"
    assert body["hrd_fetched_at"] is not None
    assert (body["break_minutes"], body["break_count"], body["break_limit_minutes"]) == (65, 2, 80)
    segments = [
        (s["kind"], s["start"][11:16], s["end"] and s["end"][11:16]) for s in body["segments"]
    ]
    # 시각은 UTC로 나간다 (KST − 9시간)
    assert segments == [
        ("ZEP_ONLINE", "00:52", "06:05"),
        ("ZEP_ONLINE", "06:40", None),
        ("CAMERA_ON", "00:58", "05:20"),
        ("CAMERA_ON", "05:48", "06:05"),
        ("CAMERA_ON", "06:42", None),
        ("CAMERA_OFF", "05:20", "05:48"),
        ("ZEP_EXIT", "06:05", "06:42"),
    ]
    first, second = body["breaks"]
    assert (first["id"], first["over_minutes"], first["warning_seq"], first["counted"]) == (
        str(camera.id),
        8,  # 1회 제한 20분
        1,
        True,
    )
    assert [h["type"] for h in first["histories"]] == ["BREAK_OVER_LIMIT"]
    assert (second["id"], second["over_minutes"], second["counted"]) == (str(away.id), 17, True)
    assert [h["type"] for h in second["histories"]] == ["EXIT_OVER_LIMIT", "REENTRY"]

    holiday = (await client.get(url(cohort, kim.id, "/days/2026-12-25"), headers=reader)).json()
    assert (holiday["class_day"], holiday["holiday_name"]) == (False, "성탄절")
    assert (holiday["segments"], holiday["breaks"], holiday["hrd"]) == ([], [], None)


async def test_student_detail_permissions(client: AsyncClient, settings: Settings) -> None:
    cohort = await create_cohort("SD", cohort_number=10)
    other = await create_cohort("SE", cohort_number=1)
    kim = make_student(cohort_id=cohort.id, name="김수강")
    await TortoiseStudentRepository().add(kim)
    assert (await client.get(url(cohort, kim.id))).status_code == 401
    elsewhere = await _reader(settings, other)
    assert (await client.get(url(cohort, kim.id), headers=elsewhere)).status_code == 403
    # 다른 기수 수강생은 찾지 못한다
    assert (await client.get(url(other, kim.id), headers=elsewhere)).status_code == 404
    day = await client.get(url(other, kim.id, "/days/2026-12-17"), headers=elsewhere)
    assert day.status_code == 404
