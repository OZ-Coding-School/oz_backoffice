"""발송 큐 저장소 (AT-13a·재설계 R-3a, decisions T21·T58·T86·T87)."""

import hashlib
import uuid
from datetime import UTC, date, datetime, timedelta

import pytest
from tortoise.exceptions import IntegrityError

from app.contexts.academy.infrastructure.repositories import TortoiseStudentRepository
from app.contexts.attendance.domain.alerts import alert_delivery_id
from app.contexts.attendance.domain.delivery import (
    RETRY_AFTER,
    SEND_LEASE,
    SendOutcome,
    entry_dm_id,
)
from app.contexts.attendance.domain.enums import (
    BreakEndReason,
    BreakKind,
    DeliveryChannel,
    DeliveryKind,
    DeliveryStatus,
    DmKind,
    HistoryType,
    SlackAlertKind,
)
from app.contexts.attendance.domain.history_record import SlackContent
from app.contexts.attendance.domain.summaries import summary_delivery_id
from app.contexts.attendance.infrastructure.deliveries import TortoiseDeliveryStore
from app.contexts.attendance.infrastructure.models import (
    AttendanceBreakModel,
    AttendanceDeliveryModel,
    AttendanceHistoryModel,
    AttendanceSettingsModel,
)
from tests.factories.academy import create_cohort, make_student

pytestmark = pytest.mark.integration

DAY = date(2026, 12, 10)
NOW = datetime(2026, 12, 10, 5, 0, tzinfo=UTC)  # 14:00 KST
STORE = TortoiseDeliveryStore()
ALERT = HistoryType.BREAK_OVER_LIMIT  # 휴식 없이도 여러 개 만들 수 있다


async def _owner(
    *,
    alerts: bool = True,
    dms: bool = True,
    alerts_off: tuple[str, ...] = (),
    dms_off: tuple[str, ...] = (),
) -> tuple[uuid.UUID, uuid.UUID]:
    cohort_id = (await create_cohort()).id
    await AttendanceSettingsModel.create(
        cohort_id=cohort_id,
        slack_alerts_enabled=alerts,
        student_dm_enabled=dms,
        slack_alert_kinds_off=list(alerts_off),
        dm_kinds_off=list(dms_off),
        delivery_revision=3,
    )
    student = make_student(cohort_id=cohort_id)
    await TortoiseStudentRepository().add(student)
    return cohort_id, student.id


async def _history(
    owner: tuple[uuid.UUID, uuid.UUID],
    type_: HistoryType = ALERT,
    *,
    day: date = DAY,
    break_id: uuid.UUID | None = None,
) -> uuid.UUID:
    row = await AttendanceHistoryModel.create(
        cohort_id=owner[0],
        student_id=owner[1],
        attend_date=day,
        type=type_,
        occurred_at=NOW,
        attendance_break_id=break_id,
    )
    return row.id


async def _break_end(
    owner: tuple[uuid.UUID, uuid.UUID], *, overflow: int, reason: BreakEndReason
) -> uuid.UUID:
    earlier = await AttendanceBreakModel.filter(student_id=owner[1]).count()
    start = NOW - timedelta(hours=earlier + 1)
    row = await AttendanceBreakModel.create(
        cohort_id=owner[0],
        student_id=owner[1],
        attend_date=DAY,
        kind=BreakKind.CAMERA_OFF,
        started_at=start,
        ended_at=start + timedelta(minutes=30),
        end_reason=reason,
        minutes=30,
        overflow_minutes=overflow,
    )
    return await _history(owner, HistoryType.BREAK_END, break_id=row.id)


async def _notices(kind: DeliveryKind) -> dict[uuid.UUID, str]:
    rows = await AttendanceDeliveryModel.filter(kind=kind)
    return {r.history_id: r.message["notice"] for r in rows}  # type: ignore[attr-defined]


async def test_enqueue_alert_kinds_of_enabled_cohorts_today() -> None:
    owner = await _owner()
    over = await _history(owner)
    daily = await _history(owner, HistoryType.DAILY_BREAK_OVER)
    absence = await _history(owner, HistoryType.ABSENCE_TARGET)
    overflow = await _break_end(owner, overflow=5, reason=BreakEndReason.RETURNED)
    class_end = await _break_end(owner, overflow=5, reason=BreakEndReason.CLASS_END)
    await _break_end(owner, overflow=0, reason=BreakEndReason.RETURNED)  # 불참 없음
    await _break_end(owner, overflow=5, reason=BreakEndReason.EXCLUDED)  # 감시 제외
    await _history(owner, HistoryType.ZEP_ENTERED)  # 기록 히스토리
    await _history(owner, day=DAY - timedelta(days=1))  # 지난 날
    off = await _owner(alerts=False)
    await _history(off)

    assert await STORE.enqueue_alerts(DAY, NOW) == 5
    assert await STORE.enqueue_alerts(DAY, NOW) == 0  # 이미 있으면 건너뜀
    assert await _notices(DeliveryKind.HISTORY_ALERT) == {
        over: "BREAK_OVER_LIMIT",
        daily: "DAILY_BREAK_OVER",
        absence: "ABSENCE_TARGET",
        overflow: "NON_PARTICIPATION",
        class_end: "NON_PARTICIPATION",
    }
    row = await AttendanceDeliveryModel.get(id=alert_delivery_id(over))
    assert (row.kind, row.status, row.delivery_revision, row.student_id) == (  # type: ignore[attr-defined]
        DeliveryKind.HISTORY_ALERT,
        DeliveryStatus.PENDING,
        3,
        None,
    )
    assert row.transitions == [{"at": NOW.isoformat(), "status": "PENDING"}]


async def test_enqueue_skips_switched_off_alert_kinds() -> None:
    owner = await _owner(alerts_off=("BREAK_OVER_LIMIT", "NON_PARTICIPATION"))
    await _history(owner)
    await _break_end(owner, overflow=5, reason=BreakEndReason.RETURNED)
    daily = await _history(owner, HistoryType.DAILY_BREAK_OVER)
    assert await STORE.enqueue_alerts(DAY, NOW) == 1
    assert list(await _notices(DeliveryKind.HISTORY_ALERT)) == [daily]


async def test_enqueue_dm_kinds_with_student() -> None:
    owner = await _owner(alerts=False, dms_off=("BREAK_OVERUSE",))
    over = await _history(owner)
    remaining = await _break_end(owner, overflow=0, reason=BreakEndReason.CLASS_END)
    await _break_end(owner, overflow=5, reason=BreakEndReason.RETURNED)  # 꺼진 종류
    await _break_end(owner, overflow=0, reason=BreakEndReason.EXCLUDED)
    await _history(owner, HistoryType.NO_CHECKOUT)  # R-4
    await _history(await _owner(alerts=False, dms=False))

    assert await STORE.enqueue_dms(DAY, NOW) == 2
    assert await STORE.enqueue_dms(DAY, NOW) == 0
    assert await STORE.enqueue_alerts(DAY, NOW) == 0  # Slack은 꺼져 있다
    assert await _notices(DeliveryKind.STUDENT_DM) == {
        over: "BREAK_OVER_LIMIT",
        remaining: "BREAK_REMAINING",
    }
    key = f"STUDENT_DM:{over}:DISCORD"
    row = await AttendanceDeliveryModel.get(id=hashlib.sha256(key.encode()).hexdigest())
    assert row.student_id == owner[1]  # type: ignore[attr-defined]
    assert row.channel.value == "DISCORD"


async def _over_limit(owner: tuple[uuid.UUID, uuid.UUID], decision: str) -> uuid.UUID:
    earlier = await AttendanceBreakModel.filter(student_id=owner[1]).count()
    start = NOW - timedelta(hours=earlier + 1)
    row = await AttendanceBreakModel.create(
        cohort_id=owner[0],
        student_id=owner[1],
        attend_date=DAY,
        kind=BreakKind.CAMERA_OFF,
        started_at=start,
        ended_at=start + timedelta(minutes=30),
        end_reason=BreakEndReason.RETURNED,
        minutes=30,
        over_limit_at=start + timedelta(minutes=15),
        warning_decision=decision,
        decided_at=None if decision == "PENDING" else start + timedelta(minutes=40),
    )
    return await _history(owner, HistoryType.BREAK_OVER_LIMIT, break_id=row.id)


async def test_warned_over_limit_gets_warning_confirmed_dm() -> None:
    owner = await _owner(alerts=False)
    warned = await _over_limit(owner, "WARNED")
    pending = await _over_limit(owner, "PENDING")
    # 그달 두 번째 경고부터 외출 처리 대상 (T94): 그날 처음 것의 1회 초과 히스토리에 붙인다
    outing = await _over_limit(owner, "WARNED")
    third = await _over_limit(owner, "WARNED")

    assert await STORE.enqueue_dms(DAY, NOW) == 8
    assert await STORE.enqueue_dms(DAY, NOW) == 0
    rows = await AttendanceDeliveryModel.filter(kind=DeliveryKind.STUDENT_DM)
    notices = sorted((str(r.history_id), r.message["notice"]) for r in rows)  # type: ignore[attr-defined]
    expected = [
        (warned, "BREAK_OVER_LIMIT"),
        (warned, "WARNING_CONFIRMED"),
        (pending, "BREAK_OVER_LIMIT"),
        (outing, "BREAK_OVER_LIMIT"),
        (outing, "WARNING_CONFIRMED"),
        (outing, "OUTING_TARGET"),
        (third, "BREAK_OVER_LIMIT"),
        (third, "WARNING_CONFIRMED"),
    ]
    assert notices == sorted((str(h), n) for h, n in expected)
    key = f"STUDENT_DM:{outing}:DISCORD:OUTING_TARGET"
    assert await AttendanceDeliveryModel.exists(id=hashlib.sha256(key.encode()).hexdigest())
    key = f"STUDENT_DM:{warned}:DISCORD:WARNING_CONFIRMED"
    assert await AttendanceDeliveryModel.exists(id=hashlib.sha256(key.encode()).hexdigest())
    claimed: dict[uuid.UUID, set[str | None]] = {}
    while (job := await STORE.claim_dm(NOW)) is not None:
        assert job.history_id is not None
        claimed.setdefault(job.history_id, set()).add(job.notice)
    assert claimed[warned] == {"BREAK_OVER_LIMIT", "WARNING_CONFIRMED"}


async def test_warning_dms_follow_switches() -> None:
    owner = await _owner(alerts=False, dms_off=("WARNING_CONFIRMED", "OUTING_TARGET"))
    warned = await _over_limit(owner, "WARNED")
    second = await _over_limit(owner, "WARNED")
    assert await STORE.enqueue_dms(DAY, NOW) == 2
    assert await _notices(DeliveryKind.STUDENT_DM) == {
        warned: "BREAK_OVER_LIMIT",
        second: "BREAK_OVER_LIMIT",
    }


async def test_entry_check_dms_without_history() -> None:
    owner = await _owner(alerts=False, dms_off=("CAMERA_OFF",))
    other = make_student(cohort_id=owner[0])
    await TortoiseStudentRepository().add(other)
    off = await _owner(dms=False)
    at = NOW - timedelta(hours=4)
    found = {owner[1]: DmKind.QR_MISSING, other.id: DmKind.CAMERA_OFF}  # 꺼진 종류
    assert await STORE.enqueue_entry_dms(owner[0], DAY, found, at=at, now=NOW) == 1
    assert await STORE.enqueue_entry_dms(owner[0], DAY, found, at=at, now=NOW) == 0
    assert (
        await STORE.enqueue_entry_dms(off[0], DAY, {off[1]: DmKind.QR_MISSING}, at=at, now=NOW) == 0
    )

    row = await AttendanceDeliveryModel.get(id=entry_dm_id(DmKind.QR_MISSING, owner[1], DAY))
    assert (row.history_id, row.student_id, row.kind) == (  # type: ignore[attr-defined]
        None,
        owner[1],
        DeliveryKind.STUDENT_DM,
    )
    assert row.message["notice"] == "QR_MISSING"
    assert await STORE.entry_dm_students(owner[0], DAY, DmKind.QR_MISSING) == {owner[1]}
    assert await STORE.entry_dm_students(owner[0], DAY, DmKind.ZEP_ABSENT) == set()
    assert (
        await STORE.entry_dm_students(owner[0], DAY + timedelta(days=1), DmKind.QR_MISSING) == set()
    )

    job = await STORE.claim_dm(NOW)
    assert job is not None
    assert (job.history_id, job.notice, job.day, job.at) == (None, "QR_MISSING", DAY, at)


async def test_alert_and_dm_of_same_history_are_separate() -> None:
    owner = await _owner()
    history_id = await _history(owner)
    assert await STORE.enqueue_alerts(DAY, NOW) == 1
    assert await STORE.enqueue_dms(DAY, NOW) == 1
    assert await AttendanceDeliveryModel.filter(history_id=history_id).count() == 2


async def test_claim_dm_and_record_content() -> None:
    owner = await _owner(alerts=False)
    history_id = await _history(owner)
    await STORE.enqueue_dms(DAY, NOW)
    assert await STORE.claim_alert(NOW) is None  # 알림과 따로 잡는다
    job = await STORE.claim_dm(NOW)
    assert job is not None
    assert (job.history_id, job.student_id, job.attempts) == (history_id, owner[1], 1)
    assert await STORE.claim_dm(NOW) is None
    await STORE.record_dm(job, "본문")
    await STORE.finish_alert(
        job, SendOutcome(DeliveryStatus.SENT), channel_id=None, ts=None, now=NOW
    )
    row = await AttendanceDeliveryModel.get(id=job.id)
    assert row.status == DeliveryStatus.SENT
    assert row.message == {"notice": "BREAK_OVER_LIMIT", "content": "본문"}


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

    sent = SlackContent(
        text="알림", blocks=[{"type": "section"}], color="#F59E0B", mention_names={"U1": "조교"}
    )
    await STORE.finish_alert(
        job, SendOutcome(DeliveryStatus.SENT), channel_id="C1", ts="1765.1", now=NOW, content=sent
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
    # 보낸 메시지는 `message.slack`에, 원래 칸은 그대로 (T96)
    assert row.message["notice"]
    assert row.message["slack"] == {
        "text": "알림",
        "blocks": [{"type": "section"}],
        "color": "#F59E0B",
        "mention_names": {"U1": "조교"},
    }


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

    redrawn = SlackContent(text="처리됨", blocks=[], color="#22C55E", mention_names={})
    await STORE.finish_update(job, error=None, retry_at=None, content=redrawn)
    row = await AttendanceDeliveryModel.get(id=delivery_id)
    assert row.update_due_at is None
    assert row.update_error is None
    assert row.message["slack"]["text"] == "처리됨"  # 고친 메시지로 바뀐다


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


# -------------------------------------------- 기수 × 날짜 요약·미퇴실 DM (R-4, T89)

DUE = NOW + timedelta(hours=5)  # 19:00 KST
UNTIL = DUE + timedelta(minutes=30)


async def test_enqueue_end_summary_once_per_cohort_day() -> None:
    owner = await _owner()
    off = await _owner(alerts=False)
    kind_off = await _owner(alerts_off=("END_SUMMARY",))
    args = {"due_at": DUE, "until": UNTIL, "now": NOW}
    assert await STORE.enqueue_end_summary(owner[0], DAY, **args) is True
    assert await STORE.enqueue_end_summary(owner[0], DAY, **args) is False  # 이미 있음
    assert await STORE.enqueue_end_summary(off[0], DAY, **args) is False
    assert await STORE.enqueue_end_summary(kind_off[0], DAY, **args) is False
    row = await AttendanceDeliveryModel.get(
        id=summary_delivery_id(SlackAlertKind.END_SUMMARY, owner[0], DAY)
    )
    assert (row.kind, row.channel, row.status, row.history_id) == (  # type: ignore[attr-defined]
        DeliveryKind.DAILY_SUMMARY,
        DeliveryChannel.SLACK,
        DeliveryStatus.PENDING,
        None,
    )
    assert row.message == {"notice": "END_SUMMARY", "day": "2026-12-10", "until": UNTIL.isoformat()}

    assert await STORE.claim_summary(NOW) is None  # 보낼 때가 아직 아님
    job = await STORE.claim_summary(DUE)
    assert job is not None
    assert (job.cohort_id, job.notice, job.day, job.until, job.history_ids) == (
        owner[0],
        "END_SUMMARY",
        DAY,
        UNTIL,
        (),
    )
    assert await STORE.claim_alert(DUE) is None  # 즉시 알림과 따로 잡는다
    assert await STORE.claim_dm(DUE) is None


async def test_enqueue_no_checkout_dms_and_share() -> None:
    owner = await _owner()
    first = await _history(owner, HistoryType.NO_CHECKOUT)
    await _history(owner, HistoryType.READY)
    await _history(owner, HistoryType.NO_CHECKOUT, day=DAY - timedelta(days=1))  # 다른 날
    args = {"due_at": DUE, "until": UNTIL, "now": NOW}
    assert await STORE.enqueue_no_checkout(owner[0], DAY, **args) == 1
    assert await STORE.enqueue_no_checkout(owner[0], DAY, **args) == 0  # 히스토리마다 한 번

    dm = await AttendanceDeliveryModel.get(kind=DeliveryKind.STUDENT_DM, history_id=first)
    assert dm.message == {"notice": "NO_CHECKOUT", "until": UNTIL.isoformat()}
    assert dm.due_at == DUE
    share_id = summary_delivery_id(SlackAlertKind.NO_CHECKOUT_SHARE, owner[0], DAY)
    share = await AttendanceDeliveryModel.get(id=share_id)
    assert share.message["history_ids"] == [str(first)]

    # 아직 보내지 않은 공유는 지금 미퇴실 전부로 고친다
    other = make_student(cohort_id=owner[0])
    await TortoiseStudentRepository().add(other)
    second = await _history((owner[0], other.id), HistoryType.NO_CHECKOUT)
    assert await STORE.enqueue_no_checkout(owner[0], DAY, **args) == 1
    share = await AttendanceDeliveryModel.get(id=share_id)
    assert sorted(share.message["history_ids"]) == sorted([str(first), str(second)])

    dm_job = await STORE.claim_dm(DUE)
    assert dm_job is not None
    assert (dm_job.notice, dm_job.until) == ("NO_CHECKOUT", UNTIL)
    job = await STORE.claim_summary(DUE)
    assert job is not None
    assert set(job.history_ids) == {first, second}

    # 보내는 중(PENDING 아님)이면 공유 대상은 그대로
    third_student = make_student(cohort_id=owner[0])
    await TortoiseStudentRepository().add(third_student)
    await _history((owner[0], third_student.id), HistoryType.NO_CHECKOUT)
    await STORE.enqueue_no_checkout(owner[0], DAY, **args)
    share = await AttendanceDeliveryModel.get(id=share_id)
    assert len(share.message["history_ids"]) == 2


async def test_enqueue_no_checkout_follows_switches() -> None:
    args = {"due_at": DUE, "until": UNTIL, "now": NOW}
    dm_off = await _owner(dms_off=("NO_CHECKOUT",))
    await _history(dm_off, HistoryType.NO_CHECKOUT)
    assert await STORE.enqueue_no_checkout(dm_off[0], DAY, **args) == 0
    assert await AttendanceDeliveryModel.filter(kind=DeliveryKind.DAILY_SUMMARY).count() == 1

    share_off = await _owner(alerts_off=("NO_CHECKOUT_SHARE",), dms=False)
    await _history(share_off, HistoryType.NO_CHECKOUT)
    assert await STORE.enqueue_no_checkout(share_off[0], DAY, **args) == 0
    assert await AttendanceDeliveryModel.filter(kind=DeliveryKind.DAILY_SUMMARY).count() == 1


async def test_summary_delivery_needs_slack_without_history() -> None:
    owner = await _owner()
    history_id = await _history(owner)
    with pytest.raises(IntegrityError):
        await AttendanceDeliveryModel.create(
            id="x" * 64,
            cohort_id=owner[0],
            kind=DeliveryKind.DAILY_SUMMARY,
            channel=DeliveryChannel.SLACK,
            history_id=history_id,
            delivery_revision=1,
            message={},
            due_at=NOW,
        )
