"""발송 큐 저장소 (AT-13a, decisions T21·T58·T84 ③).

즉시 알리는 유형은 R-3에서 정하므로(R-2에서는 비어 있음) 테스트가 유형을 넣어 큐 동작을 본다.
"""

import uuid
from datetime import UTC, date, datetime, timedelta

import pytest

from app.contexts.academy.infrastructure.repositories import TortoiseStudentRepository
from app.contexts.attendance.domain.alerts import alert_delivery_id
from app.contexts.attendance.domain.delivery import RETRY_AFTER, SEND_LEASE, SendOutcome
from app.contexts.attendance.domain.enums import DeliveryKind, DeliveryStatus, HistoryType
from app.contexts.attendance.infrastructure import deliveries
from app.contexts.attendance.infrastructure.deliveries import TortoiseDeliveryStore
from app.contexts.attendance.infrastructure.models import (
    AttendanceDeliveryModel,
    AttendanceHistoryModel,
    AttendanceSettingsModel,
)
from tests.factories.academy import create_cohort, make_student

pytestmark = pytest.mark.integration

DAY = date(2026, 12, 10)
NOW = datetime(2026, 12, 10, 5, 0, tzinfo=UTC)  # 14:00 KST
STORE = TortoiseDeliveryStore()
ALERT = HistoryType.BREAK_OVER_LIMIT  # 휴식마다 하나라 휴식 없이 여러 개 만들 수 있다


@pytest.fixture(autouse=True)
def _alert_types(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(deliveries, "IN_CLASS_ALERT_TYPES", frozenset({ALERT}))


async def _owner(*, alerts: bool = True) -> tuple[uuid.UUID, uuid.UUID]:
    cohort_id = (await create_cohort()).id
    await AttendanceSettingsModel.create(
        cohort_id=cohort_id, slack_alerts_enabled=alerts, delivery_revision=3
    )
    student = make_student(cohort_id=cohort_id)
    await TortoiseStudentRepository().add(student)
    return cohort_id, student.id


async def _history(
    owner: tuple[uuid.UUID, uuid.UUID],
    type_: HistoryType = ALERT,
    *,
    day: date = DAY,
) -> uuid.UUID:
    row = await AttendanceHistoryModel.create(
        cohort_id=owner[0],
        student_id=owner[1],
        attend_date=day,
        type=type_,
        occurred_at=NOW,
    )
    return row.id


async def test_enqueue_nothing_until_alert_types_are_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(deliveries, "IN_CLASS_ALERT_TYPES", frozenset())
    await _history(await _owner())
    assert await STORE.enqueue_alerts(DAY, NOW) == 0


async def test_enqueue_only_alert_types_of_enabled_cohorts_today() -> None:
    owner = await _owner()
    alert = await _history(owner)
    await _history(owner, HistoryType.NO_CHECKOUT)  # 즉시 알리는 유형이 아님
    await _history(owner, HistoryType.ZEP_EXIT)  # 기록 히스토리
    await _history(owner, day=DAY - timedelta(days=1))  # 지난 날
    off = await _owner(alerts=False)
    await _history(off)

    assert await STORE.enqueue_alerts(DAY, NOW) == 1
    assert await STORE.enqueue_alerts(DAY, NOW) == 0  # 이미 있으면 건너뜀
    row = await AttendanceDeliveryModel.get(id=alert_delivery_id(alert))
    assert row.history_id == alert  # type: ignore[attr-defined]
    assert (row.kind, row.status, row.delivery_revision) == (
        DeliveryKind.HISTORY_ALERT,
        DeliveryStatus.PENDING,
        3,
    )
    assert row.transitions == [{"at": NOW.isoformat(), "status": "PENDING"}]


async def test_claim_one_at_a_time_and_finish_sent() -> None:
    owner = await _owner()
    first = await _history(owner)
    await _history(owner)
    await STORE.enqueue_alerts(DAY, NOW)

    job = await STORE.claim_alert(NOW)
    other = await STORE.claim_alert(NOW)
    assert job is not None
    assert other is not None
    assert job.id != other.id
    assert await STORE.claim_alert(NOW) is None
    assert (job.attempts, job.claimed_at) == (1, NOW)

    await STORE.finish_alert(
        job, SendOutcome(DeliveryStatus.SENT), channel_id="C1", ts="1765.1", now=NOW
    )
    row = await AttendanceDeliveryModel.get(id=job.id)
    assert (row.status, row.provider_channel_id, row.provider_message_id) == (
        DeliveryStatus.SENT,
        "C1",
        "1765.1",
    )
    assert row.lease_until is None
    assert [t["status"] for t in row.transitions] == ["PENDING", "SENDING", "SENT"]
    assert first in {job.history_id, other.history_id}


async def test_retry_waits_until_due() -> None:
    owner = await _owner()
    await _history(owner)
    await STORE.enqueue_alerts(DAY, NOW)
    job = await STORE.claim_alert(NOW)
    assert job is not None
    retry = SendOutcome(DeliveryStatus.PENDING, "ratelimited", NOW + RETRY_AFTER)
    await STORE.finish_alert(job, retry, channel_id=None, ts=None, now=NOW)
    assert await STORE.claim_alert(NOW + timedelta(seconds=59)) is None
    again = await STORE.claim_alert(NOW + RETRY_AFTER)
    assert again is not None
    assert again.attempts == 2
    row = await AttendanceDeliveryModel.get(id=job.id)
    assert row.transitions[2] == {
        "at": NOW.isoformat(),
        "status": "PENDING",
        "reason": "ratelimited",
    }


async def test_expired_lease_becomes_uncertain_and_late_sent_still_records() -> None:
    owner = await _owner()
    await _history(owner)
    await STORE.enqueue_alerts(DAY, NOW)
    job = await STORE.claim_alert(NOW)
    assert job is not None
    assert await STORE.expire_leases(NOW + SEND_LEASE) == 0  # 경계: 같으면 아직
    later = NOW + SEND_LEASE + timedelta(seconds=1)
    assert await STORE.expire_leases(later) == 1
    row = await AttendanceDeliveryModel.get(id=job.id)
    assert (row.status, row.error) == (DeliveryStatus.UNCERTAIN, "lease_expired")
    assert await STORE.claim_alert(later) is None  # 자동으로 다시 보내지 않음

    # 늦게라도 보냈다고 알면 SENT로 기록, 실패는 UNCERTAIN 그대로
    await STORE.finish_alert(
        job, SendOutcome(DeliveryStatus.SENT), channel_id="C1", ts="1", now=later
    )
    assert (await AttendanceDeliveryModel.get(id=job.id)).status == DeliveryStatus.SENT


async def test_finish_ignores_other_claim() -> None:
    owner = await _owner()
    await _history(owner)
    await STORE.enqueue_alerts(DAY, NOW)
    job = await STORE.claim_alert(NOW)
    assert job is not None
    stale = job.__class__(
        id=job.id,
        cohort_id=job.cohort_id,
        history_id=job.history_id,
        attempts=job.attempts,
        claimed_at=NOW - timedelta(minutes=5),
    )
    await STORE.finish_alert(
        stale, SendOutcome(DeliveryStatus.FAILED, "x"), channel_id=None, ts=None, now=NOW
    )
    assert (await AttendanceDeliveryModel.get(id=job.id)).status == DeliveryStatus.SENDING


async def _sent(owner: tuple[uuid.UUID, uuid.UUID], ts: str = "1765.1") -> tuple[uuid.UUID, str]:
    history_id = await _history(owner)
    await STORE.enqueue_alerts(DAY, NOW)
    job = await STORE.claim_alert(NOW)
    assert job is not None
    await STORE.finish_alert(job, SendOutcome(DeliveryStatus.SENT), channel_id="C1", ts=ts, now=NOW)
    return history_id, job.id


async def test_update_request_claim_and_finish() -> None:
    owner = await _owner()
    history_id, delivery_id = await _sent(owner)
    assert await STORE.claim_update(NOW) is None  # 예약 전

    await STORE.request_updates([history_id], NOW)
    job = await STORE.claim_update(NOW)
    assert job is not None
    assert (job.id, job.channel_id, job.ts, job.attempts) == (delivery_id, "C1", "1765.1", 1)
    assert await STORE.claim_update(NOW) is None  # 잡은 동안은 다시 잡지 않음

    await STORE.finish_update(job, error=None, retry_at=None)
    row = await AttendanceDeliveryModel.get(id=delivery_id)
    assert row.update_due_at is None
    assert row.update_error is None


async def test_update_failure_retries_and_new_request_wins() -> None:
    owner = await _owner()
    history_id, delivery_id = await _sent(owner)
    await STORE.request_updates([history_id], NOW)
    job = await STORE.claim_update(NOW)
    assert job is not None
    retry_at = NOW + RETRY_AFTER
    await STORE.finish_update(job, error="ratelimited", retry_at=retry_at)
    row = await AttendanceDeliveryModel.get(id=delivery_id)
    assert (row.update_due_at, row.update_error) == (retry_at, "ratelimited")

    again = await STORE.claim_update(retry_at)
    assert again is not None
    assert again.attempts == 2
    # 고치는 사이 새 예약이 오면 결과가 그 예약을 지우지 않는다
    newer = retry_at + timedelta(seconds=1)
    await STORE.request_updates([history_id], newer)
    await STORE.finish_update(again, error=None, retry_at=None)
    row = await AttendanceDeliveryModel.get(id=delivery_id)
    assert (row.update_due_at, row.update_attempts) == (newer, 0)


async def test_console_messages_are_not_updated() -> None:
    owner = await _owner()
    history_id, delivery_id = await _sent(owner, ts="console")
    await STORE.request_updates([history_id], NOW)
    row = await AttendanceDeliveryModel.get(id=delivery_id)
    assert row.update_due_at is None
    assert await STORE.claim_update(NOW) is None
