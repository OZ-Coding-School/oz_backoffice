"""출결 정정 기록 API (AT-12b, decisions T56·T57)."""

import uuid
from datetime import UTC, date, datetime
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from app.cli import create_super_admin
from app.contexts.academy.domain.entities import Cohort, Student
from app.contexts.academy.infrastructure.repositories import TortoiseStudentRepository
from app.contexts.attendance.domain.alerts import alert_delivery_id
from app.contexts.attendance.domain.enums import (
    DeliveryChannel,
    DeliveryKind,
    DeliveryStatus,
    HistoryType,
)
from app.contexts.attendance.domain.hrd_sync import HrdDayValues
from app.contexts.attendance.domain.state import HistoryDraft
from app.contexts.attendance.infrastructure.models import (
    AttendanceDeliveryModel,
    AttendanceHistoryModel,
    AttendanceSettingsModel,
)
from app.contexts.attendance.infrastructure.repositories import (
    TortoiseAttendanceRecordStore,
    TortoiseDayHistoryStore,
)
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

DAY = date(2026, 12, 10)


def kst(hour: int, minute: int = 0, day: date = DAY) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=KST)


def bearer(settings: Settings, user: User) -> dict[str, str]:
    token, _ = JWTService(settings).encode(str(user.id), "access", now=datetime.now(UTC))
    return {"Authorization": f"Bearer {token}"}


def url(cohort: Cohort, correction_id: object | None = None, suffix: str = "") -> str:
    base = f"/api/v1/admin/cohorts/{cohort.id}/attendance/corrections"
    return f"{base}/{correction_id}{suffix}" if correction_id else base


def history_url(cohort: Cohort, history_id: object) -> str:
    return f"/api/v1/admin/cohorts/{cohort.id}/attendance/histories/{history_id}"


async def _staff(settings: Settings, codes: set[str], cohort: Cohort) -> dict[str, str]:
    user = await create_applicant()
    user.approve(now=datetime.now(UTC))
    await TortoiseUserRepository().save(user)
    await give_permissions(user.id, codes, cohort_ids=(cohort.id,))
    return bearer(settings, user)


async def _student(cohort: Cohort, name: str = "김수강", **values: object) -> Student:
    student = make_student(cohort_id=cohort.id, name=name, **values)
    await TortoiseStudentRepository().add(student)
    return student


async def _histories(student: Student, day: date = DAY) -> dict[HistoryType, uuid.UUID]:
    """확인 필요 히스토리 둘(조기 퇴실·미퇴실)과 참고 히스토리 하나(최초 입실)."""
    await TortoiseDayHistoryStore().add_histories(
        student.cohort_id,
        day,
        {
            student.id: [
                HistoryDraft(HistoryType.FIRST_ENTRY, kst(9, 50, day), False),
                HistoryDraft(HistoryType.EARLY_EXIT, kst(16, 0, day), True),
                HistoryDraft(HistoryType.NO_CHECKOUT, kst(23, 59, day), True),
            ]
        },
    )
    rows = await AttendanceHistoryModel.filter(student_id=student.id, attend_date=day)
    return {HistoryType(r.type): r.id for r in rows}


def _body(*history_ids: uuid.UUID, **values: object) -> dict[str, object]:
    body: dict[str, object] = {
        "history_ids": [str(i) for i in history_ids],
        "requested_code": "05",
        "reason": "병원 진료로 조퇴",
    }
    body.update(values)
    return body


@pytest.fixture
async def admin(settings: Settings) -> dict[str, str]:
    result = await create_super_admin("boss@nextrunners.co.kr", settings=settings)
    return bearer(settings, result.user)


async def test_create_binds_evidence_and_blocks_second_pending(
    client: AsyncClient, admin: dict[str, str]
) -> None:
    cohort = await create_cohort("AC", cohort_number=7)
    kim = await _student(cohort)
    ids = await _histories(kim)
    await TortoiseAttendanceRecordStore().save_hrd(
        cohort.id,
        DAY,
        created={kim.id: HrdDayValues(600, 960, "01", "출석")},
        changed={},
        seen=[],
        now=datetime.now(UTC),
        recheck=False,
    )

    res = await client.post(
        url(cohort),
        headers=admin,
        json=_body(ids[HistoryType.EARLY_EXIT], requested_exit_minute=960, memo=" 증빙 받음 "),
    )
    assert res.status_code == 201, res.text
    body = res.json()
    assert (body["status"], body["student_id"], body["attend_date"]) == (
        "PENDING",
        str(kim.id),
        DAY.isoformat(),
    )
    assert (body["student_name"], body["hrd_linked"], body["memo"]) == (
        "김수강",
        False,
        "증빙 받음",
    )
    assert (body["requested_code"], body["requested_exit_minute"]) == ("05", 960)
    assert body["requested_by_name"] is not None
    assert body["hrd"] == {
        "status_code": "01",
        "status_name": "출석",
        "entry_minute": 600,
        "exit_minute": 960,
    }
    (evidence,) = body["histories"]
    assert (evidence["check_status"], evidence["check_result"]) == ("DONE", "CORRECTION_REQUESTED")
    assert evidence["correction_id"] == body["id"]

    # 묶인 히스토리는 확인 API로 바꾸지 않는다
    check = await client.post(
        history_url(cohort, ids[HistoryType.EARLY_EXIT]) + "/check",
        headers=admin,
        json={"memo": "확인", "action": "NO_ACTION"},
    )
    assert check.json()["error"]["code"] == "attendance_history_in_correction"
    # 같은 수강생·날짜 반영 대기는 하나
    again = await client.post(url(cohort), headers=admin, json=_body(ids[HistoryType.NO_CHECKOUT]))
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "attendance_correction_pending_exists"
    no_checkout = await client.get(history_url(cohort, ids[HistoryType.NO_CHECKOUT]), headers=admin)
    assert no_checkout.json()["check_status"] == "PENDING"  # 실패한 요청은 되돌린다
    assert await AuditLogModel.filter(action="attendance.correction.create").count() == 1


async def test_create_validation(client: AsyncClient, admin: dict[str, str]) -> None:
    cohort = await create_cohort("AD", cohort_number=7)
    kim = await _student(cohort)
    lee = await _student(cohort, "이수강")
    kim_ids, lee_ids = await _histories(kim), await _histories(lee)

    cases = [
        (_body(kim_ids[HistoryType.FIRST_ENTRY]), 422, "attendance_correction_evidence_invalid"),
        (
            _body(kim_ids[HistoryType.EARLY_EXIT], lee_ids[HistoryType.EARLY_EXIT]),
            422,
            "attendance_correction_evidence_mixed",
        ),
        (_body(uuid.uuid4()), 404, "attendance_history_not_found"),
        (
            _body(
                kim_ids[HistoryType.EARLY_EXIT],
                requested_entry_minute=900,
                requested_exit_minute=600,
            ),
            422,
            "attendance_correction_time_invalid",
        ),
        (
            _body(kim_ids[HistoryType.EARLY_EXIT], reason="   "),
            422,
            "attendance_correction_reason_required",
        ),
    ]
    for body, status, code in cases:
        res = await client.post(url(cohort), headers=admin, json=body)
        assert res.status_code == status, (code, res.text)
        assert res.json()["error"]["code"] == code
    bad_code = await client.post(
        url(cohort), headers=admin, json=_body(kim_ids[HistoryType.EARLY_EXIT], requested_code="99")
    )
    assert bad_code.status_code == 422  # 요청 검증
    future = await _student(cohort, "박수강")
    tomorrow = datetime.now(KST).date().replace(year=datetime.now(KST).year + 1)
    future_ids = await _histories(future, tomorrow)
    res = await client.post(
        url(cohort), headers=admin, json=_body(future_ids[HistoryType.EARLY_EXIT])
    )
    assert res.json()["error"]["code"] == "attendance_correction_future_date"


async def test_update_evidence_request_and_memo(client: AsyncClient, admin: dict[str, str]) -> None:
    cohort = await create_cohort("AE", cohort_number=7)
    kim = await _student(cohort, hrd_trainee_id="HRD0001")
    ids = await _histories(kim)
    created = await client.post(
        url(cohort),
        headers=admin,
        json=_body(ids[HistoryType.EARLY_EXIT], requested_entry_minute=600),
    )
    correction_id = created.json()["id"]
    assert created.json()["hrd_linked"] is True

    res = await client.patch(
        url(cohort, correction_id),
        headers=admin,
        json={
            "history_ids": [str(ids[HistoryType.NO_CHECKOUT])],
            "requested_code": "01",
            "requested_entry_minute": None,
            "memo": "다시 확인",
        },
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert (body["requested_code"], body["requested_entry_minute"], body["memo"]) == (
        "01",
        None,
        "다시 확인",
    )
    assert body["reason"] == "병원 진료로 조퇴"  # 보내지 않은 칸은 그대로
    assert body["history_ids"] == [str(ids[HistoryType.NO_CHECKOUT])]
    early = (
        await client.get(history_url(cohort, ids[HistoryType.EARLY_EXIT]), headers=admin)
    ).json()
    assert (early["check_status"], early["check_result"], early["correction_id"]) == (
        "PENDING",
        None,
        None,
    )
    late = (
        await client.get(history_url(cohort, ids[HistoryType.NO_CHECKOUT]), headers=admin)
    ).json()
    assert (late["check_result"], late["correction_id"]) == ("CORRECTION_REQUESTED", correction_id)

    # 근거를 그대로 두고 둘로 늘리기
    both = await client.patch(
        url(cohort, correction_id),
        headers=admin,
        json={"history_ids": [str(ids[HistoryType.NO_CHECKOUT]), str(ids[HistoryType.EARLY_EXIT])]},
    )
    assert len(both.json()["histories"]) == 2
    assert await AuditLogModel.filter(action="attendance.correction.update").count() == 2


async def test_cancel_returns_evidence_and_allows_new(
    app: FastAPI, client: AsyncClient, admin: dict[str, str]
) -> None:
    cohort = await create_cohort("AF", cohort_number=7)
    kim = await _student(cohort)
    ids = await _histories(kim)
    sent = await AttendanceDeliveryModel.create(
        id=alert_delivery_id(ids[HistoryType.EARLY_EXIT]),
        cohort_id=cohort.id,
        kind=DeliveryKind.HISTORY_ALERT,
        channel=DeliveryChannel.SLACK,
        history_id=ids[HistoryType.EARLY_EXIT],
        delivery_revision=0,
        message={},
        status=DeliveryStatus.SENT,
        due_at=datetime.now(UTC),
        provider_channel_id="C1",
        provider_message_id="1765.1",
    )
    first = (
        await client.post(url(cohort), headers=admin, json=_body(ids[HistoryType.EARLY_EXIT]))
    ).json()

    res = await client.post(url(cohort, first["id"], "/cancel"), headers=admin)
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "CANCELED"
    assert body["closed_at"] is not None
    assert body["canceled_by_name"] is not None
    assert body["history_ids"] == [str(ids[HistoryType.EARLY_EXIT])]  # 취소된 근거도 남는다
    (evidence,) = body["histories"]
    assert (evidence["check_status"], evidence["correction_id"]) == ("PENDING", None)
    # 만들 때와 취소할 때 보낸 Slack 알림을 다시 그리도록 예약한다 (T58 ④)
    await sent.refresh_from_db()
    assert sent.update_due_at is not None
    assert app.state.attendance_alerts.kicks == 2

    again = await client.post(url(cohort, first["id"], "/cancel"), headers=admin)
    assert again.json()["error"]["code"] == "attendance_correction_not_cancelable"
    patch = await client.patch(url(cohort, first["id"]), headers=admin, json={"memo": "x"})
    assert patch.json()["error"]["code"] == "attendance_correction_canceled"
    second = await client.post(url(cohort), headers=admin, json=_body(ids[HistoryType.EARLY_EXIT]))
    assert second.status_code == 201


async def test_list_filters_counts_and_cursor(
    client: AsyncClient, admin: dict[str, str], settings: Settings
) -> None:
    cohort = await create_cohort("AG", cohort_number=7)
    kim = await _student(cohort)
    lee = await _student(cohort, "이수강")
    kim_ids, lee_ids = await _histories(kim), await _histories(lee)
    other_day = await _histories(kim, date(2026, 12, 9))
    created = []
    for history_id in (
        kim_ids[HistoryType.EARLY_EXIT],
        lee_ids[HistoryType.EARLY_EXIT],
        other_day[HistoryType.EARLY_EXIT],
    ):
        res = await client.post(url(cohort), headers=admin, json=_body(history_id))
        created.append(res.json()["id"])
    await client.post(url(cohort, created[1], "/cancel"), headers=admin)
    reader = await _staff(settings, {"attendance.monitor.read"}, cohort)

    res = await client.get(url(cohort), headers=reader, params={"limit": 2})
    body = res.json()
    assert [i["id"] for i in body["items"]] == [created[2], created[1]]
    assert body["counts"] == {"pending": 2, "reflected": 0, "not_reflected": 0, "canceled": 1}
    rest = await client.get(
        url(cohort), headers=reader, params={"limit": 2, "cursor": body["next_cursor"]}
    )
    assert [i["id"] for i in rest.json()["items"]] == [created[0]]
    assert rest.json()["next_cursor"] is None

    pending = await client.get(
        url(cohort),
        headers=reader,
        params={"status": ["PENDING"], "from": "2026-12-10", "student_id": str(kim.id)},
    )
    assert [i["id"] for i in pending.json()["items"]] == [created[0]]
    assert pending.json()["counts"]["pending"] == 1
    assert (await client.get(url(cohort, uuid.uuid4()), headers=reader)).status_code == 404


async def test_permissions(client: AsyncClient, settings: Settings) -> None:
    cohort = await create_cohort("AJ", cohort_number=7)
    kim = await _student(cohort)
    ids = await _histories(kim)
    reader = await _staff(settings, {"attendance.monitor.read"}, cohort)
    manager = await _staff(settings, {"attendance.monitor.manage"}, cohort)

    assert (await client.get(url(cohort))).status_code == 401
    assert (await client.get(url(cohort), headers=reader)).status_code == 200
    denied = await client.post(url(cohort), headers=reader, json=_body(ids[HistoryType.EARLY_EXIT]))
    assert denied.status_code == 403
    res = await client.post(url(cohort), headers=manager, json=_body(ids[HistoryType.EARLY_EXIT]))
    assert res.status_code == 201
    other = await create_cohort("AK", cohort_number=7)
    assert (await client.get(url(other), headers=manager)).status_code == 403


async def _dms(student: Student) -> list[tuple[str, dict[str, Any]]]:
    rows = await AttendanceDeliveryModel.filter(
        kind=DeliveryKind.STUDENT_DM, student_id=student.id
    ).order_by("created_at", "id")
    found = []
    for r in rows:
        message: dict[str, Any] = r.message
        assert r.history_id is None  # type: ignore[attr-defined]  # FK id 칸, 정정 DM은 정정 기록이 근거
        found.append((message["kind"], message.get("values", {})))
    return found


async def test_correction_enqueues_student_dms(client: AsyncClient, admin: dict[str, str]) -> None:
    cohort = await create_cohort("AD", cohort_number=7)
    await AttendanceSettingsModel.create(cohort_id=cohort.id, student_dm_enabled=True)
    kim = await _student(cohort)
    ids = await _histories(kim)
    created = (
        await client.post(
            url(cohort),
            headers=admin,
            json=_body(ids[HistoryType.EARLY_EXIT], requested_exit_minute=960),
        )
    ).json()
    # 사유만 바꾸면 보내지 않고, 요청 출결 코드가 바뀌면 보낸다 (T63 ⑥)
    await client.patch(url(cohort, created["id"]), headers=admin, json={"reason": "다른 사유"})
    await client.patch(
        url(cohort, created["id"]),
        headers=admin,
        json={"requested_code": "02", "requested_exit_minute": None},
    )
    await client.post(url(cohort, created["id"], "/cancel"), headers=admin)

    first = await AttendanceDeliveryModel.filter(kind=DeliveryKind.STUDENT_DM).first()
    assert first is not None
    assert first.message["correction_id"] == created["id"]
    assert await _dms(kim) == [
        ("CORRECTION_CREATED", {"요청 출결": "조퇴 (퇴실 16:00)"}),
        ("CORRECTION_CHANGED", {"이전 요청 출결": "조퇴 (퇴실 16:00)", "요청 출결": "결석"}),
        ("CORRECTION_CANCELED", {"요청 출결": "결석"}),
    ]


async def test_no_correction_dm_when_dm_off(client: AsyncClient, admin: dict[str, str]) -> None:
    cohort = await create_cohort("AE", cohort_number=7)
    await AttendanceSettingsModel.create(cohort_id=cohort.id, student_dm_enabled=False)
    kim = await _student(cohort)
    ids = await _histories(kim)
    res = await client.post(url(cohort), headers=admin, json=_body(ids[HistoryType.EARLY_EXIT]))
    assert res.status_code == 201
    assert await _dms(kim) == []
