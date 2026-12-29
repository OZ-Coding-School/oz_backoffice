"""출결 실시간 현황 API (AT-14c, decisions T69·F170)."""

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import cast

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from app.contexts.academy.domain.entities import Cohort, Student
from app.contexts.academy.domain.enums import EnrollmentStatus
from app.contexts.academy.infrastructure.models import StudentModel
from app.contexts.academy.infrastructure.repositories import TortoiseStudentRepository
from app.contexts.attendance.domain.enums import (
    BreakEndReason,
    BreakKind,
    HistoryType,
    WarningDecision,
)
from app.contexts.attendance.domain.hrd_sync import HrdDayValues
from app.contexts.attendance.domain.state import HistoryDraft, IntervalRow, Presence
from app.contexts.attendance.domain.vacation import VacationStatus
from app.contexts.attendance.infrastructure.models import (
    AttendanceBreakModel,
    AttendanceSettingsModel,
)
from app.contexts.attendance.infrastructure.repositories import (
    TortoiseAttendanceRecordStore,
    TortoiseZepRecordStore,
)
from app.contexts.identity.domain.entities import User
from app.contexts.identity.infrastructure.repositories import TortoiseUserRepository
from app.core.clock import FixedClock
from app.core.config import Settings
from app.core.security import JWTService
from app.shared.time import KST
from tests.factories.academy import create_cohort, make_student
from tests.factories.access import give_permissions
from tests.factories.staff_review import create_applicant
from tests.factories.vacation import create_vacation

pytestmark = pytest.mark.api

DAY = date(2026, 12, 14)  # 월요일


def kst(hour: int, minute: int = 0, day: date = DAY) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=KST)


def bearer(settings: Settings, user: User) -> dict[str, str]:
    token, _ = JWTService(settings).encode(str(user.id), "access", now=datetime.now(UTC))
    return {"Authorization": f"Bearer {token}"}


def url(cohort: Cohort) -> str:
    return f"/api/v1/admin/cohorts/{cohort.id}/attendance/live"


async def _reader(settings: Settings, cohort: Cohort) -> dict[str, str]:
    user = await create_applicant()
    user.approve(now=datetime.now(UTC))
    await TortoiseUserRepository().save(user)
    await give_permissions(user.id, {"attendance.monitor.read"}, cohort_ids=(cohort.id,))
    return bearer(settings, user)


async def _student(cohort: Cohort, name: str, **link: object) -> Student:
    student = make_student(cohort_id=cohort.id, name=name)
    if link.pop("completed", False):
        student.status = EnrollmentStatus.COMPLETED
    student.hrd_trainee_id = cast("str | None", link.pop("hrd_trainee_id", None))
    await TortoiseStudentRepository().add(student)
    if link:
        await StudentModel.filter(id=student.id).update(**link)
    return student


def _camera_off(start: datetime, minutes: int, *, open_: bool = False) -> IntervalRow:
    over = minutes > 20
    return IntervalRow(
        id=uuid.uuid4(),
        kind=BreakKind.CAMERA_OFF,
        started_at=start,
        start=None,
        ended_at=None if open_ else start + timedelta(minutes=minutes),
        end_reason=None if open_ else BreakEndReason.RETURNED,
        minutes=minutes,
        over_limit_at=start + timedelta(minutes=20) if over else None,
        warning_decision=WarningDecision.PENDING if over else None,
    )


async def test_live_status(app: FastAPI, client: AsyncClient, settings: Settings) -> None:
    app.state.clock = FixedClock(kst(14, 32))
    cohort = await create_cohort("LV", cohort_number=3)
    await AttendanceSettingsModel.create(
        cohort_id=cohort.id, zep_log_channel_id="C1", student_dm_enabled=True
    )
    kim = await _student(
        cohort,
        "김수강",
        zep_nickname="LV_03_김수강",
        zep_nickname_source="MANUAL",
        hrd_trainee_id="T1",
    )
    lee = await _student(cohort, "이결석")
    await _student(
        cohort,
        "박제외",
        attendance_paused_from=DAY - timedelta(days=1),
        attendance_pause_reason="병가",
    )
    await _student(cohort, "최수료", completed=True)

    zep = TortoiseZepRecordStore()
    await zep.save_zep(
        cohort.id,
        kim.id,
        DAY,
        presence=Presence(
            online=True,
            online_at=kst(9, 50),
            camera_on=False,
            camera_at=kst(14, 20),
            ready_at=kst(9, 52),
            last_event_at=kst(14, 20),
            away_since=kst(14, 20),
            away_kind=BreakKind.CAMERA_OFF,
        ),
        breaks=[_camera_off(kst(10, 30), 25), _camera_off(kst(14, 20), 11, open_=True)],
        histories=[
            HistoryDraft(HistoryType.ZEP_ENTERED, kst(9, 50)),
            HistoryDraft(HistoryType.READY, kst(9, 52)),
        ],
    )
    # 외출 처리 대상 (T94): 그달 두 번째 경고가 오늘 휴식
    for start in (kst(10, 30, date(2026, 12, 1)), kst(11, 0)):
        await AttendanceBreakModel.create(
            cohort_id=cohort.id,
            student_id=kim.id,
            attend_date=start.date(),
            kind=BreakKind.CAMERA_OFF,
            started_at=start,
            ended_at=start + timedelta(minutes=22),
            end_reason=BreakEndReason.RETURNED,
            minutes=22,
            over_limit_at=start + timedelta(minutes=20),
            warning_decision=WarningDecision.WARNED,
            decided_at=start + timedelta(minutes=30),
        )
    # 확인 필요 (T90 ⑧): 직전 감시일(금요일) 미퇴실, 오늘 결석 처리 대상(김수강은 외출 처리 대상).
    # 그 전 감시일(목요일)의 미퇴실은 세지 않는다
    friday, thursday = date(2026, 12, 11), date(2026, 12, 10)
    for day, kind in ((friday, HistoryType.NO_CHECKOUT), (thursday, HistoryType.NO_CHECKOUT)):
        await zep.save_zep(
            cohort.id,
            lee.id,
            day,
            presence=None,
            breaks=[],
            histories=[HistoryDraft(kind, kst(0, 5, day + timedelta(days=1)))],
        )
    await zep.save_zep(
        cohort.id,
        lee.id,
        DAY,
        presence=None,
        breaks=[],
        histories=[HistoryDraft(HistoryType.ABSENCE_TARGET, kst(14, 0))],
    )
    await TortoiseAttendanceRecordStore().save_hrd(
        cohort.id,
        DAY,
        created={kim.id: HrdDayValues(592, None, "01", "출석")},
        changed={},
        seen=[kim.id],
        now=kst(14, 30),
        recheck=False,
    )

    res = await client.get(url(cohort), headers=await _reader(settings, cohort))
    assert res.status_code == 200
    body = res.json()
    today = body["today"]
    assert (today["date"], today["monitoring_day"], today["phase"]) == (
        "2026-12-14",
        True,
        "CLASS",
    )
    assert today["schedule"] == {
        "start": "10:00",
        "entry_deadline": "10:10",
        "qr_check": "10:05",
        "zep_check": "10:11",
        "late_entry_from": "10:11",
        "lunch_start": "11:50",
        "lunch_end": "12:50",
        "end": "18:50",
        "normal_checkout_from": "18:40",
        "end_summary": "18:51",
    }
    assert today["previous_class_day"] == "2026-12-11"
    assert today["hrd_fetched_at"] is not None
    assert today["last_zep_event_at"] is not None
    # Discord 서버가 없는데 수강생 DM을 켬
    assert [w["code"] for w in body["warnings"]] == ["discord_guild_missing"]
    assert body["summary"] == {
        "total": 3,
        "monitored": 2,
        "ready": 1,
        "on_break_camera": 1,
        "on_break_zep": 0,
        "absent": 1,
        "hrd_entered": 1,
        "hrd_exited": 0,
        "pending_today": 1,
        "pending_past": 0,
        "outing_target": 1,
        "absence_target": 1,
        "no_checkout": 1,
        "needs_check": 2,
    }
    students = {s["name"]: s for s in body["students"]}
    assert list(students) == ["김수강", "박제외", "이결석"]
    k = students["김수강"]
    assert (k["hrd_status"], k["zep_status"], k["zep_online"], k["camera_on"]) == (
        "ENTERED",
        "ON_BREAK",
        True,
        False,
    )
    assert k["zep_status_since"] is not None
    assert (k["hrd_entry_time"], k["hrd_exit_time"]) == ("09:52", None)
    assert k["break_minutes"] == 25 + 22 + 12  # 끝난 25·22분 + 14:20부터 지금까지 12분
    assert k["break_since"] is not None
    assert k["break_limit_minutes"] == 80
    assert (k["non_participation_minutes"], k["needs_check"]) == (0, True)
    assert k["notes"] == {
        "month_break_warnings": 2,
        "pending_checks": 1,  # 경고 결정 대기
        "outing_target": True,
        "absence_target": False,
        "no_checkout": False,
        "nickname_missing": False,
        "duplicate_name": False,
        "discord_missing": True,
        "hrd_unlinked": False,
    }
    lee_row = students["이결석"]
    # HRD 미연결이라 HRD 상태는 모름, ZEP에 들어온 적이 없음
    assert (lee_row["hrd_status"], lee_row["zep_status"], lee_row["needs_check"]) == (
        "UNKNOWN",
        "NOT_ENTERED",
        True,
    )
    assert (lee_row["notes"]["absence_target"], lee_row["notes"]["no_checkout"]) == (True, True)
    assert students["이결석"]["zep_online"] is None
    p = students["박제외"]
    assert (p["hrd_status"], p["zep_status"], p["pause_reason"]) == ("PAUSED", "PAUSED", "병가")


async def test_live_vacation_is_paused(
    app: FastAPI, client: AsyncClient, settings: Settings
) -> None:
    """승인된 휴가 날은 감시 제외로 보이고 휴가 표시가 붙는다 (VA-3c-2, V18)."""
    app.state.clock = FixedClock(kst(14, 32))
    cohort = await create_cohort("LV", cohort_number=3)
    off = await _student(cohort, "한휴가")
    pending = await _student(cohort, "오대기")
    await _student(
        cohort,
        "박제외",
        attendance_paused_from=DAY - timedelta(days=1),
        attendance_pause_reason="병가",
    )
    await create_vacation(cohort.id, off.id, [DAY])
    await create_vacation(cohort.id, pending.id, [DAY], status=VacationStatus.PENDING)

    body = (await client.get(url(cohort), headers=await _reader(settings, cohort))).json()
    students = {s["name"]: s for s in body["students"]}
    h = students["한휴가"]
    assert (h["hrd_status"], h["zep_status"], h["vacation"]) == ("PAUSED", "PAUSED", True)
    assert (h["paused_from"], h["paused_until"], h["pause_reason"]) == (None, None, None)
    assert students["오대기"]["vacation"] is False  # 승인 대기는 감시한다
    assert students["오대기"]["zep_status"] != "PAUSED"
    p = students["박제외"]
    assert (p["vacation"], p["pause_reason"]) == (False, "병가")


async def test_live_requires_permission(client: AsyncClient, settings: Settings) -> None:
    cohort = await create_cohort("LV", cohort_number=4)
    other = await create_cohort("LW", cohort_number=1)
    assert (await client.get(url(cohort))).status_code == 401
    elsewhere = await _reader(settings, other)
    assert (await client.get(url(cohort), headers=elsewhere)).status_code == 403
    assert (await client.get(url(other), headers=elsewhere)).status_code == 200
