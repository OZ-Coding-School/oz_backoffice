"""ZEP 판정 기록 저장소 (AT-10, T43·T52): 일자·구간 upsert, 확인 항목 한 번, 다시 만들기."""

import uuid
from datetime import UTC, date, datetime, timedelta

import pytest
from tortoise.exceptions import IntegrityError

from app.contexts.academy.domain.entities import Student
from app.contexts.academy.infrastructure.repositories import TortoiseStudentRepository
from app.contexts.attendance.domain.enums import (
    AttendanceStatus,
    BreakKind,
    IssueReason,
    IssueResult,
    IssueStatus,
    IssueType,
)
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.attendance.domain.state import BreakRow, DayValues, IssueDraft, SlackRef
from app.contexts.attendance.domain.zep_ingest import ZepDaySnapshot
from app.contexts.attendance.infrastructure.models import (
    AttendanceBreakModel,
    AttendanceDayModel,
    AttendanceIssueModel,
)
from app.contexts.attendance.infrastructure.repositories import (
    TortoiseAttendanceSettingsRepository,
    TortoiseZepRecordStore,
)
from tests.factories.academy import create_cohort, make_student

pytestmark = pytest.mark.integration

DAY = date(2026, 12, 14)
T0 = datetime(2026, 12, 14, 2, 0, tzinfo=UTC)  # 11:00 KST


def values(**changes: object) -> DayValues:
    base: dict[str, object] = {
        "zep_first_entry_at": T0 - timedelta(hours=2),
        "zep_camera_on_at": T0 - timedelta(hours=1),
        "daily_break_allowance_minutes": 80,
        "break_minutes": 0,
    }
    return DayValues(**(base | changes))  # type: ignore[arg-type]  # 테스트용 키워드


def camera_off(
    break_id: uuid.UUID,
    *,
    started_at: datetime = T0,
    ended_at: datetime | None = None,
    minutes: int = 1,
    over_limit_seq: int | None = None,
    over_daily: bool = False,
) -> BreakRow:
    return BreakRow(
        id=break_id,
        kind=BreakKind.CAMERA_OFF,
        started_at=started_at,
        start=SlackRef("1.1", "꺼짐"),
        ended_at=ended_at,
        end=SlackRef("2.2", "켜짐") if ended_at else None,
        minutes=minutes,
        over_limit_seq=over_limit_seq,
        over_daily=over_daily,
    )


async def _student() -> Student:
    cohort = await create_cohort()
    student = make_student(cohort_id=cohort.id)
    await TortoiseStudentRepository().add(student)
    return student


async def test_save_zep_upserts_day_breaks_and_issues_once() -> None:
    student = await _student()
    store = TortoiseZepRecordStore()
    # HRD 조회가 먼저 만든 행: HRD 칸은 그대로 두고 ZEP 칸만 채운다
    await AttendanceDayModel.create(
        cohort_id=student.cohort_id, student_id=student.id, attend_date=DAY, hrd_status_code="02"
    )
    break_id = uuid.uuid4()
    await store.save_zep(
        student.cohort_id, student.id, DAY,
        values=values(break_minutes=1), breaks=[camera_off(break_id)], issues=[],
    )  # fmt: skip
    over = IssueDraft(IssueType.BREAK_WARNING, break_id)
    closed = camera_off(break_id, ended_at=T0 + timedelta(minutes=25), minutes=25, over_limit_seq=1)
    for _ in range(2):  # 재시도해도 확인 항목은 하나
        await store.save_zep(
            student.cohort_id, student.id, DAY,
            values=values(break_minutes=25), breaks=[closed], issues=[over],
        )  # fmt: skip
    day = await AttendanceDayModel.get(student_id=student.id, attend_date=DAY)
    assert day.hrd_status_code == "02"
    assert (day.break_minutes, day.daily_break_allowance_minutes) == (25, 80)
    assert day.zep_camera_on_at == T0 - timedelta(hours=1)
    row = await AttendanceBreakModel.get(id=break_id)
    assert (row.ended_at, row.minutes, row.over_limit_seq) == (T0 + timedelta(minutes=25), 25, 1)
    assert (row.start_message_ts, row.end_message_text) == ("1.1", "켜짐")
    issues = await AttendanceIssueModel.filter(day_id=day.id)
    assert [(i.type, i.status) for i in issues] == [(IssueType.BREAK_WARNING, IssueStatus.OPEN)]


async def test_save_zep_creates_day_row_and_day_level_issue_once() -> None:
    student = await _student()
    store = TortoiseZepRecordStore()
    late = IssueDraft(IssueType.ZEP_LATE_ENTRY)
    for _ in range(2):
        await store.save_zep(
            student.cohort_id, student.id, DAY, values=values(), breaks=[], issues=[late]
        )
    assert await AttendanceDayModel.filter(student_id=student.id).count() == 1
    assert await AttendanceIssueModel.filter(type=IssueType.ZEP_LATE_ENTRY).count() == 1


async def test_snapshot_and_close_open_intervals() -> None:
    student = await _student()
    store = TortoiseZepRecordStore()
    assert await store.zep_snapshot(student.id, DAY) == ZepDaySnapshot()
    earlier, done, open_break = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    # 같은 달 앞선 날의 1회 제한 초과
    await store.save_zep(
        student.cohort_id, student.id, DAY - timedelta(days=3), values=values(),
        breaks=[camera_off(earlier, started_at=T0 - timedelta(days=3),
                           ended_at=T0 - timedelta(days=3) + timedelta(minutes=30),
                           minutes=30, over_limit_seq=1)],
        issues=[],
    )  # fmt: skip
    # 지난달 초과는 세지 않는다
    await store.save_zep(
        student.cohort_id, student.id, date(2026, 11, 30), values=values(),
        breaks=[camera_off(uuid.uuid4(), started_at=T0 - timedelta(days=14),
                           ended_at=T0 - timedelta(days=14) + timedelta(minutes=30),
                           minutes=30, over_limit_seq=1)],
        issues=[],
    )  # fmt: skip
    await store.save_zep(
        student.cohort_id, student.id, DAY, values=values(break_minutes=17),
        breaks=[
            camera_off(done, started_at=T0 - timedelta(minutes=40),
                       ended_at=T0 - timedelta(minutes=30), minutes=10, over_daily=True),
            camera_off(open_break, minutes=7),
        ],
        issues=[],
    )  # fmt: skip
    await AttendanceDayModel.filter(student_id=student.id, attend_date=DAY).update(
        handled_break_minutes=15
    )

    snapshot = await store.zep_snapshot(student.id, DAY)
    assert snapshot.ready_at == T0 - timedelta(hours=1)
    assert snapshot.break_total == timedelta(minutes=10)  # 닫힌 휴식만
    assert snapshot.handled_break == timedelta(minutes=15)
    assert snapshot.month_over_count == 1
    assert snapshot.daily_exceeded

    assert await store.close_open_intervals(student.id, DAY) == 1
    row = await AttendanceBreakModel.get(id=open_break)
    assert row.ended_at == T0 + timedelta(minutes=7)  # 시작 + 마지막으로 저장한 분 (T52 ③)
    assert row.end_message_ts is None
    assert (await store.zep_snapshot(student.id, DAY)).break_total == timedelta(minutes=17)
    assert await store.close_open_intervals(student.id, DAY) == 0


async def test_open_interval_unique_per_kind_needs_close() -> None:
    """진행 중 구간은 종류마다 하나라 닫지 않고 새 휴식을 쓰면 DB가 막는다."""
    student = await _student()
    store = TortoiseZepRecordStore()
    await store.save_zep(
        student.cohort_id, student.id, DAY, values=values(),
        breaks=[camera_off(uuid.uuid4())], issues=[],
    )  # fmt: skip
    with pytest.raises(IntegrityError):
        await store.save_zep(
            student.cohort_id, student.id, DAY, values=values(),
            breaks=[camera_off(uuid.uuid4(), started_at=T0 + timedelta(minutes=5))], issues=[],
        )  # fmt: skip


async def test_resolved_issue_is_not_reopened() -> None:
    student = await _student()
    store = TortoiseZepRecordStore()
    late = IssueDraft(IssueType.ZEP_LATE_ENTRY)
    await store.save_zep(
        student.cohort_id, student.id, DAY, values=values(), breaks=[], issues=[late]
    )
    await AttendanceIssueModel.filter(type=IssueType.ZEP_LATE_ENTRY).update(
        status=IssueStatus.RESOLVED,
        result=IssueResult.NOT_APPLICABLE,
        reason=IssueReason.NETWORK,
        resolved_at=T0,
    )
    await store.save_zep(
        student.cohort_id, student.id, DAY, values=values(), breaks=[], issues=[late]
    )
    (issue,) = await AttendanceIssueModel.all()
    assert issue.status is IssueStatus.RESOLVED


async def test_list_running_by_channel() -> None:
    repo = TortoiseAttendanceSettingsRepository()
    running, paused, other = await create_cohort(), await create_cohort(), await create_cohort()
    for cohort, status, channel in (
        (running, AttendanceStatus.RUNNING, "CZEP"),
        (paused, AttendanceStatus.PAUSED, "CZEP"),
        (other, AttendanceStatus.RUNNING, "COTHER"),
    ):
        await repo.add(
            AttendanceSettings(cohort_id=cohort.id, status=status, zep_log_channel_id=channel)
        )
    found = await repo.list_running_by_channel("CZEP")
    assert [s.cohort_id for s in found] == [running.id]
