"""휴가 알림 발송 행 저장소와 CHECK (VA-3b-1, decisions V15)."""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from tortoise import connections
from tortoise.exceptions import IntegrityError

from app.contexts.attendance.domain.delivery import SendOutcome
from app.contexts.attendance.domain.enums import DeliveryKind, DeliveryStatus, SlackAlertKind
from app.contexts.attendance.domain.vacation_notices import (
    RequestAlertValues,
    VacationOutcome,
    request_alert,
)
from app.contexts.attendance.infrastructure.models import AttendanceSettingsModel
from app.contexts.attendance.infrastructure.models.delivery import AttendanceDeliveryModel
from app.contexts.attendance.infrastructure.vacation_notices import TortoiseVacationNoticeStore
from app.contexts.attendance.infrastructure.vacations import TortoiseVacationRequestRepository
from tests.integration.attendance.test_vacation_store import _base

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 28, 9, 0, tzinfo=UTC)
STORE = TortoiseVacationNoticeStore()
VALUES = RequestAlertValues(
    target="과정 1기 김수강",
    days="12/28(월) ~ 12/29(화) · 2일",
    reason="병원",
    available=0,
    tags=(),
    mention_names={},
    url="https://bo.example/v",
)
KINDS = [DeliveryKind.VACATION_ALERT, DeliveryKind.VACATION_DM]


async def _request(code: str) -> Any:
    request = await _base(code)
    await TortoiseVacationRequestRepository().add(request)
    await AttendanceSettingsModel.create(
        cohort_id=request.cohort_id, slack_alerts_enabled=True, student_dm_enabled=True
    )
    return request


async def _enqueue(request: Any) -> None:
    assert await STORE.enqueue_alert(
        delivery_id=f"alert-{request.id}",
        cohort_id=request.cohort_id,
        request_id=request.id,
        notice=SlackAlertKind.VACATION_REQUESTED,
        draft=request_alert(VALUES),
        values=VALUES.to_json(),
        now=NOW,
    )


async def test_enqueue_is_idempotent_and_revised_once() -> None:
    request = await _request("VS")
    await _enqueue(request)
    # 같은 id는 다시 넣지 않는다
    assert not await STORE.enqueue_alert(
        delivery_id=f"alert-{request.id}",
        cohort_id=request.cohort_id,
        request_id=request.id,
        notice=SlackAlertKind.VACATION_REQUESTED,
        draft=request_alert(VALUES),
        values=VALUES.to_json(),
        now=NOW,
    )
    assert await STORE.request_alert_values(request.id) == VALUES.to_json()

    # 보내는 중에 처리되면 보낸 뒤 고치도록 예약한다
    job = await STORE.claim(NOW, KINDS)
    assert job is not None
    assert job.draft == request_alert(VALUES)
    approved = request_alert(VALUES, VacationOutcome.APPROVED)
    assert await STORE.revise_request_alert(request.id, approved, VacationOutcome.APPROVED, NOW)
    # 처음 결과만
    rejected = request_alert(VALUES, VacationOutcome.REJECTED)
    assert not await STORE.revise_request_alert(request.id, rejected, VacationOutcome.REJECTED, NOW)
    assert await STORE.request_alert_values(request.id) is None

    later = NOW + timedelta(seconds=5)
    await STORE.finish(job, SendOutcome(DeliveryStatus.SENT), channel_id="C1", ts="1.1", now=later)
    row = await AttendanceDeliveryModel.get(id=job.id)
    assert row.message["slack"] == row.message["draft"]  # 보낸 문구는 처음 문구
    update = await STORE.claim_update(later)
    assert update is not None
    assert (update.channel_id, update.ts, update.draft) == ("C1", "1.1", approved)
    await STORE.finish_update(update, error=None, retry_at=None)
    row = await AttendanceDeliveryModel.get(id=job.id)
    assert "edit" not in row.message
    assert row.message["slack"]["blocks"][0]["text"]["text"].endswith("✅ *승인완료*")
    assert await STORE.claim_update(later) is None


async def test_enqueue_respects_switches() -> None:
    request = await _request("VT")
    await AttendanceSettingsModel.filter(cohort_id=request.cohort_id).update(
        slack_alert_kinds_off=["VACATION_REQUESTED"], student_dm_enabled=False
    )
    assert not await STORE.enqueue_alert(
        delivery_id="off",
        cohort_id=request.cohort_id,
        request_id=request.id,
        notice=SlackAlertKind.VACATION_REQUESTED,
        draft=request_alert(VALUES),
        values=None,
        now=NOW,
    )
    assert not await STORE.enqueue_dm(
        delivery_id="dm-off",
        cohort_id=request.cohort_id,
        request_id=request.id,
        student_id=request.student_id,
        notice="VACATION_APPROVED",
        content="승인",
        now=NOW,
    )


@pytest.mark.parametrize(
    ("kind", "channel", "student", "vacation"),
    [
        ("VACATION_DM", "DISCORD", False, True),  # DM은 수강생 필수
        ("VACATION_ALERT", "DISCORD", False, True),  # 휴가 Slack 알림은 Slack만
        ("VACATION_ALERT", "SLACK", False, False),  # 휴가 알림은 휴가 신청 필수
        ("SLACK_ALERT", "SLACK", False, True),  # 출결 알림은 휴가 신청을 가리키지 않는다
    ],
)
async def test_check_constraints(kind: str, channel: str, student: bool, vacation: bool) -> None:
    request = await _request("VU")
    with pytest.raises(IntegrityError):
        await connections.get("default").execute_query(
            "INSERT INTO attendance_deliveries (id, cohort_id, kind, channel, student_id, "
            "vacation_request_id, delivery_revision, message, status, due_at, created_at) "
            "VALUES ('x', $1, $2, $3, $4, $5, 0, '{}'::jsonb, 'PENDING', now(), now())",
            [
                request.cohort_id,
                kind,
                channel,
                request.student_id if student else None,
                request.id if vacation else None,
            ],
        )
