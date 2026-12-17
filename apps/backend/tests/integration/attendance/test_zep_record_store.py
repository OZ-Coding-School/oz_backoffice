"""ZEP 기록 저장소 (AT-10c·AT-11, T53·T54·T55): 현재 상태·구간 upsert, 히스토리 한 번,
그날 기록 읽기, 채널로 설정 찾기, 감시 제외 시 현재 상태 삭제, 하루 마감 히스토리."""

import dataclasses
import uuid
from datetime import UTC, date, datetime, timedelta

import pytest

from app.contexts.academy.domain.entities import Student
from app.contexts.academy.infrastructure.repositories import TortoiseStudentRepository
from app.contexts.attendance.domain.enums import (
    BreakKind,
    CheckResult,
    CheckStatus,
    DeliveryChannel,
    DeliveryKind,
    DeliveryStatus,
    HistoryType,
)
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.attendance.domain.state import (
    DayRecord,
    HistoryDraft,
    IntervalRow,
    Presence,
    SlackRef,
)
from app.contexts.attendance.infrastructure.models import (
    AttendanceBreakModel,
    AttendanceDeliveryModel,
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


def camera_off(
    *,
    started_at: datetime = T0,
    ended_at: datetime | None = None,
    minutes: int = 1,
    over_limit_seq: int | None = None,
) -> IntervalRow:
    return IntervalRow(
        id=uuid.uuid4(),
        kind=BreakKind.CAMERA_OFF,
        started_at=started_at,
        start=REF,
        ended_at=ended_at,
        end=SlackRef("2.2", "켜짐") if ended_at else None,
        minutes=minutes,
        over_limit_seq=over_limit_seq,
    )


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
) -> set[uuid.UUID]:
    return await TortoiseZepRecordStore().save_zep(
        student.cohort_id,
        student.id,
        day,
        presence=state or presence(),
        breaks=breaks or [],
        histories=histories or [],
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
    away = presence(away_since=T0 - timedelta(minutes=7), away_message=SlackRef("0.9", "퇴장"))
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
    row = camera_off(ended_at=T0 + timedelta(minutes=3), minutes=3)
    await store.save_zep(
        student.cohort_id, student.id, DAY, presence=None, breaks=[row], histories=[]
    )
    assert await store.presence(student.id) is None
    assert await store.presence_owners() == [(other.cohort_id, other.id)]
    assert (await AttendanceBreakModel.get(id=row.id)).minutes == 3


async def test_day_history_store() -> None:
    student, other = await _student(), await _student()
    histories = TortoiseDayHistoryStore()
    ready = HistoryDraft(HistoryType.READY, T0, False)
    await _save(student, histories=[HistoryDraft(HistoryType.FIRST_ENTRY, T0, False), ready])
    assert await histories.history_types(student.cohort_id, DAY) == {
        student.id: {HistoryType.FIRST_ENTRY, HistoryType.READY}
    }
    assert await histories.history_types(student.cohort_id, DAY + timedelta(days=1)) == {}
    no_checkout = HistoryDraft(HistoryType.NO_CHECKOUT, T0 + timedelta(hours=9), True)
    drafts = {student.id: [no_checkout], other.id: [no_checkout]}
    assert await histories.add_histories(student.cohort_id, DAY, drafts) == 2
    assert await histories.add_histories(student.cohort_id, DAY, drafts) == 0  # 하루 한 번
    saved = await AttendanceHistoryModel.get(student_id=other.id)
    assert (saved.type, saved.check_status) == (HistoryType.NO_CHECKOUT, CheckStatus.PENDING)


async def test_break_upsert_and_history_once() -> None:
    student = await _student()
    row = camera_off()
    await _save(student, breaks=[row])
    over = HistoryDraft(HistoryType.BREAK_OVER_LIMIT, T0 + timedelta(minutes=20), True, row.id)
    closed = dataclasses.replace(
        row,
        ended_at=T0 + timedelta(minutes=25),
        end=SlackRef("2.2", "켜짐"),
        minutes=25,
        over_limit_seq=2,
    )
    for _ in range(2):  # 재시도해도 히스토리는 하나
        await _save(student, breaks=[closed], histories=[over])
    saved = await AttendanceBreakModel.get(id=row.id)
    assert (saved.ended_at, saved.minutes, saved.over_limit_seq) == (closed.ended_at, 25, 2)
    assert (saved.start_message_ts, saved.end_message_text) == ("1.1", "켜짐")
    assert (saved.attend_date, saved.counted_as_break) == (DAY, False)
    (history,) = await AttendanceHistoryModel.filter(student_id=student.id)
    assert (history.type, history.needs_check, history.check_status) == (
        HistoryType.BREAK_OVER_LIMIT,
        True,
        CheckStatus.PENDING,
    )
    assert history.attendance_break_id == row.id  # type: ignore[attr-defined]  # FK의 _id 칸


async def test_reference_and_message_histories() -> None:
    student = await _student()

    def drafts() -> list[HistoryDraft]:  # 다시 받은 이벤트처럼 id가 새로 생긴다
        return [
            HistoryDraft(HistoryType.FIRST_ENTRY, T0, False, message=SlackRef("0.1", "입장")),
            HistoryDraft(HistoryType.EXIT, T0, False, message=SlackRef("3.3", "퇴장")),
        ]

    first_batch = drafts()
    assert await _save(student, histories=first_batch) == {h.id for h in first_batch}
    assert await _save(student, histories=drafts()) == set()  # 유일 제약에 걸려 새로 만든 것 없음
    rows = await AttendanceHistoryModel.filter(student_id=student.id).order_by("type")
    assert [(r.type, r.message_ts) for r in rows] == [
        (HistoryType.EXIT, "3.3"),
        (HistoryType.FIRST_ENTRY, "0.1"),
    ]
    assert all(r.check_status is None for r in rows)  # 참고 히스토리
    other_exit = HistoryDraft(HistoryType.EXIT, T0, False, message=SlackRef("4.4", "퇴장"))
    assert await _save(student, histories=[other_exit]) == {other_exit.id}
    assert await AttendanceHistoryModel.filter(type=HistoryType.EXIT).count() == 2


async def test_day_record() -> None:
    student = await _student()
    store = TortoiseZepRecordStore()
    empty = await store.day_record(student.id, DAY, break_since=None, exit_since=None)
    assert empty == DayRecord()
    # 같은 달 앞선 날의 1회 제한 초과는 세고, 지난달 초과는 세지 않는다
    for day, at in ((DAY - timedelta(days=3), T0 - timedelta(days=3)),
                    (date(2026, 11, 30), T0 - timedelta(days=14))):  # fmt: skip
        over = camera_off(
            started_at=at, ended_at=at + timedelta(minutes=30), minutes=30, over_limit_seq=1
        )
        await _save(student, day, breaks=[over])
    done = camera_off(
        started_at=T0 - timedelta(minutes=40), ended_at=T0 - timedelta(minutes=30), minutes=10
    )
    away = IntervalRow(
        id=uuid.uuid4(),
        kind=BreakKind.ZEP_EXIT,
        started_at=T0 - timedelta(minutes=90),
        start=None,
        ended_at=T0 - timedelta(minutes=60),
        minutes=30,
    )
    plain_exit = dataclasses.replace(
        away, id=uuid.uuid4(), started_at=T0 - timedelta(minutes=120), minutes=5
    )
    running = camera_off(minutes=7)
    await _save(
        student,
        breaks=[done, away, plain_exit, running],
        histories=[
            HistoryDraft(HistoryType.FIRST_ENTRY, T0, False),
            HistoryDraft(HistoryType.DAILY_BREAK_EXCEEDED, T0, True, running.id),
            HistoryDraft(HistoryType.EXIT, T0, False, message=REF),
        ],
    )
    await AttendanceBreakModel.filter(id=away.id).update(counted_as_break=True)  # AT-12 휴식 처리

    record = await store.day_record(student.id, DAY, break_since=T0, exit_since=None)
    assert record.break_row == running
    assert record.exit_row is None
    assert record.closed_break_minutes == 40  # 닫힌 휴식 10 + 휴식으로 본 ZEP 퇴실 30
    assert record.month_over_count == 1
    assert record.recorded == {HistoryType.FIRST_ENTRY, HistoryType.DAILY_BREAK_EXCEEDED}
    other = await store.day_record(
        student.id, DAY, break_since=T0 + timedelta(minutes=1), exit_since=away.started_at
    )
    assert other.break_row is None  # 시작 시각이 다르면 새 구간
    assert other.exit_row is not None
    assert other.exit_row.counted_as_break


async def test_list_by_channel() -> None:
    """채널로 기수 설정을 찾는다. 진행 중·감시일은 ZEP 수신이 본다 (T53)."""
    repo = TortoiseAttendanceSettingsRepository()
    first, second, other = await create_cohort(), await create_cohort(), await create_cohort()
    for cohort, channel in ((first, "CZEP"), (second, "CZEP"), (other, "COTHER")):
        await repo.add(AttendanceSettings(cohort_id=cohort.id, zep_log_channel_id=channel))
    found = await repo.list_by_channel("CZEP")
    assert {s.cohort_id for s in found} == {first.id, second.id}


def zep_exit(start: datetime, minutes: int, **changes: object) -> IntervalRow:
    row = IntervalRow(
        id=uuid.uuid4(),
        kind=BreakKind.ZEP_EXIT,
        started_at=start,
        start=REF,
        ended_at=start + timedelta(minutes=minutes),
        end=SlackRef("2.2", "입장"),
        minutes=minutes,
    )
    return dataclasses.replace(row, **changes)  # type: ignore[arg-type]  # 테스트용 키워드


async def test_upsert_keeps_canceled_warning_and_counted_break() -> None:
    """경고 취소한 구간은 다시 저장해도 순번이 없고, 휴식 처리는 끄지 않는다 (T61 ③⑤)."""
    student = await _student()
    row = camera_off(ended_at=T0 + timedelta(minutes=25), minutes=25, over_limit_seq=1)
    await _save(student, breaks=[row])
    await AttendanceBreakModel.filter(id=row.id).update(over_limit_seq=None, warning_canceled=True)
    await _save(student, breaks=[row])
    saved = await AttendanceBreakModel.get(id=row.id)
    assert (saved.over_limit_seq, saved.warning_canceled) == (None, True)

    rest = zep_exit(T0, 15, counted_as_break=True)
    await _save(student, breaks=[rest])
    await _save(student, breaks=[dataclasses.replace(rest, counted_as_break=False)])
    assert (await AttendanceBreakModel.get(id=rest.id)).counted_as_break


async def test_day_record_absent_and_flagged() -> None:
    student = await _student()
    store = TortoiseZepRecordStore()
    away, rest = zep_exit(T0 - timedelta(hours=2), 30), zep_exit(T0 - timedelta(hours=1), 10)
    done = camera_off(started_at=T0 - timedelta(minutes=40), ended_at=T0, minutes=40)
    await _save(
        student,
        breaks=[away, rest, done],
        histories=[HistoryDraft(HistoryType.EXIT_OVER_LIMIT, T0, True, away.id)],
    )
    record = await store.day_record(student.id, DAY, break_since=None, exit_since=None)
    assert record.closed_absent_minutes == 80  # 모든 닫힌 구간 (T61 ⑦)
    assert record.closed_break_minutes == 40
    assert record.flagged_exits == {away.id}


async def test_followed_exit_auto_checks_pending_exit_over_limit() -> None:
    student = await _student()
    away = zep_exit(T0, 60)
    await _save(
        student,
        breaks=[away],
        histories=[HistoryDraft(HistoryType.EXIT_OVER_LIMIT, T0, True, away.id)],
    )
    history = await AttendanceHistoryModel.get(type=HistoryType.EXIT_OVER_LIMIT)
    sent = await AttendanceDeliveryModel.create(
        id=uuid.uuid4(),
        cohort_id=student.cohort_id,
        kind=DeliveryKind.HISTORY_ALERT,
        channel=DeliveryChannel.SLACK,
        history=history,
        delivery_revision=0,
        message={},
        status=DeliveryStatus.SENT,
        due_at=T0,
        provider_channel_id="C1",
        provider_message_id="1765.1",
    )
    end = T0 + timedelta(hours=1)
    await TortoiseZepRecordStore().save_zep(
        student.cohort_id,
        student.id,
        DAY,
        presence=None,
        breaks=[],
        histories=[HistoryDraft(HistoryType.EARLY_EXIT, end, True, away.id)],
        followed_exit=(away.id, end),
    )
    await history.refresh_from_db()
    assert (history.check_status, history.check_result, history.checked_at) == (
        CheckStatus.DONE,
        CheckResult.EARLY_EXIT_FOLLOWED,
        end,
    )
    assert history.checked_by_id is None  # type: ignore[attr-defined]  # FK의 _id 칸
    await sent.refresh_from_db()
    assert sent.update_due_at == end  # 알림 고치기 예약


async def test_history_store_warnings() -> None:
    student = await _student()
    store = TortoiseHistoryStore()
    earlier = camera_off(
        started_at=T0 - timedelta(days=3), ended_at=T0 - timedelta(days=3), over_limit_seq=1
    )
    last_month = camera_off(
        started_at=T0 - timedelta(days=20), ended_at=T0 - timedelta(days=20), over_limit_seq=1
    )
    await _save(student, DAY - timedelta(days=3), breaks=[earlier])
    await _save(student, date(2026, 11, 24), breaks=[last_month])
    rest = zep_exit(T0, 30, counted_as_break=True)
    await _save(
        student,
        breaks=[rest],
        histories=[HistoryDraft(HistoryType.BREAK_OVER_LIMIT, T0, True, rest.id)],
    )

    await store.set_warning(rest.id, True)
    warnings = await store.month_warnings(student.id, DAY)
    assert sorted(r.id for r in warnings) == sorted([earlier.id, rest.id])  # 지난달 제외
    await store.set_seqs({rest.id: 2})
    assert (await AttendanceBreakModel.get(id=rest.id)).over_limit_seq == 2
    await store.set_warning(rest.id, True)  # 이미 순번이 있으면 그대로
    assert (await AttendanceBreakModel.get(id=rest.id)).over_limit_seq == 2

    over = await store.history_by_break(rest.id, HistoryType.BREAK_OVER_LIMIT)
    assert over is not None
    assert over.interval is not None
    assert over.interval.over_limit_seq == 2
    assert await store.history_by_break(rest.id, HistoryType.EXIT_OVER_LIMIT) is None
    assert await store.break_over_history_ids([rest.id, earlier.id]) == [over.id]
    assert await store.break_over_history_ids([]) == []

    await store.set_warning(rest.id, False)
    saved = await AttendanceBreakModel.get(id=rest.id)
    assert (saved.over_limit_seq, saved.warning_canceled) == (None, True)
