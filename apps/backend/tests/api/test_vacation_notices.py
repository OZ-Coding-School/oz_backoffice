"""휴가 신청 알림 흐름 (VA-3b-1, decisions V15). 실제 DB, Slack·Discord는 가짜."""

from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from app.composition.attendance_cohorts import AttendanceCohortsComposer
from app.contexts.academy.domain.entities import Cohort
from app.contexts.academy.infrastructure.models import BootcampModel, StudentModel
from app.contexts.attendance.application.vacation_notices import VacationNoticeSender
from app.contexts.attendance.infrastructure.models.delivery import AttendanceDeliveryModel
from app.contexts.attendance.infrastructure.models.settings import AttendanceSettingsModel
from app.contexts.attendance.infrastructure.repositories import (
    TortoiseAttendanceSettingsRepository,
)
from app.contexts.attendance.infrastructure.vacation_notices import TortoiseVacationNoticeStore
from app.contexts.identity.domain.entities import User
from app.core.clock import FixedClock
from app.core.config import Settings
from tests.api.test_admin_vacations import MANAGE, READ, _staff, url
from tests.api.test_my_vacations import NOW, _student, _submit, bearer
from tests.factories.academy import create_cohort
from tests.fakes.educator import FakeFileStorage
from tests.unit.attendance.test_alert_sender import FakePoster
from tests.unit.attendance.test_dm_sender import FakeDiscord

pytestmark = pytest.mark.api

DISCORD_ID = "123456789012345678"


@pytest.fixture
def storage(app: FastAPI) -> FakeFileStorage:
    app.state.clock = FixedClock(NOW)
    fake = FakeFileStorage()
    app.state.storage = fake
    return fake


async def _cohort(code: str, name: str = "헬스케어", **settings: Any) -> Cohort:
    # 11/1 개강 → 1/5 기준 생긴 휴가 2개
    cohort = await create_cohort(code, cohort_number=7)
    await BootcampModel.filter(id=cohort.bootcamp_id).update(
        name=name, attendance_slack_channel_id="C-ALERT"
    )
    await AttendanceSettingsModel.create(
        cohort_id=cohort.id,
        **({"slack_alerts_enabled": True, "student_dm_enabled": True} | settings),
    )
    return cohort


def _sender(app: FastAPI, poster: FakePoster, discord: FakeDiscord) -> VacationNoticeSender:
    clock = FixedClock(NOW)
    composer: AttendanceCohortsComposer = app.state.attendance_cohorts
    return VacationNoticeSender(
        store=TortoiseVacationNoticeStore(),
        settings=TortoiseAttendanceSettingsRepository(),
        directory=composer,
        poster=poster,
        dm_ready=True,
        discord=discord,  # type: ignore[arg-type]  # 쓰는 메서드만 구현
        clock=clock,
    )


async def _student_with_discord(cohort: Cohort) -> User:
    user = await _student(cohort)
    await StudentModel.filter(user_id=user.id).update(discord_user_id=DISCORD_ID)
    return user


async def _rows(request_id: str) -> dict[str, AttendanceDeliveryModel]:
    """알림 종류 → 발송 행 (같은 시각에 들어가 순서로는 가릴 수 없다)."""
    rows = await AttendanceDeliveryModel.filter(vacation_request_id=request_id)
    return {str(r.message["notice"]): r for r in rows}


def _section(blocks: list[dict[str, Any]]) -> str:
    return str(blocks[0]["text"]["text"])


async def test_request_approve_cancel_refund(
    app: FastAPI, client: AsyncClient, settings: Settings, storage: FakeFileStorage
) -> None:
    cohort = await _cohort("VN")
    student = bearer(settings, await _student_with_discord(cohort))
    code, body = await _submit(
        client, student, cohort, "2027-01-05", "2027-01-06", reason="병원 진료"
    )
    assert code == 201, body
    [alert] = (await _rows(body["id"])).values()
    assert (alert.kind, alert.status, alert.message["notice"]) == (
        "VACATION_ALERT",
        "PENDING",
        "VACATION_REQUESTED",
    )
    assert _section(alert.message["draft"]["blocks"]).split("\n")[1:] == [
        "*헬스케어 7기 김오즈*",
        "• 휴가 신청일: 1/5(화) ~ 1/6(수) · 2일",
        "• 사유: 병원 진료",
        "• 휴가 잔여일수: 0일",
    ]

    poster, discord = FakePoster(), FakeDiscord()
    summary = await _sender(app, poster, discord).run()
    assert summary.results == {"SENT": 1}
    assert [p[0] for p in poster.posts] == ["C-ALERT"]
    await alert.refresh_from_db()
    assert (alert.status, alert.provider_message_id) == ("SENT", "1765.1")
    assert alert.message["slack"] == alert.message["draft"]

    _, manager = await _staff(settings, cohort, READ, MANAGE)
    approved = await client.post(url(cohort, f"/{body['id']}/approve"), headers=manager)
    assert approved.status_code == 200, approved.text
    rows = await _rows(body["id"])
    alert_row, dm = rows["VACATION_REQUESTED"], rows["VACATION_APPROVED"]
    assert alert_row.message["outcome"] == "APPROVED"
    assert alert_row.update_due_at is not None
    assert (dm.kind, dm.channel) == ("VACATION_DM", "DISCORD")

    summary = await _sender(app, poster, discord).run()
    assert (summary.results, summary.updated) == ({"SENT": 1}, 1)
    assert _section(poster.edits[0][2]).endswith("✅ *승인완료*")
    assert discord.sent[0][0] == DISCORD_ID
    assert "- 휴가 신청일: 1/5(화) ~ 1/6(수) · 2일" in discord.sent[0][1]
    await alert_row.refresh_from_db()
    assert "edit" not in alert_row.message
    assert _section(alert_row.message["slack"]["blocks"]).endswith("✅ *승인완료*")

    # 반려·다시 처리해도 알림은 처음 결과 그대로 (승인 뒤엔 반려가 막히므로 HRD 처리 → 직권 취소)
    hrd = await client.post(url(cohort, f"/{body['id']}/hrd-processed"), headers=manager)
    assert hrd.status_code == 200, hrd.text
    canceled = await client.post(
        url(cohort, f"/{body['id']}/cancel"),
        headers=manager,
        json={"dates": ["2027-01-06"], "reason": "중복 신청"},
    )
    assert canceled.status_code == 200, canceled.text
    cancellation = canceled.json()["cancellations"][0]["id"]
    staff_dm = (await _rows(body["id"]))["VACATION_STAFF_CANCELED"]
    assert "- 휴가 취소일: 1/6(수) · 1일" in staff_dm.message["content"]
    assert "운영진의 행정 처리 이후 복구될 예정입니다." in staff_dm.message["content"]

    done = await client.post(
        url(cohort, f"/{body['id']}/cancellations/{cancellation}/hrd-processed"),
        headers=manager,
    )
    assert done.status_code == 200, done.text
    refund = (await _rows(body["id"]))["VACATION_REFUNDED"]
    assert "취소된 휴가(1/6(수))" in refund.message["content"]
    assert "- 복구 전 잔여 휴가일수: 0일" in refund.message["content"]
    assert "- 복구 후 잔여 휴가일수: 1일" in refund.message["content"]
    alert_row = (await _rows(body["id"]))["VACATION_REQUESTED"]
    assert alert_row.message["outcome"] == "APPROVED"  # 처음 결과만

    summary = await _sender(app, poster, discord).run()
    assert summary.results == {"SENT": 2}
    assert len(discord.sent) == 3

    # 발송 이력에도 보인다
    _, reader = await _staff(settings, cohort, "attendance.delivery.read")
    log = f"/api/v1/admin/cohorts/{cohort.id}/attendance/deliveries"
    slack_log = await client.get(log, headers=reader)
    assert slack_log.status_code == 200, slack_log.text
    assert slack_log.json()["tab_counts"] == {"slack": 1, "dm": 3}
    dm_log = await client.get(f"{log}?tab=DM", headers=reader)
    assert dm_log.status_code == 200, dm_log.text
    one = await client.get(f"{log}/{alert_row.id}", headers=reader)
    assert one.status_code == 200, one.text


async def test_reject_before_send_and_student_cancel(
    app: FastAPI, client: AsyncClient, settings: Settings, storage: FakeFileStorage
) -> None:
    cohort = await _cohort("VM")
    student = bearer(settings, await _student(cohort))  # Discord ID 없음
    _, first = await _submit(client, student, cohort, "2027-01-05", "2027-01-05")
    _, manager = await _staff(settings, cohort, READ, MANAGE)
    rejected = await client.post(
        url(cohort, f"/{first['id']}/reject"), headers=manager, json={"reason": "증빙 없음"}
    )
    assert rejected.status_code == 200, rejected.text
    rows = await _rows(first["id"])
    alert, dm = rows["VACATION_REQUESTED"], rows["VACATION_REJECTED"]
    # 보내기 전이면 보낼 문구를 바꾼다
    assert alert.message["outcome"] == "REJECTED"
    assert alert.update_due_at is None
    assert _section(alert.message["draft"]["blocks"]).endswith("❌ *반려됨*")
    assert "- 반려 사유: 증빙 없음" in dm.message["content"]
    assert "휴가일수(1일)" in dm.message["content"]

    # 승인 전에 모두 취소 → 새 신청 알림은 '취소됨', 취소 알림은 HRD 안내와 함께
    _, second = await _submit(client, student, cohort, "2027-01-06", "2027-01-07")
    canceled = await client.post(
        f"/api/v1/me/vacations/{second['id']}/cancel",
        headers=student,
        json={"dates": ["2027-01-06", "2027-01-07"]},
    )
    assert canceled.status_code == 200, canceled.text
    rows = await _rows(second["id"])
    request_alert, cancel_alert = rows["VACATION_REQUESTED"], rows["VACATION_CANCELED"]
    assert request_alert.message["outcome"] == "CANCELED"
    lines = _section(cancel_alert.message["draft"]["blocks"]).split("\n")
    assert lines[2:] == ["• 취소일: 1/6(수) ~ 1/7(목) · 2일", "• 휴가 잔여일수: 2일"]

    poster, discord = FakePoster(), FakeDiscord()
    summary = await _sender(app, poster, discord).run()
    # Slack 3건 보냄, 반려 DM은 Discord ID가 없어 실패
    assert summary.results == {"SENT": 3, "FAILED": 1}
    await dm.refresh_from_db()
    assert (dm.status, dm.error) == ("FAILED", "no_discord_id")
    # 같은 시각에 들어간 행은 순서가 정해져 있지 않다
    endings = sorted(_section(p[2]).split("\n")[-1] for p in poster.posts)
    assert endings == ["• 휴가 잔여일수: 2일", "❌ *반려됨*", "❌ *취소됨*"]
    assert summary.updated == 0


async def test_switches_gate_enqueue_and_send(
    app: FastAPI, client: AsyncClient, settings: Settings, storage: FakeFileStorage
) -> None:
    cohort = await _cohort("VO", dm_kinds_off=["VACATION_APPROVED"])
    student = bearer(settings, await _student_with_discord(cohort))
    _, body = await _submit(client, student, cohort, "2027-01-05", "2027-01-05")
    _, manager = await _staff(settings, cohort, READ, MANAGE)
    await client.post(url(cohort, f"/{body['id']}/approve"), headers=manager)
    # 승인 DM 종류가 꺼져 있으면 넣지 않는다
    assert list(await _rows(body["id"])) == ["VACATION_REQUESTED"]

    # 보낼 때 Slack 스위치가 꺼졌으면 취소
    await AttendanceSettingsModel.filter(cohort_id=cohort.id).update(slack_alerts_enabled=False)
    summary = await _sender(app, FakePoster(), FakeDiscord()).run()
    assert summary.results == {"CANCELLED": 1}

    other = await _cohort("VP", "다른 과정", slack_alerts_enabled=False, student_dm_enabled=False)
    other_student = bearer(settings, await _student(other))
    _, nothing = await _submit(client, other_student, other, "2027-01-05", "2027-01-05")
    assert await _rows(nothing["id"]) == {}


async def test_delivery_log_shows_requester_and_unsent_draft(
    client: AsyncClient, settings: Settings, storage: FakeFileStorage
) -> None:
    """V16: 휴가 Slack 알림의 해당 인원은 신청한 수강생, 보내지 못했으면 보낼 예정이던 문구."""
    cohort = await _cohort("VQ")
    student = bearer(settings, await _student(cohort))
    _, body = await _submit(client, student, cohort, "2027-01-05", "2027-01-05", reason="병원 진료")
    alert = (await _rows(body["id"]))["VACATION_REQUESTED"]
    await AttendanceDeliveryModel.filter(id=alert.id).update(status="FAILED", error="timeout")

    _, reader = await _staff(settings, cohort, "attendance.delivery.read")
    log = f"/api/v1/admin/cohorts/{cohort.id}/attendance/deliveries"
    res = await client.get(log, headers=reader)
    assert res.status_code == 200, res.text
    [item] = res.json()["items"]
    assert (item["kind"], item["notice"], item["status"]) == (
        "VACATION_ALERT",
        "VACATION_REQUESTED",
        "FAILED",
    )
    assert item["people"] == ["김오즈"]
    assert "휴가 신청 · 헬스케어 7기 김오즈 · 휴가 신청일: 1/5(화) · 1일" in item["preview"]

    for q in ("김오즈", "병원 진료"):
        found = await client.get(log, params={"q": q}, headers=reader)
        assert [i["id"] for i in found.json()["items"]] == [alert.id], q
    none = await client.get(log, params={"q": "없는 말"}, headers=reader)
    assert none.json()["items"] == []

    one = await client.get(f"{log}/{alert.id}", headers=reader)
    assert one.status_code == 200, one.text
    assert one.json()["slack"]["color"] == "#E8912D"
    assert "• 사유: 병원 진료" in one.json()["slack"]["blocks"][0]["text"]["text"]
