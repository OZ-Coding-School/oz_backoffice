"""승인된 휴가 날의 출결 알림·DM 끄기 (VA-3c-1, decisions V17)."""

import uuid
from datetime import UTC, date, datetime, timedelta

import pytest

from app.contexts.academy.infrastructure.repositories import TortoiseStudentRepository
from app.contexts.attendance.domain.enums import DeliveryKind, DmKind, HistoryType, SlackAlertKind
from app.contexts.attendance.domain.summaries import summary_delivery_id
from app.contexts.attendance.domain.vacation import VacationDay, VacationRequest, VacationStatus
from app.contexts.attendance.infrastructure.deliveries import TortoiseDeliveryStore
from app.contexts.attendance.infrastructure.models import (
    AttendanceDeliveryModel,
    AttendanceHistoryModel,
    AttendanceSettingsModel,
)
from app.contexts.attendance.infrastructure.vacations import (
    TortoiseApprovedVacationDays,
    TortoiseVacationRequestRepository,
)
from app.shared.ids import new_id
from tests.factories.academy import create_cohort, make_student
from tests.factories.educator import create_user

pytestmark = pytest.mark.integration

DAY = date(2026, 12, 10)
NOW = datetime(2026, 12, 10, 5, 0, tzinfo=UTC)  # 14:00 KST
STORE = TortoiseDeliveryStore()


async def _cohort() -> uuid.UUID:
    cohort_id = (await create_cohort()).id
    await AttendanceSettingsModel.create(
        cohort_id=cohort_id, slack_alerts_enabled=True, student_dm_enabled=True
    )
    return cohort_id


async def _student(cohort_id: uuid.UUID) -> uuid.UUID:
    student = make_student(cohort_id=cohort_id)
    await TortoiseStudentRepository().add(student)
    return student.id


async def _vacation(
    cohort_id: uuid.UUID, student_id: uuid.UUID, day: date, status: VacationStatus
) -> None:
    user = await create_user()
    await TortoiseVacationRequestRepository().add(
        VacationRequest(
            id=new_id(),
            cohort_id=cohort_id,
            student_id=student_id,
            applicant_id=user.id,
            status=status,
            start_date=day,
            end_date=day,
            reason="병원",
            signature_image_key="vacations/sig.png",
            days=[VacationDay(day=day)],
            decided_at=None if status is VacationStatus.PENDING else NOW,
            decided_by=None if status is VacationStatus.PENDING else user.id,
        )
    )


async def _history(
    cohort_id: uuid.UUID, student_id: uuid.UUID, type_: HistoryType, day: date = DAY
) -> uuid.UUID:
    row = await AttendanceHistoryModel.create(
        cohort_id=cohort_id, student_id=student_id, attend_date=day, type=type_, occurred_at=NOW
    )
    return row.id


async def _students(kind: DeliveryKind) -> set[uuid.UUID]:
    """큐에 든 알림의 수강생 (Slack 알림은 히스토리의 수강생)."""
    found: set[uuid.UUID] = set()
    for row in await AttendanceDeliveryModel.filter(kind=kind):
        history_id = row.history_id  # type: ignore[attr-defined]
        student_id = row.student_id  # type: ignore[attr-defined]
        if student_id is None:
            student_id = (await AttendanceHistoryModel.get(id=history_id)).student_id  # type: ignore[attr-defined]
        found.add(student_id)
    return found


async def test_alerts_and_dms_skip_only_approved_vacation_days() -> None:
    cohort_id = await _cohort()
    away = await _student(cohort_id)  # 그날 승인된 휴가
    pending = await _student(cohort_id)  # 승인 대기 휴가 → 알림은 그대로
    other_day = await _student(cohort_id)  # 다른 날 휴가
    await _vacation(cohort_id, away, DAY, VacationStatus.APPROVED)
    await _vacation(cohort_id, pending, DAY, VacationStatus.PENDING)
    await _vacation(cohort_id, other_day, DAY + timedelta(days=1), VacationStatus.APPROVED)
    for sid in (away, pending, other_day):
        await _history(cohort_id, sid, HistoryType.BREAK_OVER_LIMIT)

    assert await STORE.enqueue_alerts(DAY, NOW) == 2
    assert await STORE.enqueue_dms(DAY, NOW) == 2
    assert await _students(DeliveryKind.HISTORY_ALERT) == {pending, other_day}
    assert await _students(DeliveryKind.STUDENT_DM) == {pending, other_day}


async def test_entry_check_dms_skip_approved_vacation_day() -> None:
    cohort_id = await _cohort()
    away = await _student(cohort_id)
    here = await _student(cohort_id)
    await _vacation(cohort_id, away, DAY, VacationStatus.APPROVED)
    found = {away: DmKind.QR_MISSING, here: DmKind.QR_MISSING}
    assert await STORE.enqueue_entry_dms(cohort_id, DAY, found, at=NOW, now=NOW) == 1
    assert await STORE.entry_dm_students(cohort_id, DAY, DmKind.QR_MISSING) == {here}


async def test_no_checkout_skips_approved_vacation_day() -> None:
    cohort_id = await _cohort()
    away = await _student(cohort_id)
    here = await _student(cohort_id)
    await _vacation(cohort_id, away, DAY, VacationStatus.APPROVED)
    await _history(cohort_id, away, HistoryType.NO_CHECKOUT)
    kept = await _history(cohort_id, here, HistoryType.NO_CHECKOUT)
    args = {"due_at": NOW, "until": NOW + timedelta(minutes=30), "now": NOW}

    assert await STORE.enqueue_no_checkout(cohort_id, DAY, **args) == 1
    assert await _students(DeliveryKind.STUDENT_DM) == {here}
    share = await AttendanceDeliveryModel.get(
        id=summary_delivery_id(SlackAlertKind.NO_CHECKOUT_SHARE, cohort_id, DAY)
    )
    assert share.message["history_ids"] == [str(kept)]


async def test_no_checkout_share_not_made_when_everyone_is_on_vacation() -> None:
    cohort_id = await _cohort()
    away = await _student(cohort_id)
    await _vacation(cohort_id, away, DAY, VacationStatus.APPROVED)
    await _history(cohort_id, away, HistoryType.NO_CHECKOUT)
    args = {"due_at": NOW, "until": NOW + timedelta(minutes=30), "now": NOW}
    assert await STORE.enqueue_no_checkout(cohort_id, DAY, **args) == 0
    assert await AttendanceDeliveryModel.all().count() == 0


async def test_approved_vacation_days_lookup() -> None:
    cohort_id = await _cohort()
    away = await _student(cohort_id)
    pending = await _student(cohort_id)
    here = await _student(cohort_id)
    await _vacation(cohort_id, away, DAY, VacationStatus.APPROVED)
    await _vacation(cohort_id, pending, DAY, VacationStatus.PENDING)
    days = TortoiseApprovedVacationDays()
    assert await days.on_vacation([away, pending, here], DAY) == {away}
    assert await days.on_vacation([away], DAY + timedelta(days=1)) == set()
    assert await days.on_vacation([], DAY) == set()


async def test_approved_vacation_lookup() -> None:
    """수강생별 승인된 휴가 날과 한 수강생의 승인 신청 목록 (VA-3c-2, V18)."""
    from tests.factories.vacation import create_vacation

    cohort_id = await _cohort()
    other_cohort = await _cohort()
    kim, lee = await _student(cohort_id), await _student(cohort_id)
    first = await create_vacation(cohort_id, kim, [DAY, DAY + timedelta(days=1)])
    later = await create_vacation(cohort_id, kim, [DAY + timedelta(days=7)], reason=None)
    await create_vacation(cohort_id, lee, [DAY], status=VacationStatus.PENDING)
    await create_vacation(other_cohort, await _student(other_cohort), [DAY])
    # 승인 뒤 취소한 날은 빠진다
    repo = TortoiseVacationRequestRepository()
    loaded = await repo.get(first.id)
    assert loaded is not None
    cancellation = loaded.cancel_days(
        [DAY + timedelta(days=1)], by=first.applicant_id, now=NOW, today=DAY
    )
    await repo.save_cancellation(loaded, cancellation)

    lookup = TortoiseApprovedVacationDays()
    assert await lookup.by_student(cohort_id) == {kim: frozenset({DAY, DAY + timedelta(days=7)})}
    found = await lookup.of_student(cohort_id, kim)
    assert [(v.request_id, v.days) for v in found] == [
        (first.id, (DAY,)),
        (later.id, (DAY + timedelta(days=7),)),
    ]
    assert (found[0].reason, found[0].decided_by) == ("병원 진료", first.decided_by)
    assert found[0].decided_at is not None
    assert found[1].reason is None
    assert await lookup.of_student(cohort_id, lee) == []
