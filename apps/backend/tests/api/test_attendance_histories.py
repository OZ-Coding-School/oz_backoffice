"""출결 히스토리 조회·확인 API (AT-12a·AT-13c-1, decisions T53·T54 ④·T56·T61)."""

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from app.cli import create_super_admin
from app.contexts.academy.domain.entities import Cohort, Student
from app.contexts.academy.infrastructure.repositories import TortoiseStudentRepository
from app.contexts.attendance.domain.alerts import alert_delivery_id
from app.contexts.attendance.domain.enums import (
    BreakKind,
    CheckResult,
    DeliveryChannel,
    DeliveryKind,
    DeliveryStatus,
    HistoryType,
)
from app.contexts.attendance.domain.state import HistoryDraft, IntervalRow, Presence, SlackRef
from app.contexts.attendance.infrastructure.models import (
    AttendanceBreakModel,
    AttendanceDeliveryModel,
    AttendanceHistoryModel,
    AttendanceSettingsModel,
)
from app.contexts.attendance.infrastructure.repositories import TortoiseZepRecordStore
from app.contexts.audit.infrastructure.models import AuditLogModel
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


async def test_check_and_recheck_with_break_treatment(
    client: AsyncClient, settings: Settings
) -> None:
    cohort = await create_cohort("AH", cohort_number=7)
    kim = await _student(cohort)
    _, exit_ = await _day(kim)
    reentry = await _history(kim, HistoryType.EXIT_OVER_LIMIT)
    manager = await _staff(settings, {"attendance.monitor.manage"}, cohort)

    res = await client.post(
        url(cohort, reentry.id, "/check"),
        json={"memo": "화장실", "action": "BREAK"},
        headers=manager,
    )
    assert res.status_code == 200
    body = res.json()
    assert (body["check_status"], body["check_result"], body["memo"]) == (
        "DONE",
        "BREAK_TREATED",
        "화장실",
    )
    assert body["checked_by_name"]
    assert body["interval"]["counted_as_break"] is True
    assert (await AttendanceBreakModel.get(id=exit_.id)).counted_as_break
    # 60분 + 30분 > 80분: 하루 휴식 초과를 새로 만든다 (확인 필요)
    exceeded = await _history(kim, HistoryType.DAILY_BREAK_EXCEEDED)
    assert (exceeded.occurred_at, exceeded.needs_check) == (kst(14, 20), True)
    assert exceeded.attendance_break_id == exit_.id  # type: ignore[attr-defined]  # FK의 _id 칸

    again = await client.post(
        url(cohort, reentry.id, "/check"),
        json={"memo": "다시 확인", "action": "NO_ACTION"},
        headers=manager,
    )
    assert again.status_code == 200
    assert again.json()["memo"] == "다시 확인"
    assert again.json()["interval"]["counted_as_break"] is False
    assert again.json()["interval"]["over_limit_seq"] is None
    # 끈다고 하루 휴식 초과를 지우지 않는다
    assert await AttendanceHistoryModel.filter(type=HistoryType.DAILY_BREAK_EXCEEDED).count() == 1

    warned = await client.post(
        url(cohort, reentry.id, "/check"),
        json={"memo": "단순 휴식", "action": "BREAK", "warning": True},
        headers=manager,
    )
    assert warned.status_code == 200
    interval = warned.json()["interval"]
    assert (interval["counted_as_break"], interval["over_limit_seq"]) == (True, 1)
    # 이번 달 첫 경고: 1회 휴식 초과를 같은 처리자·사유로 확인 완료로 만든다 (T61 ④)
    over = await AttendanceHistoryModel.get(
        type=HistoryType.BREAK_OVER_LIMIT, attendance_break_id=exit_.id
    )
    assert (over.check_status, over.memo, over.occurred_at) == ("DONE", "단순 휴식", kst(14, 20))

    logs = await AuditLogModel.filter(action="attendance.history.check").order_by("created_at")
    assert len(logs) == 3
    first, second = logs[0].after or {}, logs[1].before or {}
    assert first["daily_break_exceeded_added"] is True
    assert second["counted_as_break"] is True

    # 처리 이력: 감사 로그 최신순 (T70 ⑥)
    reader = await _staff(settings, {"attendance.monitor.read"}, cohort)
    detail = await client.get(url(cohort, reentry.id), headers=reader)
    process = detail.json()["process"]
    assert [(p["kind"], p["result"], p["warning"], p["memo"]) for p in process] == [
        ("CHECK", "BREAK_TREATED", True, "단순 휴식"),
        ("CHECK", "NO_CORRECTION", False, "다시 확인"),
        ("CHECK", "BREAK_TREATED", False, "화장실"),
    ]
    assert all(p["actor_name"] for p in process)


async def test_warning_renumber_and_exit_unwarn(client: AsyncClient, admin: dict[str, str]) -> None:
    cohort = await create_cohort("AH", cohort_number=7)
    kim = await _student(cohort)
    camera, exit_ = await _day(kim)
    await AttendanceBreakModel.filter(id=camera.id).update(over_limit_seq=1)
    camera_over = await _history(kim, HistoryType.BREAK_OVER_LIMIT)
    await AttendanceHistoryModel.filter(id=camera_over.id).update(
        needs_check=True, check_status="PENDING"
    )
    away = await _history(kim, HistoryType.EXIT_OVER_LIMIT)

    async def post(history_id: uuid.UUID, **body: Any) -> dict[str, Any]:
        res = await client.post(
            url(cohort, history_id, "/check"), json={"memo": "확인", **body}, headers=admin
        )
        assert res.status_code == 200, res.json()
        return dict(res.json())

    async def seq(break_id: uuid.UUID) -> int | None:
        value: int | None = (await AttendanceBreakModel.get(id=break_id)).over_limit_seq
        return value

    await post(away.id, action="BREAK", warning=True)
    assert await seq(exit_.id) == 2
    exit_over = await AttendanceHistoryModel.get(
        type=HistoryType.BREAK_OVER_LIMIT, attendance_break_id=exit_.id
    )
    assert exit_over.check_status == "PENDING"  # 그달 두 번째: 외출 정정 판단 (T61 ④)

    canceled = await post(camera_over.id, action="CANCEL_WARNING")
    assert canceled["interval"]["warning_canceled"] is True
    assert (await seq(camera.id), await seq(exit_.id)) == (None, 1)  # 순번 다시 매김 (T61 ⑤)

    await post(away.id, action="NO_ACTION")
    row = await AttendanceBreakModel.get(id=exit_.id)
    assert (row.counted_as_break, row.over_limit_seq, row.warning_canceled) == (False, None, True)
    await exit_over.refresh_from_db()
    assert (exit_over.check_status, exit_over.memo) == ("DONE", "확인")  # 경고를 빼면 함께 끝냄
    keep = await client.post(
        url(cohort, exit_over.id, "/check"),
        json={"memo": "유지", "action": "NO_ACTION"},
        headers=admin,
    )
    assert keep.status_code == 200  # 휴식에 넣지 않은 구간은 경고 없는 채로 둔다
    assert (await AttendanceBreakModel.get(id=exit_.id)).over_limit_seq is None


async def test_check_errors(client: AsyncClient, admin: dict[str, str]) -> None:
    cohort = await create_cohort("AH", cohort_number=7)
    kim = await _student(cohort)
    await _day(kim)
    ready = await _history(kim, HistoryType.READY)
    res = await client.post(url(cohort, ready.id, "/check"), json=NO_ACTION, headers=admin)
    assert (res.status_code, res.json()["error"]["code"]) == (
        422,
        "attendance_history_not_checkable",
    )
    reentry = await _history(kim, HistoryType.EXIT_OVER_LIMIT)
    too_long = await client.post(
        url(cohort, reentry.id, "/check"),
        json={"memo": "가" * 1001, "action": "NO_ACTION"},
        headers=admin,
    )
    assert too_long.status_code == 422
    for body in ({}, {"memo": ""}, {"memo": "확인"}):
        no_memo = await client.post(url(cohort, reentry.id, "/check"), json=body, headers=admin)
        assert no_memo.status_code == 422  # 사유 필수 (T58 ⑤)
    blank = await client.post(
        url(cohort, reentry.id, "/check"), json={"memo": "  ", "action": "NO_ACTION"}, headers=admin
    )
    assert blank.json()["error"]["code"] == "attendance_memo_required"
    bad = await client.post(
        url(cohort, reentry.id, "/check"),
        json={"memo": "확인", "action": "NO_ACTION", "warning": True},
        headers=admin,
    )
    assert bad.json()["error"]["code"] == "attendance_warning_not_allowed"
    cancel = await client.post(
        url(cohort, reentry.id, "/check"),
        json={"memo": "확인", "action": "CANCEL_WARNING"},
        headers=admin,
    )
    assert cancel.json()["error"]["code"] == "attendance_check_action_not_allowed"
    reentry.check_status = "DONE"  # type: ignore[assignment]  # 정정 기록(AT-12b)에 묶였다고 본다
    reentry.check_result = CheckResult.CORRECTION_REQUESTED
    reentry.checked_at = datetime.now(UTC)
    await reentry.save()
    locked = await client.post(
        url(cohort, reentry.id, "/check"),
        json={"memo": "확인", "action": "BREAK"},
        headers=admin,
    )
    assert (locked.status_code, locked.json()["error"]["code"]) == (
        409,
        "attendance_history_in_correction",
    )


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
    check = await client.post(url(cohort, reentry.id, "/check"), json=NO_ACTION, headers=reader)
    assert check.status_code == 403
    elsewhere = await _staff(settings, {"attendance.monitor.manage"}, other)
    assert (await client.get(url(cohort), headers=elsewhere)).status_code == 403


async def test_check_requests_slack_alert_update(
    app: FastAPI, client: AsyncClient, admin: dict[str, str]
) -> None:
    cohort = await create_cohort("AH", cohort_number=7)
    kim = await _student(cohort)
    await _day(kim)
    reentry = await _history(kim, HistoryType.EXIT_OVER_LIMIT)
    sent = await AttendanceDeliveryModel.create(
        id=alert_delivery_id(reentry.id),
        cohort_id=cohort.id,
        kind=DeliveryKind.HISTORY_ALERT,
        channel=DeliveryChannel.SLACK,
        history=reentry,
        delivery_revision=0,
        message={},
        status=DeliveryStatus.SENT,
        due_at=datetime.now(UTC),
        provider_channel_id="C1",
        provider_message_id="1765.1",
    )
    res = await client.post(
        url(cohort, reentry.id, "/check"),
        json=NO_ACTION,
        headers=admin,
    )
    assert res.status_code == 200
    await sent.refresh_from_db()
    assert sent.update_due_at is not None
    assert app.state.attendance_alerts.kicks == 1


# ---------------------------------------------------------------- 처리 결과 수강생 DM (T63)
async def _dms(student: Student) -> list[tuple[str, uuid.UUID, dict[str, Any]]]:
    rows = await AttendanceDeliveryModel.filter(
        kind=DeliveryKind.STUDENT_DM, student_id=student.id
    ).order_by("created_at", "id")
    return [
        (r.message["kind"], r.history_id, r.message.get("values", {}))  # type: ignore[attr-defined]
        for r in rows
    ]


async def test_check_enqueues_result_dms(client: AsyncClient, admin: dict[str, str]) -> None:
    cohort = await create_cohort("AH", cohort_number=7)
    await AttendanceSettingsModel.create(cohort_id=cohort.id, student_dm_enabled=True)
    kim = await _student(cohort)
    _, exit_ = await _day(kim)
    away = await _history(kim, HistoryType.EXIT_OVER_LIMIT)

    async def post(history_id: uuid.UUID, **body: Any) -> None:
        res = await client.post(
            url(cohort, history_id, "/check"), json={"memo": "확인", **body}, headers=admin
        )
        assert res.status_code == 200, res.json()

    await post(away.id, action="BREAK")
    await post(away.id, action="BREAK")  # 같은 것을 다시 고르면 바뀐 게 없어 DM 없음
    await post(away.id, action="NO_ACTION")  # 휴식 아님은 DM 없음
    await post(away.id, action="BREAK", warning=True)
    await post(away.id, action="BREAK")  # 경고가 빠짐 → 경고 취소 한 통
    assert [(kind, history) for kind, history, _ in await _dms(kim)] == [
        ("BREAK_TREATED", away.id),
        ("BREAK_WARNED", away.id),
        ("WARNING_CANCELED", away.id),
    ]
    assert (await AttendanceBreakModel.get(id=exit_.id)).counted_as_break


async def test_warning_cancel_lists_released_outing_and_no_correction(
    client: AsyncClient, admin: dict[str, str]
) -> None:
    cohort = await create_cohort("AH", cohort_number=7)
    await AttendanceSettingsModel.create(cohort_id=cohort.id, student_dm_enabled=True)
    kim = await _student(cohort)
    camera, exit_ = await _day(kim)
    await AttendanceBreakModel.filter(id=camera.id).update(over_limit_seq=1)
    camera_over = await _history(kim, HistoryType.BREAK_OVER_LIMIT)
    await AttendanceHistoryModel.filter(id=camera_over.id).update(
        needs_check=True, check_status="PENDING"
    )
    away = await _history(kim, HistoryType.EXIT_OVER_LIMIT)

    async def post(history_id: uuid.UUID, **body: Any) -> None:
        res = await client.post(
            url(cohort, history_id, "/check"), json={"memo": "장애", **body}, headers=admin
        )
        assert res.status_code == 200, res.json()

    await post(away.id, action="BREAK", warning=True)  # 그달 두 번째 → 외출 예정
    (warned,) = await AttendanceDeliveryModel.filter(kind=DeliveryKind.STUDENT_DM)
    await AttendanceDeliveryModel.filter(id=warned.id).update(
        status=DeliveryStatus.SENT, message={**warned.message, "predicted": "외출"}
    )
    exit_over = await AttendanceHistoryModel.get(
        type=HistoryType.BREAK_OVER_LIMIT, attendance_break_id=exit_.id
    )

    await post(camera_over.id, action="CANCEL_WARNING")  # 앞 경고 취소 → 퇴실 구간이 첫 번째로
    kind, history, values = (await _dms(kim))[-1]
    assert (kind, history) == ("WARNING_CANCELED", camera_over.id)
    assert values["외출 예정 취소 안내"] == (
        "이번 경고 취소로 앞서 외출 처리 예정으로 안내드린 아래 휴식 초과 건은 외출 처리 예정이 "
        "취소됩니다.\n- 12.10 (목) 14:00 ~ 14:30 (30분)\n\n"
    )

    await post(exit_over.id, action="NO_ACTION")  # 외출 예정을 받은 건을 처음 확인 → 정정 불필요 DM
    kind, history, values = (await _dms(kim))[-1]
    assert (kind, history, values) == ("NO_CORRECTION", exit_over.id, {"예정 출결": "외출"})
    await post(exit_over.id, action="NO_ACTION")  # 두 번째 확인은 다시 보내지 않음
    assert len(await _dms(kim)) == 3


async def test_no_result_dm_when_dm_off(client: AsyncClient, admin: dict[str, str]) -> None:
    cohort = await create_cohort("AH", cohort_number=7)
    kim = await _student(cohort)
    await _day(kim)
    away = await _history(kim, HistoryType.EXIT_OVER_LIMIT)
    res = await client.post(
        url(cohort, away.id, "/check"),
        json={"memo": "확인", "action": "BREAK"},
        headers=admin,
    )
    assert res.status_code == 200
    assert await _dms(kim) == []
