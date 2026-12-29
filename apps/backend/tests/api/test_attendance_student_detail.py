"""수강생 출결 상세 API (AT-14d, decisions T70)."""

import uuid
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from app.cli import create_super_admin
from app.contexts.academy.domain.entities import Cohort, Student
from app.contexts.academy.infrastructure.repositories import TortoiseStudentRepository
from app.contexts.attendance.domain.enums import (
    BreakEndReason,
    BreakKind,
    DeliveryChannel,
    DeliveryKind,
    DeliveryStatus,
    HistoryType,
    WarningDecision,
)
from app.contexts.attendance.domain.hrd_sync import HrdDayValues
from app.contexts.attendance.domain.state import HistoryDraft, IntervalRow
from app.contexts.attendance.domain.vacation import VacationStatus
from app.contexts.attendance.infrastructure.models import (
    AttendanceBreakModel,
    AttendanceDeliveryModel,
    AttendanceHistoryModel,
)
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
from tests.factories.vacation import create_vacation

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
    kind: BreakKind,
    start: datetime,
    minutes: int,
    *,
    decision: WarningDecision | None = None,
) -> IntervalRow:
    return IntervalRow(
        id=uuid.uuid4(),
        kind=kind,
        started_at=start,
        start=None,
        ended_at=start + timedelta(minutes=minutes),
        end_reason=BreakEndReason.RETURNED,
        minutes=minutes,
        over_limit_at=start + timedelta(minutes=20) if decision else None,
        warning_decision=decision,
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
            HistoryDraft(HistoryType.ZEP_ENTERED, kst(9, 50, wed)),
            HistoryDraft(HistoryType.READY, kst(9, 55, wed)),
        ],
    )
    camera = _interval(BreakKind.CAMERA_OFF, kst(14, 20), 28, decision=WarningDecision.WARNED)
    away = _interval(BreakKind.ZEP_EXIT, kst(15, 5), 37, decision=WarningDecision.PENDING)
    draft = HistoryDraft
    await zep.save_zep(
        cohort.id,
        kim.id,
        DAY,
        presence=None,
        breaks=[camera, away],
        histories=[
            draft(HistoryType.ZEP_ENTERED, kst(9, 52)),
            draft(HistoryType.READY, kst(9, 58)),
            draft(HistoryType.BREAK_START, kst(14, 20), camera.id),
            draft(HistoryType.BREAK_OVER_LIMIT, kst(14, 40), camera.id),
            draft(HistoryType.BREAK_END, kst(14, 48), camera.id),
            draft(HistoryType.BREAK_START, kst(15, 5), away.id),
            draft(HistoryType.BREAK_OVER_LIMIT, kst(15, 25), away.id),
            draft(HistoryType.BREAK_END, kst(15, 42), away.id),
        ],
    )
    # 지난달 경고 결정 대기도 날짜 무관 건수에 든다
    nov = date(2026, 11, 30)
    await zep.save_zep(
        cohort.id,
        kim.id,
        nov,
        presence=None,
        breaks=[
            _interval(BreakKind.CAMERA_OFF, kst(11, 0, nov), 25, decision=WarningDecision.PENDING)
        ],
        histories=[],
    )
    await _hrd(cohort, kim, date(2026, 12, 15), HrdDayValues(615, 1130, "02", "지각"))
    await _hrd(cohort, kim, wed, HrdDayValues(596, 1130, "01", "출석"))
    await _hrd(cohort, kim, DAY, HrdDayValues(596, None, "01", "출석"))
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
    assert days["2026-12-17"]["pending_warnings"] == 1
    assert days["2026-12-18"]["hrd"] is None
    assert body["summary"] == {
        "class_days": 22,
        "class_days_elapsed": 13,
        "hrd": [
            {"code": "01", "name": "출석", "count": 2},
            {"code": "02", "name": "지각", "count": 1},
        ],
        "pending_total": 2,
        "pending_today": 1,
        "break_warnings": 1,
        "break_average_minutes": 43,  # (20 + 65) / 2 반올림
        "break_max_minutes": 65,
        "break_limit_minutes": 80,
        "vacation_days": 0,
    }
    assert body["student"]["upcoming_vacation"] is None
    assert body["viewer"] == {"can_check": False}

    admin = await create_super_admin("boss@nextrunners.co.kr", settings=settings)
    admin_view = await client.get(url(cohort, kim.id), headers=bearer(settings, admin.user))
    assert admin_view.json()["viewer"] == {"can_check": True}

    november = await client.get(url(cohort, kim.id), headers=reader, params={"month": "2026-11"})
    nov = november.json()
    assert len(nov["days"]) == 30
    assert nov["student"]["month_break_warnings"] == 1  # 이번 달 기준
    assert nov["summary"]["break_warnings"] == 0
    assert nov["summary"]["pending_total"] == 2
    assert nov["days"][29]["pending_warnings"] == 1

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
        ("ZEP_ONLINE", "06:42", None),  # 나간 휴식이 끝난 때부터 (재입실 시각은 남기지 않음)
        ("CAMERA_ON", "00:58", "05:20"),
        ("CAMERA_ON", "05:48", "06:05"),
        ("CAMERA_ON", "06:42", None),
        ("CAMERA_OFF", "05:20", "05:48"),
        ("ZEP_EXIT", "06:05", "06:42"),
    ]
    first, second = body["breaks"]
    assert (first["id"], first["over_minutes"], first["warning_decision"]) == (
        str(camera.id),
        8,  # 1회 제한 20분
        "WARNED",
    )
    assert (first["end_reason"], first["overflow_minutes"]) == ("RETURNED", 0)
    assert [h["type"] for h in first["histories"]] == [
        "BREAK_START",
        "BREAK_OVER_LIMIT",
        "BREAK_END",
    ]
    assert (second["id"], second["over_minutes"], second["warning_decision"]) == (
        str(away.id),
        17,
        "PENDING",
    )
    assert second["kind"] == "ZEP_EXIT"

    holiday = (await client.get(url(cohort, kim.id, "/days/2026-12-25"), headers=reader)).json()
    assert (holiday["class_day"], holiday["holiday_name"]) == (False, "성탄절")
    assert (holiday["segments"], holiday["breaks"], holiday["hrd"]) == ([], [], None)


async def test_student_vacation_days(app: FastAPI, client: AsyncClient, settings: Settings) -> None:
    """승인된 휴가 날은 달력·요약·고른 날에 보이고 그날은 감시 제외다 (VA-3c-2, V18)."""
    app.state.clock = FixedClock(kst(9, 0, date(2026, 12, 21)))
    cohort = await create_cohort("SD", cohort_number=10)
    kim = make_student(cohort_id=cohort.id, name="김휴가")
    await TortoiseStudentRepository().add(kim)
    approver = await create_applicant(name="김매니저")
    early = await create_vacation(cohort.id, kim.id, [date(2026, 12, 3)])
    now_off = await create_vacation(
        cohort.id,
        kim.id,
        [date(2026, 12, 21), date(2026, 12, 22)],
        reason=None,
        decided_by=approver.id,
    )
    await create_vacation(cohort.id, kim.id, [date(2026, 12, 28)], status=VacationStatus.PENDING)
    reader = await _reader(settings, cohort)

    body = (await client.get(url(cohort, kim.id), headers=reader)).json()
    vacation = {d["date"] for d in body["days"] if d["vacation"]}
    assert vacation == {"2026-12-03", "2026-12-21", "2026-12-22"}  # 승인 대기는 없음
    assert body["summary"]["vacation_days"] == 3
    student = body["student"]
    assert (student["monitored"], student["excluded_reason"]) == (False, "vacation")
    assert student["upcoming_vacation"] == {
        "request_id": str(now_off.id),
        "start_date": "2026-12-21",
        "end_date": "2026-12-22",
        "days": 2,
    }

    day = (await client.get(url(cohort, kim.id, "/days/2026-12-22"), headers=reader)).json()
    assert day["vacation"] == {
        "request_id": str(now_off.id),
        "start_date": "2026-12-21",
        "end_date": "2026-12-22",
        "days": 2,
        "reason": None,
        "decided_at": "2026-12-01T05:00:00Z",
        "decided_by_name": approver.name,
    }
    first = (await client.get(url(cohort, kim.id, "/days/2026-12-03"), headers=reader)).json()
    assert first["vacation"]["request_id"] == str(early.id)
    assert first["vacation"]["reason"] == "병원 진료"
    plain = (await client.get(url(cohort, kim.id, "/days/2026-12-28"), headers=reader)).json()
    assert plain["vacation"] is None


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


async def test_student_day_break_details(
    app: FastAPI, client: AsyncClient, settings: Settings
) -> None:
    """불참 시작 시각·그달 경고 순번·1회 휴식 초과 DM 보낸 시각 (T93)."""
    app.state.clock = FixedClock(kst(20, 0))
    cohort = await create_cohort("SD", cohort_number=9)
    kim, camera, away = await _setup(cohort)
    reader = await _reader(settings, cohort)
    # 그달 첫 경고(12/16)가 먼저 결정됐고, 오늘 카메라 휴식이 두 번째 경고
    wed = date(2026, 12, 16)
    earlier = await AttendanceBreakModel.get(attend_date=wed, student_id=kim.id)
    await AttendanceBreakModel.filter(id=earlier.id).update(
        warning_decision=WarningDecision.WARNED,
        over_limit_at=kst(11, 20, wed),
        decided_at=kst(12, 0, wed),
    )
    await AttendanceBreakModel.filter(id=camera.id).update(decided_at=kst(15, 0))
    # ZEP 퇴장 휴식이 하루 제한을 넘어 15:30부터 불참
    await AttendanceBreakModel.filter(id=away.id).update(overflow_minutes=12)
    await AttendanceHistoryModel.create(
        id=uuid.uuid4(),
        cohort_id=cohort.id,
        student_id=kim.id,
        attend_date=DAY,
        type=HistoryType.DAILY_BREAK_OVER,
        occurred_at=kst(15, 30),
        attendance_break_id=away.id,
    )
    # 카메라 휴식의 1회 초과 DM은 보냈고, ZEP 퇴장 휴식의 DM은 실패
    for brk, status in ((camera, DeliveryStatus.SENT), (away, DeliveryStatus.FAILED)):
        history = await AttendanceHistoryModel.get(
            attendance_break_id=brk.id, type=HistoryType.BREAK_OVER_LIMIT
        )
        await AttendanceDeliveryModel.create(
            id=uuid.uuid4().hex,
            cohort_id=cohort.id,
            kind=DeliveryKind.STUDENT_DM,
            history_id=history.id,
            student_id=kim.id,
            channel=DeliveryChannel.DISCORD,
            delivery_revision=1,
            message={"notice": "BREAK_OVER_LIMIT"},
            status=status,
            due_at=kst(14, 40),
            transitions=[
                {"at": kst(14, 40).isoformat(), "status": "PENDING"},
                {"at": kst(14, 41).isoformat(), "status": status.value},
            ],
        )

    body = (await client.get(url(cohort, kim.id, "/days/2026-12-17"), headers=reader)).json()
    first, second = body["breaks"]
    assert first["monthly_warning_count"] == 2
    assert first["overflow_started_at"] is None
    assert datetime.fromisoformat(first["dm_sent_at"]) == kst(14, 41)
    assert second["monthly_warning_count"] is None
    assert datetime.fromisoformat(second["overflow_started_at"]) == kst(15, 30)
    assert second["dm_sent_at"] is None
