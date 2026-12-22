"""ZEP 기록 저장소 (AT-10c·AT-11·R-2, T53~T55·T84): 현재 상태·휴식 upsert, 히스토리 한 번,
그날 기록 읽기, 일자 휴식 누계, 채널로 설정 찾기, 감시 제외 시 현재 상태 삭제,
하루 마감 히스토리."""

import dataclasses
import uuid
from datetime import UTC, date, datetime, timedelta

import pytest

from app.contexts.academy.domain.entities import Student
from app.contexts.academy.infrastructure.repositories import TortoiseStudentRepository
from app.contexts.attendance.domain.enums import (
    BreakEndReason,
    BreakKind,
    HistoryType,
    WarningDecision,
)
from app.contexts.attendance.domain.schedule import DaySchedule
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.attendance.domain.state import (
    BreakCalc,
    DayRecord,
    DayTotals,
    HistoryDraft,
    IntervalRow,
    Presence,
    SlackRef,
)
from app.contexts.attendance.infrastructure.models import (
    AttendanceBreakModel,
    AttendanceDayModel,
    AttendanceHistoryModel,
    AttendancePresenceModel,
)
from app.contexts.attendance.infrastructure.repositories import (
    TortoiseAttendanceSettingsRepository,
    TortoiseDayHistoryStore,
    TortoiseHistoryStore,
    TortoiseZepRecordStore,
)
from tests.factories.academy import create_cohort, make_student

pytestmark = pytest.mark.integration

DAY = date(2026, 12, 14)
T0 = datetime(2026, 12, 14, 2, 0, tzinfo=UTC)  # 11:00 KST
REF = SlackRef("1.1", "꺼짐")
SCHEDULE = DaySchedule.of(AttendanceSettings(cohort_id=uuid.uuid4()), DAY)  # 10:00~18:50


def camera_off(
    *,
    started_at: datetime = T0,
    ended_at: datetime | None = None,
    minutes: int = 1,
    **changes: object,
) -> IntervalRow:
    row = IntervalRow(
        id=uuid.uuid4(),
        kind=BreakKind.CAMERA_OFF,
        started_at=started_at,
        start=REF,
        ended_at=ended_at,
        end=SlackRef("2.2", "켜짐") if ended_at else None,
        end_reason=BreakEndReason.RETURNED if ended_at else None,
        minutes=minutes,
    )
    return dataclasses.replace(row, **changes)  # type: ignore[arg-type]  # 테스트용 키워드


def presence(**changes: object) -> Presence:
    base = Presence(
        online=True,
        online_at=T0 - timedelta(hours=2),
        online_message=SlackRef("0.1", "입장"),
        camera_on=False,
        camera_at=T0,
        camera_message=REF,
        ready_at=T0 - timedelta(hours=1),
        last_event_at=T0,
    )
    return dataclasses.replace(base, **changes)  # type: ignore[arg-type]  # 테스트용 키워드


async def _student() -> Student:
    cohort = await create_cohort()
    student = make_student(cohort_id=cohort.id)
    await TortoiseStudentRepository().add(student)
    return student


async def _save(
    student: Student,
    day: date = DAY,
    *,
    state: Presence | None = None,
    breaks: list[IntervalRow] | None = None,
    histories: list[HistoryDraft] | None = None,
    totals: DayTotals | None = None,
) -> set[uuid.UUID]:
    return await TortoiseZepRecordStore().save_zep(
        student.cohort_id,
        student.id,
        day,
        presence=state or presence(),
        breaks=breaks or [],
        histories=histories or [],
        totals=totals,
    )


async def test_presence_round_trip_and_upsert() -> None:
    student = await _student()
    store = TortoiseZepRecordStore()
    assert await store.presence(student.id) is None
    await _save(student)
    assert await store.presence(student.id) == presence()
    changed = presence(camera_on=True, camera_at=T0 + timedelta(minutes=5), last_event_at=None)
    await _save(student, state=changed)
    assert await store.presence(student.id) == changed
    away = presence(
        away_since=T0 - timedelta(minutes=7),
        away_message=SlackRef("0.9", "퇴장"),
        away_kind=BreakKind.ZEP_EXIT,
    )
    await _save(student, state=away)
    assert await store.presence(student.id) == away
    assert await AttendancePresenceModel.filter(student_id=student.id).count() == 1


async def test_presence_owners_and_delete_with_closing_rows() -> None:
    student, other = await _student(), await _student()
    store = TortoiseZepRecordStore()
    await _save(student)
    await _save(other)
    owners = await store.presence_owners()
    assert sorted(owners) == sorted([(student.cohort_id, student.id), (other.cohort_id, other.id)])
    row = camera_off(
        ended_at=T0 + timedelta(minutes=3), minutes=3, end_reason=BreakEndReason.EXCLUDED
    )
    await store.save_zep(
        student.cohort_id, student.id, DAY, presence=None, breaks=[row], histories=[]
    )
    assert await store.presence(student.id) is None
    assert await store.presence_owners() == [(other.cohort_id, other.id)]
    saved = await AttendanceBreakModel.get(id=row.id)
    assert (saved.minutes, saved.end_reason) == (3, BreakEndReason.EXCLUDED)


async def test_day_history_store() -> None:
    student, other = await _student(), await _student()
    histories = TortoiseDayHistoryStore()
    ready = HistoryDraft(HistoryType.READY, T0)
    enter = HistoryDraft(HistoryType.ZEP_ENTER, T0, message=SlackRef("0.1", "입장"))
    await _save(student, histories=[enter, ready])
    assert await histories.history_types(student.cohort_id, DAY) == {
        student.id: {HistoryType.ZEP_ENTER, HistoryType.READY}
    }
    assert await histories.history_types(student.cohort_id, DAY + timedelta(days=1)) == {}
    no_checkout = HistoryDraft(HistoryType.NO_CHECKOUT, T0 + timedelta(hours=9))
    drafts = {student.id: [no_checkout], other.id: [no_checkout]}
    assert await histories.add_histories(student.cohort_id, DAY, drafts) == 2
    assert await histories.add_histories(student.cohort_id, DAY, drafts) == 0  # 하루 한 번
    saved = await AttendanceHistoryModel.get(student_id=other.id)
    assert saved.type == HistoryType.NO_CHECKOUT


async def test_break_upsert_and_histories_once_per_break() -> None:
    student = await _student()
    row = camera_off()
    start = HistoryDraft(HistoryType.BREAK_START, T0, row.id, REF)
    await _save(student, breaks=[row], histories=[start])
    over_at = T0 + timedelta(minutes=20, seconds=1)
    over = HistoryDraft(HistoryType.BREAK_OVER_LIMIT, over_at, row.id)
    closed = dataclasses.replace(
        row,
        ended_at=T0 + timedelta(minutes=25),
        end=SlackRef("2.2", "켜짐"),
        end_reason=BreakEndReason.RETURNED,
        minutes=25,
        overflow_minutes=5,
        over_limit_at=over_at,
        warning_decision=WarningDecision.PENDING,
    )
    end = HistoryDraft(HistoryType.BREAK_END, closed.ended_at or T0, row.id, closed.end)
    for _ in range(2):  # 재시도해도 히스토리는 휴식마다 하나
        await _save(
            student,
            breaks=[closed],
            histories=[
                dataclasses.replace(over, id=uuid.uuid4()),
                dataclasses.replace(end, id=uuid.uuid4()),
            ],
        )
    saved = await AttendanceBreakModel.get(id=row.id)
    assert (saved.ended_at, saved.minutes, saved.overflow_minutes) == (closed.ended_at, 25, 5)
    assert (saved.end_reason, saved.over_limit_at) == (BreakEndReason.RETURNED, over_at)
    assert saved.warning_decision is WarningDecision.PENDING
    assert (saved.start_message_ts, saved.end_message_text) == ("1.1", "켜짐")
    assert saved.attend_date == DAY
    rows = await AttendanceHistoryModel.filter(student_id=student.id).order_by("occurred_at")
    assert [r.type for r in rows] == [
        HistoryType.BREAK_START,
        HistoryType.BREAK_OVER_LIMIT,
        HistoryType.BREAK_END,
    ]
    assert {r.attendance_break_id for r in rows} == {row.id}  # type: ignore[attr-defined]


async def test_upsert_keeps_staff_warning_decision() -> None:
    """경고 결정은 처음 대기로만 넣고, 운영진이 정한 결정은 다시 저장해도 그대로 (T82)."""
    student = await _student()
    over_at = T0 + timedelta(minutes=20, seconds=1)
    row = camera_off(
        ended_at=T0 + timedelta(minutes=25),
        minutes=25,
        over_limit_at=over_at,
        warning_decision=WarningDecision.PENDING,
    )
    await _save(student, breaks=[row])
    await AttendanceBreakModel.filter(id=row.id).update(
        warning_decision=WarningDecision.NO_SANCTION, warning_reason="질문", decided_at=T0
    )
    await _save(student, breaks=[dataclasses.replace(row, over_limit_at=T0)])
    saved = await AttendanceBreakModel.get(id=row.id)
    assert (saved.warning_decision, saved.over_limit_at) == (WarningDecision.NO_SANCTION, over_at)


async def test_message_histories_once_per_message() -> None:
    student = await _student()

    def drafts() -> list[HistoryDraft]:  # 다시 받은 이벤트처럼 id가 새로 생긴다
        return [
            HistoryDraft(HistoryType.ZEP_ENTER, T0, message=SlackRef("0.1", "입장")),
            HistoryDraft(HistoryType.ZEP_EXIT, T0, message=SlackRef("3.3", "퇴장")),
        ]

    first_batch = drafts()
    assert await _save(student, histories=first_batch) == {h.id for h in first_batch}
    assert await _save(student, histories=drafts()) == set()  # 유일 제약에 걸려 새로 만든 것 없음
    rows = await AttendanceHistoryModel.filter(student_id=student.id).order_by("type")
    assert [(r.type, r.message_ts) for r in rows] == [
        (HistoryType.ZEP_ENTER, "0.1"),
        (HistoryType.ZEP_EXIT, "3.3"),
    ]
    other_exit = HistoryDraft(HistoryType.ZEP_EXIT, T0, message=SlackRef("4.4", "퇴장"))
    assert await _save(student, histories=[other_exit]) == {other_exit.id}
    assert await AttendanceHistoryModel.filter(type=HistoryType.ZEP_EXIT).count() == 2


async def test_day_totals_upsert() -> None:
    student = await _student()
    await AttendanceDayModel.create(
        cohort_id=student.cohort_id,
        student_id=student.id,
        attend_date=DAY,
        hrd_entry_minute=595,
        hrd_first_fetched_at=T0,
        hrd_fetched_at=T0,
    )
    await _save(student, totals=DayTotals(80, 95, 15))
    await _save(student, totals=DayTotals(80, 100, 20))
    day = await AttendanceDayModel.get(student_id=student.id, attend_date=DAY)
    assert (day.daily_break_limit_minutes, day.break_minutes, day.non_participation_minutes) == (
        80,
        100,
        20,
    )
    assert day.hrd_entry_minute == 595  # HRD 값은 그대로
    other = await _student()
    await _save(other, totals=DayTotals(80, 3, 0))  # 일자 행이 없으면 만든다
    made = await AttendanceDayModel.get(student_id=other.id, attend_date=DAY)
    assert (made.break_minutes, made.hrd_entry_minute) == (3, None)


async def test_day_record() -> None:
    student = await _student()
    store = TortoiseZepRecordStore()
    # 아무 기록 없음: 미연결이면 정상 입실 마감부터, 연결인데 QR이 없으면 계산하지 않음
    empty = await store.day_record(student.id, SCHEDULE, linked=False, monitoring=True)
    assert empty == DayRecord(
        calc=BreakCalc(start=SCHEDULE.entry_deadline, daily_limit=timedelta(minutes=80))
    )
    assert (await store.day_record(student.id, SCHEDULE, linked=True, monitoring=True)).calc is None
    assert (
        await store.day_record(student.id, SCHEDULE, linked=False, monitoring=False)
    ).calc is None

    closed = camera_off(started_at=T0 - timedelta(minutes=50), minutes=10)
    closed = dataclasses.replace(
        closed, ended_at=T0 - timedelta(minutes=40), end_reason=BreakEndReason.RETURNED
    )
    open_row = camera_off(started_at=T0, minutes=2, kind=BreakKind.ZEP_EXIT)
    yesterday = camera_off(started_at=T0 - timedelta(days=1), ended_at=T0, minutes=30)
    await _save(student, breaks=[closed, open_row], histories=[HistoryDraft(HistoryType.READY, T0)])
    await _save(student, DAY - timedelta(days=1), breaks=[yesterday])
    await AttendanceDayModel.create(
        cohort_id=student.cohort_id,
        student_id=student.id,
        attend_date=DAY,
        hrd_entry_minute=10 * 60 + 25,  # 10:25 QR
        hrd_first_fetched_at=T0,
        hrd_fetched_at=T0,
    )
    record = await store.day_record(student.id, SCHEDULE, linked=True, monitoring=True)
    qr = datetime(2026, 12, 14, 1, 25, tzinfo=UTC)
    assert record.calc is not None
    assert record.calc.start == qr  # 정상 입실 마감과 QR 중 늦은 때
    assert record.calc.daily_limit == SCHEDULE.daily_break_allowance(qr)
    assert record.open_row == open_row
    assert record.closed_minutes == 10  # 다른 날 휴식은 빼고
    assert record.recorded == frozenset({HistoryType.READY})


async def test_list_by_channel() -> None:
    """채널로 기수 설정을 찾는다. 진행 중·감시일은 ZEP 수신이 본다 (T53)."""
    repo = TortoiseAttendanceSettingsRepository()
    first, second, other = await create_cohort(), await create_cohort(), await create_cohort()
    for cohort, channel in ((first, "CZEP"), (second, "CZEP"), (other, "COTHER")):
        await repo.add(AttendanceSettings(cohort_id=cohort.id, zep_log_channel_id=channel))
    found = await repo.list_by_channel("CZEP")
    assert {s.cohort_id for s in found} == {first.id, second.id}


async def test_history_by_break_and_day_intervals() -> None:
    student = await _student()
    store = TortoiseHistoryStore()
    rest = camera_off(ended_at=T0 + timedelta(minutes=30), minutes=30, kind=BreakKind.ZEP_EXIT)
    later = camera_off(started_at=T0 + timedelta(hours=1))
    await _save(
        student,
        breaks=[later, rest],
        histories=[HistoryDraft(HistoryType.BREAK_END, T0, rest.id)],
    )

    end = await store.history_by_break(rest.id, HistoryType.BREAK_END)
    assert end is not None
    assert end.interval is not None
    assert end.interval.id == rest.id
    assert await store.history_by_break(rest.id, HistoryType.BREAK_START) is None
    assert [r.id for r in await store.day_intervals(student.id, DAY)] == [rest.id, later.id]


async def test_daily_break_limit_and_month_warnings() -> None:
    """R-3a 알림 값: 일자 행의 1일 제한, 기간 안 경고 처리 수."""
    student = await _student()
    store = TortoiseHistoryStore()
    assert await store.daily_break_limit(student.id, DAY) is None
    await _save(student, totals=DayTotals(70, 10, 0))
    assert await store.daily_break_limit(student.id, DAY) == 70

    warned = camera_off(ended_at=T0 + timedelta(minutes=30), minutes=30)
    pending = camera_off(
        started_at=T0 + timedelta(hours=1), ended_at=T0 + timedelta(hours=2), minutes=60
    )
    await _save(student, breaks=[warned, pending])
    await AttendanceBreakModel.filter(id=warned.id).update(
        over_limit_at=T0 + timedelta(minutes=20), warning_decision=WarningDecision.WARNED
    )
    await AttendanceBreakModel.filter(id=pending.id).update(
        over_limit_at=T0 + timedelta(minutes=80), warning_decision=WarningDecision.PENDING
    )
    month = (DAY.replace(day=1), DAY.replace(day=28))
    assert await store.warning_count(student.id, *month) == 1
    assert await store.warning_count(student.id, DAY + timedelta(days=1), DAY.replace(day=28)) == 0
