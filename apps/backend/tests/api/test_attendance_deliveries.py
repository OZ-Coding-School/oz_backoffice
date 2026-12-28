"""출결 발송 이력 API (FA-6, decisions T97)."""

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient

from app.contexts.academy.domain.entities import Cohort, Student
from app.contexts.academy.infrastructure.repositories import TortoiseStudentRepository
from app.contexts.attendance.domain.enums import (
    DeliveryChannel,
    DeliveryKind,
    DeliveryStatus,
    HistoryType,
)
from app.contexts.attendance.domain.state import HistoryDraft, Presence
from app.contexts.attendance.infrastructure.models import (
    AttendanceDeliveryModel,
    AttendanceHistoryModel,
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

DAY = date(2026, 12, 10)
BASE = datetime(2026, 12, 10, 10, 0, tzinfo=KST)


def bearer(settings: Settings, user: User) -> dict[str, str]:
    token, _ = JWTService(settings).encode(str(user.id), "access", now=datetime.now(UTC))
    return {"Authorization": f"Bearer {token}"}


def url(cohort: Cohort, delivery_id: str | None = None, suffix: str = "") -> str:
    base = f"/api/v1/admin/cohorts/{cohort.id}/attendance/deliveries"
    return f"{base}/{delivery_id}{suffix}" if delivery_id else base


async def _staff(settings: Settings, codes: set[str], cohort: Cohort) -> dict[str, str]:
    user = await create_applicant()
    user.approve(now=datetime.now(UTC))
    await TortoiseUserRepository().save(user)
    await give_permissions(user.id, codes, cohort_ids=(cohort.id,))
    return bearer(settings, user)


async def _student(cohort: Cohort, name: str) -> Student:
    student = make_student(cohort_id=cohort.id, name=name)
    await TortoiseStudentRepository().add(student)
    return student


async def _history(student: Student) -> AttendanceHistoryModel:
    await TortoiseZepRecordStore().save_zep(
        student.cohort_id,
        student.id,
        DAY,
        presence=Presence(online=True, online_at=BASE),
        breaks=[],
        histories=[HistoryDraft(HistoryType.ZEP_ENTERED, BASE)],
    )
    row = await AttendanceHistoryModel.filter(student_id=student.id).first()
    assert row is not None
    return row


def _slack(text: str) -> dict[str, Any]:
    return {
        "text": "알림",
        "blocks": [{"type": "section", "text": {"type": "mrkdwn", "text": text}}],
        "color": "#F59E0B",
        "mention_names": {"U1": "김조교"},
    }


async def _delivery(
    cohort: Cohort,
    id_: str,
    minute: int,
    status: DeliveryStatus,
    *,
    channel: DeliveryChannel = DeliveryChannel.SLACK,
    kind: DeliveryKind = DeliveryKind.HISTORY_ALERT,
    message: dict[str, Any],
    student: Student | None = None,
    history_id: uuid.UUID | None = None,
    manual_retries: int = 0,
) -> None:
    at = BASE + timedelta(minutes=minute)
    row = await AttendanceDeliveryModel.create(
        id=id_,
        cohort_id=cohort.id,
        kind=kind,
        channel=channel,
        history_id=history_id,
        student_id=student.id if student else None,
        delivery_revision=1,
        message=message,
        status=status,
        due_at=at,
        sending_at=at,
        manual_retries=manual_retries,
        transitions=[{"at": at.isoformat(), "status": "PENDING"}],
    )
    await AttendanceDeliveryModel.filter(id=row.id).update(created_at=at)


async def _seed(cohort: Cohort) -> tuple[Student, Student]:
    kim = await _student(cohort, "김민준")
    lee = await _student(cohort, "이도윤")
    h = await _history(kim)
    h_lee = await _history(lee)
    await _delivery(
        cohort,
        "a-sent",
        1,
        DeliveryStatus.SENT,
        message={"notice": "DAILY_BREAK_OVER", "slack": _slack("⚠️ *1일 휴식 초과 알림*  <@U1>")},
        history_id=h.id,
    )
    await _delivery(
        cohort,
        "a-failed",
        2,
        DeliveryStatus.FAILED,
        message={"notice": "BREAK_OVER_LIMIT", "slack": _slack("*1회 휴식 초과*\n• 경과 25분")},
        history_id=h_lee.id,
    )
    await _delivery(
        cohort,
        "a-uncertain",
        3,
        DeliveryStatus.UNCERTAIN,
        message={"notice": "ABSENCE_TARGET"},
        history_id=h.id,
        manual_retries=3,
    )
    await _delivery(
        cohort,
        "s-summary",
        4,
        DeliveryStatus.SENT,
        kind=DeliveryKind.DAILY_SUMMARY,
        message={
            "notice": "NO_CHECKOUT_SHARE",
            "day": "2026-12-09",
            "student_ids": [str(lee.id), str(kim.id)],
            "slack": _slack("📋 *미퇴실자 공유*"),
        },
    )
    await _delivery(
        cohort, "a-pending", 5, DeliveryStatus.PENDING, message={"notice": "X"}, history_id=h.id
    )
    await _delivery(
        cohort,
        "dm-1",
        6,
        DeliveryStatus.CANCELLED,
        channel=DeliveryChannel.DISCORD,
        kind=DeliveryKind.STUDENT_DM,
        message={"notice": "QR_MISSING", "day": "2026-12-10", "content": "## 안내\n\n**입실** QR"},
        student=kim,
    )
    return kim, lee


async def test_list_tabs_filters_search_and_counts(client: AsyncClient, settings: Settings) -> None:
    cohort = await create_cohort("DL", cohort_number=3)
    await _seed(cohort)
    reader = await _staff(settings, {"attendance.delivery.read"}, cohort)

    body = (await client.get(url(cohort), headers=reader)).json()
    assert [i["id"] for i in body["items"]] == ["s-summary", "a-uncertain", "a-failed", "a-sent"]
    assert body["counts"] == {"all": 4, "sent": 2, "failed": 2, "cancelled": 0}
    assert body["tab_counts"] == {"slack": 4, "dm": 1}
    summary, uncertain, failed, sent = body["items"]
    assert summary["people"] == ["김민준", "이도윤"]
    assert summary["day"] == "2026-12-09"
    assert sent["people"] == ["김민준"]
    assert sent["preview"] == "⚠️ 1일 휴식 초과 알림"
    assert sent["day"] == "2026-12-10"
    assert failed["preview"] == "1회 휴식 초과 · 경과 25분"
    assert (failed["reviewable"], failed["can_resend"]) == (True, True)
    assert (uncertain["reviewable"], uncertain["can_resend"]) == (True, False)
    assert (sent["reviewable"], sent["can_resend"]) == (False, False)

    failed_only = await client.get(url(cohort), params={"status": "FAILED"}, headers=reader)
    assert [i["id"] for i in failed_only.json()["items"]] == ["a-uncertain", "a-failed"]

    dm = (await client.get(url(cohort), params={"tab": "DM"}, headers=reader)).json()
    assert [i["id"] for i in dm["items"]] == ["dm-1"]
    assert dm["items"][0]["preview"] == "입실 QR"
    assert dm["counts"] == {"all": 1, "sent": 0, "failed": 0, "cancelled": 1}

    by_name = (await client.get(url(cohort), params={"q": "도윤"}, headers=reader)).json()
    assert [i["id"] for i in by_name["items"]] == ["s-summary", "a-failed"]
    assert by_name["tab_counts"] == {"slack": 2, "dm": 0}
    by_text = (await client.get(url(cohort), params={"q": "경과 25"}, headers=reader)).json()
    assert [i["id"] for i in by_text["items"]] == ["a-failed"]
    by_dm = await client.get(url(cohort), params={"tab": "DM", "q": "입실"}, headers=reader)
    assert [i["id"] for i in by_dm.json()["items"]] == ["dm-1"]
    literal = (await client.get(url(cohort), params={"q": "%"}, headers=reader)).json()
    assert literal["items"] == []

    first = (await client.get(url(cohort), params={"limit": 3}, headers=reader)).json()
    assert len(first["items"]) == 3
    rest = await client.get(
        url(cohort), params={"limit": 3, "cursor": first["next_cursor"]}, headers=reader
    )
    assert [i["id"] for i in rest.json()["items"]] == ["a-sent"]
    assert rest.json()["next_cursor"] is None


async def test_detail_has_content_transitions_and_history(
    client: AsyncClient, settings: Settings
) -> None:
    cohort = await create_cohort("DL", cohort_number=3)
    await _seed(cohort)
    reader = await _staff(settings, {"attendance.delivery.read"}, cohort)

    res = await client.get(url(cohort, "a-sent"), headers=reader)
    assert res.status_code == 200
    body = res.json()
    assert body["slack"]["mention_names"] == {"U1": "김조교"}
    assert body["transitions"][0]["status"] == "PENDING"
    assert body["history"]["type"] == "ZEP_ENTERED"
    dm = (await client.get(url(cohort, "dm-1"), headers=reader)).json()
    assert dm["dm_content"].startswith("## 안내")
    assert dm["history"] is None

    missing = await client.get(url(cohort, "nope"), headers=reader)
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "attendance_delivery_not_found"


async def test_review_delivered_and_resend(client: AsyncClient, settings: Settings) -> None:
    cohort = await create_cohort("DL", cohort_number=3)
    await _seed(cohort)
    manager = await _staff(settings, {"attendance.delivery.manage"}, cohort)

    res = await client.post(
        url(cohort, "a-uncertain", "/review"), json={"action": "DELIVERED"}, headers=manager
    )
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "SENT"
    assert body["review_decision"] == "DELIVERED"
    assert body["reviewed_by_name"]  # 처리한 직원 이름
    assert body["transitions"][-1]["reason"] == "reviewed_delivered"

    resend = await client.post(
        url(cohort, "a-failed", "/review"), json={"action": "RESEND"}, headers=manager
    )
    assert resend.status_code == 200
    row = await AttendanceDeliveryModel.get(id="a-failed")
    assert (row.status, row.manual_retries, row.attempts) == (DeliveryStatus.PENDING, 1, 0)
    assert not row.error
    assert row.review_decision == "NOT_DELIVERED"
    actions = await AuditLogModel.filter(target_type="attendance_delivery").values_list(
        "action", flat=True
    )
    assert sorted(str(a) for a in actions) == [
        "attendance.delivery.delivered",
        "attendance.delivery.resend",
    ]

    again = await client.post(
        url(cohort, "a-sent", "/review"), json={"action": "DELIVERED"}, headers=manager
    )
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "attendance_delivery_not_reviewable"


async def test_resend_limit(client: AsyncClient, settings: Settings) -> None:
    cohort = await create_cohort("DL", cohort_number=3)
    await _seed(cohort)
    manager = await _staff(settings, {"attendance.delivery.manage"}, cohort)
    res = await client.post(
        url(cohort, "a-uncertain", "/review"), json={"action": "RESEND"}, headers=manager
    )
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "attendance_delivery_resend_limit"


async def test_permissions(client: AsyncClient, settings: Settings) -> None:
    cohort = await create_cohort("DL", cohort_number=3)
    other = await create_cohort("DX", cohort_number=4)
    await _seed(cohort)
    reader = await _staff(settings, {"attendance.delivery.read"}, cohort)
    elsewhere = await _staff(settings, {"attendance.delivery.read"}, other)

    assert (await client.get(url(cohort))).status_code == 401
    assert (await client.get(url(cohort), headers=elsewhere)).status_code == 403
    denied = await client.post(
        url(cohort, "a-failed", "/review"), json={"action": "DELIVERED"}, headers=reader
    )
    assert denied.status_code == 403
