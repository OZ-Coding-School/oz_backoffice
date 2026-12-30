"""수강생 내 출결현황 API (FV-1b, decisions V23)."""

import uuid
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from app.contexts.academy.domain.entities import Cohort, Student
from app.contexts.academy.infrastructure.repositories import TortoiseStudentRepository
from app.contexts.attendance.domain.enums import (
    BreakEndReason,
    BreakKind,
    HistoryType,
    WarningDecision,
)
from app.contexts.attendance.domain.hrd_sync import HrdDayValues
from app.contexts.attendance.domain.state import HistoryDraft, IntervalRow
from app.contexts.attendance.domain.vacation import VacationStatus
from app.contexts.attendance.infrastructure.models import AttendanceBreakModel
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
from tests.factories.educator import create_user
from tests.factories.vacation import create_vacation

pytestmark = pytest.mark.api

BASE = "/api/v1/me/attendance"
TODAY = date(2026, 12, 17)  # 목요일. 기수 2026-11-01 ~ 2027-04-30 → 12월은 2단위기간
WED = date(2026, 12, 16)


def kst(hour: int, minute: int = 0, day: date = TODAY) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=KST)


def bearer(settings: Settings, user: User) -> dict[str, str]:
    token, _ = JWTService(settings).encode(str(user.id), "access", now=datetime.now(UTC))
    return {"Authorization": f"Bearer {token}"}


async def _student(cohort: Cohort) -> tuple[User, Student]:
    user = await create_user()
    user.approve(now=datetime.now(UTC))
    await TortoiseUserRepository().save(user)
    student = make_student(cohort_id=cohort.id, user_id=user.id, name="김오즈")
    await TortoiseStudentRepository().add(student)
    return user, student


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


def _interval(
    kind: BreakKind, start: datetime, minutes: int, decision: WarningDecision | None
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


@pytest.fixture
def clock(app: FastAPI) -> None:
    app.state.clock = FixedClock(kst(18, 0))


@pytest.mark.usefixtures("clock")
async def test_period_calendar_and_stats(client: AsyncClient, settings: Settings) -> None:
    cohort = await create_cohort("MA")
    user, kim = await _student(cohort)
    headers = bearer(settings, user)
    await PublicHolidayModel.create(holiday_date=date(2026, 12, 25), name="성탄절")
    for day, values in {
        date(2026, 11, 30): HrdDayValues(598, 1130, "01", "출석"),
        date(2026, 12, 1): HrdDayValues(615, 1130, "03", "지각"),
        date(2026, 12, 2): HrdDayValues(612, 1130, "03", "지각"),
        date(2026, 12, 3): HrdDayValues(598, 1000, "05", "조퇴"),
        date(2026, 12, 4): HrdDayValues(598, 1130, "01", "출석"),
        date(2026, 12, 7): HrdDayValues(None, None, "02", "결석"),
        date(2026, 12, 8): HrdDayValues(None, None, None, "휴가"),
        TODAY: HrdDayValues(598, None, "02", "결석"),  # 퇴실 전이라 세지 않는다
    }.items():
        await _hrd(cohort, kim, day, values)
    await create_vacation(cohort.id, kim.id, [date(2026, 12, 21)])
    await create_vacation(cohort.id, kim.id, [date(2026, 12, 22)], status=VacationStatus.PENDING)
    await create_vacation(cohort.id, kim.id, [date(2026, 12, 23)], status=VacationStatus.REJECTED)

    res = await client.get(f"{BASE}?cohort_id={cohort.id}", headers=headers)
    assert res.status_code == 200, res.text
    body = res.json()
    assert (body["today"], body["period"]) == (
        "2026-12-17",
        {"number": 2, "start": "2026-12-01", "end": "2026-12-31"},
    )
    assert len(body["periods"]) == 6
    days = {d["date"]: d for d in body["days"]}
    assert (min(days), max(days), len(days)) == ("2026-12-01", "2026-12-31", 31)
    assert (days["2026-12-25"]["no_class_reason"], days["2026-12-25"]["holiday_name"]) == (
        "public_holiday",
        "성탄절",
    )
    assert days["2026-12-01"]["hrd"] == {
        "status_code": "03",
        "status_name": "지각",
        "entry_time": "10:15",
        "exit_time": "18:50",
    }
    assert days["2026-12-18"]["hrd"] is None
    assert [days[f"2026-12-2{n}"]["vacation"] for n in (1, 2, 3)] == [True, True, False]
    assert [days[f"2026-12-2{n}"]["has_request"] for n in (1, 2, 3, 4)] == [
        True,
        True,
        True,
        False,
    ]
    # 12월 평일 23일 − 성탄절 = 22일. 인정 5일(지각 2·조퇴 1·출석 1·휴가 1), 누적 결석 1
    assert body["period_stats"] == {
        "training_days": 22,
        "attended_days": 5,
        "late": 2,
        "early_leave": 1,
        "outing": 0,
        "absent": 2,
        "accumulated_absent": 1,
        "attendance_rate_permille": 181,
    }
    total = body["total_stats"]
    assert (total["attended_days"], total["late"], total["absent"]) == (6, 2, 2)
    assert total["attendance_rate_permille"] == 5 * 1000 // total["training_days"]
    vacation = body["vacation"]
    assert (vacation["pending_count"], vacation["period_used_count"]) == (1, 1)
    assert vacation["next_earn_date"] == "2027-01-01"

    first = (await client.get(f"{BASE}?cohort_id={cohort.id}&period=1", headers=headers)).json()
    assert first["period"]["number"] == 1
    assert first["period_stats"]["attended_days"] == 1
    missing = await client.get(f"{BASE}?cohort_id={cohort.id}&period=9", headers=headers)
    assert (missing.status_code, missing.json()["error"]["code"]) == (
        404,
        "unit_period_not_found",
    )


@pytest.mark.usefixtures("clock")
async def test_day_histories_and_requests(client: AsyncClient, settings: Settings) -> None:
    cohort = await create_cohort("MB")
    user, kim = await _student(cohort)
    headers = bearer(settings, user)
    await _hrd(cohort, kim, WED, HrdDayValues(596, 1131, "01", "출석"))
    warned = _interval(BreakKind.CAMERA_OFF, kst(11, 0, WED), 28, WarningDecision.WARNED)
    plain = _interval(BreakKind.ZEP_EXIT, kst(14, 0, WED), 25, WarningDecision.NO_SANCTION)
    pending = _interval(BreakKind.CAMERA_OFF, kst(16, 0, WED), 22, WarningDecision.PENDING)
    draft = HistoryDraft
    await TortoiseZepRecordStore().save_zep(
        cohort.id,
        kim.id,
        WED,
        presence=None,
        breaks=[warned, plain, pending],
        histories=[
            draft(HistoryType.ZEP_ENTERED, kst(9, 50, WED)),
            draft(HistoryType.BREAK_START, kst(11, 0, WED), warned.id),
            draft(HistoryType.BREAK_OVER_LIMIT, kst(11, 20, WED), warned.id),
            draft(HistoryType.BREAK_END, kst(11, 28, WED), warned.id),
            draft(HistoryType.BREAK_START, kst(14, 0, WED), plain.id),
            draft(HistoryType.BREAK_OVER_LIMIT, kst(14, 20, WED), plain.id),
            draft(HistoryType.BREAK_END, kst(14, 25, WED), plain.id),
            draft(HistoryType.BREAK_START, kst(16, 0, WED), pending.id),
            draft(HistoryType.BREAK_OVER_LIMIT, kst(16, 20, WED), pending.id),
            draft(HistoryType.BREAK_END, kst(16, 22, WED), pending.id),
        ],
    )
    for row in (warned, plain):
        await AttendanceBreakModel.filter(id=row.id).update(decided_at=kst(17, 0, WED))
    await create_vacation(cohort.id, kim.id, [WED], status=VacationStatus.REJECTED)

    res = await client.get(f"{BASE}/days/2026-12-16?cohort_id={cohort.id}", headers=headers)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["hrd"]["entry_time"] == "09:56"
    assert (body["no_class_reason"], body["approved_vacation"]) == (None, False)
    assert body["break_minutes"] == 28 + 25 + 22
    histories = body["histories"]
    types = [h["type"] for h in histories]
    # 경고 처리된 1회 초과만 보이고 제재 없음·결정 대기는 숨긴다
    assert types.count("BREAK_OVER_LIMIT") == 1
    over = next(h for h in histories if h["type"] == "BREAK_OVER_LIMIT")
    assert (over["break_kind"], over["break_minutes"], over["monthly_warning_count"]) == (
        "CAMERA_OFF",
        28,
        1,
    )
    end = next(h for h in histories if h["type"] == "BREAK_END" and h["break_kind"] == "ZEP_EXIT")
    assert end["break_minutes"] == 25
    # HRD 입실·퇴실 2 + ZEP 입실 1 + 경고 휴식 3 + 제재 없음·결정 대기 휴식 각 2
    assert len(histories) == 2 + 1 + 3 + 2 + 2
    assert {"HRD_ENTERED", "HRD_EXITED"} <= set(types)
    assert [r["status"] for r in body["vacation_requests"]] == ["REJECTED"]

    empty = await client.get(f"{BASE}/days/2026-12-19?cohort_id={cohort.id}", headers=headers)
    assert empty.json()["no_class_reason"] == "not_class_day"
    assert (empty.json()["histories"], empty.json()["vacation_requests"]) == ([], [])


@pytest.mark.usefixtures("clock")
async def test_only_enrolled_student(client: AsyncClient, settings: Settings) -> None:
    cohort = await create_cohort("MC")
    other = await create_cohort("MD")
    user, _ = await _student(cohort)
    headers = bearer(settings, user)
    denied = await client.get(f"{BASE}?cohort_id={other.id}", headers=headers)
    assert (denied.status_code, denied.json()["error"]["code"]) == (
        403,
        "attendance_not_enrolled",
    )
    day = await client.get(f"{BASE}/days/2026-12-16?cohort_id={other.id}", headers=headers)
    assert day.status_code == 403
    missing = await client.get(f"{BASE}?cohort_id={uuid.uuid4()}", headers=headers)
    assert (missing.status_code, missing.json()["error"]["code"]) == (404, "cohort_not_found")
    assert (await client.get(f"{BASE}?cohort_id={cohort.id}")).status_code == 401
