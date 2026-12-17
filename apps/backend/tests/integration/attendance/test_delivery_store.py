"""발송 큐 저장소 (AT-13a, decisions T21·T58)."""

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from tortoise import connections
from tortoise.exceptions import IntegrityError

from app.contexts.academy.infrastructure.repositories import TortoiseStudentRepository
from app.contexts.attendance.domain.alerts import alert_delivery_id
from app.contexts.attendance.domain.delivery import RETRY_AFTER, SEND_LEASE, SendOutcome
from app.contexts.attendance.domain.enums import (
    CheckStatus,
    DeliveryKind,
    DeliveryStatus,
    DmKind,
    HistoryType,
)
from app.contexts.attendance.domain.student_dm import DmTrigger
from app.contexts.attendance.domain.summary import summary_delivery_id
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
    type_: HistoryType = HistoryType.EXIT_OVER_LIMIT,
    *,
    day: date = DAY,
    needs_check: bool = True,
) -> uuid.UUID:
    values: dict[str, Any] = {"needs_check": needs_check}
    if needs_check:
        values["check_status"] = CheckStatus.PENDING
    row = await AttendanceHistoryModel.create(
        cohort_id=owner[0],
        student_id=owner[1],
        attend_date=day,
        type=type_,
        occurred_at=NOW,
        **values,
    )
    return row.id


async def test_enqueue_only_in_class_checks_of_enabled_cohorts_today() -> None:
    owner = await _owner()
    alert = await _history(owner)
    await _history(owner, HistoryType.NO_CHECKOUT)  # 하루 마감 항목은 아침 요약
    await _history(owner, HistoryType.EXIT, needs_check=False)  # 참고 히스토리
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


async def test_enqueue_and_claim_summary() -> None:
    cohort_id, _ = await _owner()
    no_settings = (await create_cohort()).id
    yesterday = DAY - timedelta(days=1)
    targets = [(cohort_id, yesterday), (no_settings, yesterday)]

    assert await STORE.enqueue_summaries(targets, NOW) == 1  # 설정이 없는 기수는 건너뜀
    assert await STORE.enqueue_summaries(targets, NOW) == 0  # 이미 있으면 건너뜀
    assert await STORE.enqueue_summaries([], NOW) == 0
    row = await AttendanceDeliveryModel.get(id=summary_delivery_id(cohort_id, yesterday))
    assert (row.kind, row.status, row.message) == (
        DeliveryKind.DAILY_SUMMARY,
        DeliveryStatus.PENDING,
        {"date": "2026-12-09"},
    )
    assert row.history_id is None  # type: ignore[attr-defined]

    assert await STORE.claim_alert(NOW) is None  # 즉시 알림 잡기는 요약을 잡지 않는다
    job = await STORE.claim_summary(NOW)
    assert job is not None
    assert (job.cohort_id, job.day, job.attempts, job.claimed_at) == (
        cohort_id,
        yesterday,
        1,
        NOW,
    )
    assert await STORE.claim_summary(NOW) is None
    await STORE.finish_alert(
        job, SendOutcome(DeliveryStatus.SENT), channel_id="C1", ts="1.2", now=NOW
    )
    row = await AttendanceDeliveryModel.get(id=job.id)
    assert (row.status, row.provider_channel_id, row.provider_message_id) == (
        DeliveryStatus.SENT,
        "C1",
        "1.2",
    )


# ---------------------------------------------------------------- 수강생 DM (AT-13c-2a)
async def test_enqueue_and_claim_student_dms() -> None:
    owner = await _owner()
    history = await _history(owner, HistoryType.ZEP_LATE_ENTRY)
    brk = uuid.uuid4()
    later = NOW + timedelta(minutes=5)
    triggers = [
        DmTrigger(DmKind.LATE_ENTRY, NOW, history_id=history),
        DmTrigger(DmKind.BREAK_RETURN, NOW, break_id=brk),
        DmTrigger(DmKind.NO_ENTRY, NOW, student_id=owner[1], expires_at=later),
    ]
    assert await STORE.enqueue_dms(*owner, triggers, revision=3, now=NOW) == 3
    assert await STORE.enqueue_dms(*owner, triggers, revision=3, now=NOW) == 0  # 같은 근거는 한 번

    row = await AttendanceDeliveryModel.get(id=triggers[0].delivery_id)
    assert (row.kind, row.channel, row.status, row.delivery_revision) == (
        DeliveryKind.STUDENT_DM,
        "DISCORD",
        DeliveryStatus.PENDING,
        3,
    )
    assert (row.history_id, row.student_id) == (history, owner[1])  # type: ignore[attr-defined]

    jobs = [await STORE.claim_dm(NOW) for _ in range(3)]
    assert await STORE.claim_dm(NOW) is None
    assert await STORE.claim_alert(NOW) is None  # 즉시 알림과 섞이지 않음
    by_kind = {j.kind: j for j in jobs if j is not None}
    assert set(by_kind) == {DmKind.LATE_ENTRY, DmKind.BREAK_RETURN, DmKind.NO_ENTRY}
    late = by_kind[DmKind.LATE_ENTRY]
    assert (late.history_id, late.student_id, late.at, late.attempts) == (
        history,
        owner[1],
        NOW,
        1,
    )
    assert by_kind[DmKind.BREAK_RETURN].break_id == brk
    assert by_kind[DmKind.NO_ENTRY].expires_at == later

    await STORE.finish_alert(
        late, SendOutcome(DeliveryStatus.SENT), channel_id=None, ts=None, now=NOW
    )
    done = await AttendanceDeliveryModel.get(id=late.id)
    assert done.status is DeliveryStatus.SENT
    assert [t["status"] for t in done.transitions] == ["PENDING", "SENDING", "SENT"]


async def test_student_dm_requires_student_and_discord() -> None:
    owner = await _owner()
    db = connections.get("default")
    base = """
        INSERT INTO attendance_deliveries
            (id, cohort_id, kind, channel, student_id, delivery_revision, message, status,
             due_at, attempts, transitions, update_attempts, manual_retries, created_at)
        VALUES ($1, $2, $3, $4, $5, 0, '{}'::jsonb, 'PENDING', now(), 0, '[]'::jsonb, 0, 0, now())
    """
    for kind, channel, student in [
        ("STUDENT_DM", "DISCORD", None),  # 수강생 없음
        ("STUDENT_DM", "SLACK", owner[1]),  # Slack으로는 안 됨
        ("DAILY_SUMMARY", "SLACK", owner[1]),  # 다른 종류는 수강생을 두지 않음
    ]:
        with pytest.raises(IntegrityError):
            await db.execute_query(base, [uuid.uuid4().hex, owner[0], kind, channel, student])


async def test_record_and_find_predicted_dms() -> None:
    owner = await _owner()
    late = await _history(owner, HistoryType.ZEP_LATE_ENTRY)
    mid = await _history(owner, HistoryType.MID_EXIT, needs_check=False)
    triggers = [
        DmTrigger(DmKind.LATE_ENTRY, NOW, history_id=late),
        DmTrigger(DmKind.MID_EXIT, NOW, history_id=mid),
        DmTrigger(
            DmKind.WARNING_CANCELED, NOW, history_id=late, values=(("외출 예정 취소 안내", ""),)
        ),
    ]
    await STORE.enqueue_dms(*owner, triggers, revision=0, now=NOW)
    jobs = {j.kind: j for j in [await STORE.claim_dm(NOW) for _ in range(3)] if j is not None}
    assert jobs[DmKind.WARNING_CANCELED].values == (("외출 예정 취소 안내", ""),)
    for job, template, predicted in [
        (jobs[DmKind.LATE_ENTRY], "LATE_ENTRY", "지각"),
        (jobs[DmKind.MID_EXIT], "MID_EXIT", None),
    ]:
        await STORE.record_dm(job.id, template, predicted)
        await STORE.finish_alert(
            job, SendOutcome(DeliveryStatus.SENT), channel_id=None, ts=None, now=NOW
        )
    await STORE.record_dm(jobs[DmKind.WARNING_CANCELED].id, "WARNING_CANCELED", None)

    assert await STORE.predicted_dms([late, mid]) == {late: "지각"}
    row = await AttendanceDeliveryModel.get(id=jobs[DmKind.LATE_ENTRY].id)
    assert (row.message["template"], row.message["kind"]) == ("LATE_ENTRY", "LATE_ENTRY")
    assert await STORE.predicted_dms([]) == {}
