"""출결 테이블과 기존 테이블 칸의 DB 제약 (decisions T3·T4·T19·T24·T43, 마이그레이션 43·55·59)."""

from datetime import UTC, date, datetime
from typing import Any

import pytest
from tortoise import connections
from tortoise.exceptions import IntegrityError

from app.contexts.academy.infrastructure.models import BootcampModel, StudentModel
from app.contexts.academy.infrastructure.repositories import TortoiseStudentRepository
from app.contexts.attendance.domain.enums import (
    DEFAULT_DM_MESSAGES,
    AttendanceStatus,
    BreakKind,
    DeliveryChannel,
    DeliveryKind,
    DeliveryStatus,
    FinalAttendance,
    HrdRecheckResult,
    IssueReason,
    IssueResult,
    IssueStatus,
    IssueType,
)
from app.contexts.attendance.infrastructure.models import (
    AttendanceBreakModel,
    AttendanceDayModel,
    AttendanceDeliveryModel,
    AttendanceIssueModel,
    AttendanceSettingsModel,
)
from app.contexts.organization.infrastructure.models import EmployeeModel
from tests.factories.academy import create_cohort, make_student
from tests.factories.organization import create_employee

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 2, 1, 0, tzinfo=UTC)


async def _settings(**overrides: Any) -> AttendanceSettingsModel:
    cohort_id = overrides.pop("cohort_id", None) or (await create_cohort()).id
    return await AttendanceSettingsModel.create(cohort_id=cohort_id, **overrides)


async def test_settings_defaults() -> None:
    row = await _settings()
    await row.refresh_from_db()
    assert row.status == AttendanceStatus.DRAFT
    assert (row.monitoring_enabled, row.notifications_enabled) == (False, False)
    assert row.class_days == [1, 2, 3, 4, 5]
    assert (row.entry_minute, row.exit_minute, row.late_grace_minutes) == (600, 1130, 10)
    assert (row.lunch_start_minute, row.lunch_end_minute) == (710, 770)
    assert (row.break_limit_minutes, row.checkout_deadline_minutes) == (20, 60)
    assert row.zep_log_channel_id is None
    assert row.closed_days == []
    assert row.dm_messages == {str(k): v for k, v in DEFAULT_DM_MESSAGES.items()}
    assert (row.revision, row.delivery_revision) == (0, 0)


async def test_settings_one_per_cohort_and_shared_zep_channel() -> None:
    row = await _settings(zep_log_channel_id="C0ZEPLOG1")
    with pytest.raises(IntegrityError):
        await _settings(cohort_id=row.cohort_id)  # type: ignore[attr-defined]
    await _settings(zep_log_channel_id="C0ZEPLOG1")  # 여러 기수가 같은 채널을 쓴다 (T18)


@pytest.mark.parametrize(
    "overrides",
    [
        {"class_days": [1, 8]},
        {"class_days": []},
        {"entry_minute": 1120, "exit_minute": 610},
        {"entry_minute": 1100, "late_grace_minutes": 20, "exit_minute": 1120},
        {"exit_minute": 1441},
        {"late_grace_minutes": -1},
        {"lunch_start_minute": 770, "lunch_end_minute": 770},
        {"break_limit_minutes": 9},
        {"break_limit_minutes": 31},
        {"checkout_deadline_minutes": -1},
        {"exit_minute": 1400, "checkout_deadline_minutes": 41},
        {"closed_days": [date(2026, 1, 1)] * 367},
        {"revision": -1},
        {"dm_messages": {"LATE_ENTRY": "a"}},
        {"dm_messages": {**{str(k): v for k, v in DEFAULT_DM_MESSAGES.items()}, "X": "a"}},
        {"dm_messages": []},
    ],
)
async def test_settings_checks(overrides: dict[str, Any]) -> None:
    with pytest.raises(IntegrityError):
        await _settings(**overrides)


@pytest.mark.parametrize(("column", "value"), [("status", "RUNNNING")])
async def test_settings_enum_checks(column: str, value: str) -> None:
    row = await _settings()
    with pytest.raises(IntegrityError):
        await connections.get("default").execute_query(
            f'UPDATE attendance_settings SET "{column}" = $1 WHERE id = $2', [value, row.id]
        )


async def test_bootcamp_attendance_channel_column() -> None:
    cohort = await create_cohort()
    await BootcampModel.filter(id=cohort.bootcamp_id).update(attendance_slack_channel_id="C0ALERT1")
    row = await BootcampModel.get(id=cohort.bootcamp_id)
    assert row.attendance_slack_channel_id == "C0ALERT1"


async def _day(**overrides: Any) -> AttendanceDayModel:
    cohort_id = overrides.pop("cohort_id", None) or (await create_cohort()).id
    if "student_id" not in overrides:
        student = make_student(cohort_id=cohort_id)
        await TortoiseStudentRepository().add(student)
        overrides["student_id"] = student.id
    values: dict[str, Any] = {"cohort_id": cohort_id, "attend_date": date(2026, 12, 2)}
    values.update(overrides)
    return await AttendanceDayModel.create(**values)


async def _break(day: AttendanceDayModel, **overrides: Any) -> AttendanceBreakModel:
    values: dict[str, Any] = {"day_id": day.id, "kind": BreakKind.CAMERA_OFF, "started_at": NOW}
    values.update(overrides)
    return await AttendanceBreakModel.create(**values)


async def _issue(day: AttendanceDayModel, **overrides: Any) -> AttendanceIssueModel:
    values: dict[str, Any] = {"day_id": day.id, "type": IssueType.ZEP_LATE_ENTRY}
    values.update(overrides)
    return await AttendanceIssueModel.create(**values)


async def test_day_defaults_and_one_per_student_date() -> None:
    day = await _day(
        hrd_entry_minute=592,
        hrd_status_code="01",
        hrd_status_name="출석",
        hrd_first_fetched_at=NOW,
        hrd_fetched_at=NOW,
        final_statuses=[FinalAttendance.LATE, FinalAttendance.OUTING],
        reasons=["late_qr", "break_over_limit"],
    )
    await day.refresh_from_db()
    assert (day.break_minutes, day.handled_break_minutes) == (0, 0)
    assert day.final_statuses == ["LATE", "OUTING"]
    student_id = day.student_id  # type: ignore[attr-defined]
    with pytest.raises(IntegrityError):
        await _day(cohort_id=day.cohort_id, student_id=student_id)  # type: ignore[attr-defined]
    await _day(cohort_id=day.cohort_id, student_id=student_id, attend_date=date(2026, 12, 3))  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    "overrides",
    [
        {"hrd_entry_minute": 1440},
        {"hrd_exit_minute": -1},
        {"hrd_fetched_at": NOW},  # 처음 조회 시각 없이 마지막 조회만
        {"break_minutes": -1},
        {"handled_break_minutes": -1},
        {"daily_break_allowance_minutes": -1},
        {"final_statuses": ["PRESENT", "AWAY"]},
        {"reasons": [f"r{i}" for i in range(21)]},
    ],
)
async def test_day_checks(overrides: dict[str, Any]) -> None:
    with pytest.raises(IntegrityError):
        await _day(**overrides)


async def test_break_round_trip_and_one_open_per_kind() -> None:
    day = await _day()
    row = await _break(
        day,
        ended_at=NOW.replace(minute=25),
        minutes=25,
        over_limit_seq=2,
        start_message_ts="1764637200.000100",
        start_message_text="[10:00] :camera: *AH_07_김오즈* 님이 카메라를 껐습니다.",
        end_message_ts="1764638700.000200",
        end_message_text="[10:25] :camera: *AH_07_김오즈* 님이 카메라를 켰습니다.",
    )
    await row.refresh_from_db()
    assert (row.minutes, row.over_limit_seq, row.over_daily) == (25, 2, False)
    # 진행 중인 구간은 종류별 하나
    await _break(day, started_at=NOW.replace(minute=30))
    await _break(day, kind=BreakKind.ZEP_EXIT, started_at=NOW.replace(minute=31))
    with pytest.raises(IntegrityError):
        await _break(day, started_at=NOW.replace(minute=40))


@pytest.mark.parametrize(
    "overrides",
    [
        {"ended_at": NOW.replace(hour=0)},
        {"minutes": -1},
        {"over_limit_seq": 0},
        {"kind": BreakKind.ZEP_EXIT, "over_limit_seq": 1},  # ZEP 퇴실 구간은 휴식 한도 밖
        {"kind": BreakKind.ZEP_EXIT, "over_daily": True},
    ],
)
async def test_break_checks(overrides: dict[str, Any]) -> None:
    day = await _day()
    with pytest.raises(IntegrityError):
        await _break(day, **overrides)


async def test_issue_resolution_and_hrd_reflection() -> None:
    day = await _day()
    rest = await _break(day, kind=BreakKind.ZEP_EXIT, ended_at=NOW.replace(minute=10))
    issue = await _issue(day, type=IssueType.ZEP_REENTRY, attendance_break_id=rest.id)
    await issue.refresh_from_db()
    assert (issue.status, issue.handled_break_minutes) == (IssueStatus.OPEN, 0)
    await AttendanceIssueModel.filter(id=issue.id).update(
        status=IssueStatus.RESOLVED,
        result=IssueResult.BREAK,
        reason=IssueReason.OTHER,
        memo="와이파이 끊김",
        handled_break_minutes=10,
        resolved_at=NOW,
    )
    await AttendanceIssueModel.filter(id=issue.id).update(hrd_reflected_at=NOW)
    await AttendanceIssueModel.filter(id=issue.id).update(
        hrd_recheck_result=HrdRecheckResult.MATCH, hrd_rechecked_at=NOW
    )
    with pytest.raises(IntegrityError):  # 처리 완료 항목을 되돌리면 HRD 반영 체크와 맞지 않음
        await AttendanceIssueModel.filter(id=issue.id).update(
            status=IssueStatus.OPEN, result=None, reason=None, resolved_at=None
        )


async def test_issue_unique_per_source_and_same_day_break() -> None:
    day = await _day()
    await _issue(day)
    with pytest.raises(IntegrityError):  # 근거 없는 같은 유형은 하루 하나
        await _issue(day)
    first, second = await _break(day, ended_at=NOW), await _break(day, ended_at=NOW)
    await _issue(day, type=IssueType.BREAK_WARNING, attendance_break_id=first.id)
    await _issue(day, type=IssueType.BREAK_WARNING, attendance_break_id=second.id)
    with pytest.raises(IntegrityError):
        await _issue(day, type=IssueType.BREAK_WARNING, attendance_break_id=first.id)
    other_day = await _day(
        cohort_id=day.cohort_id,  # type: ignore[attr-defined]
        student_id=day.student_id,  # type: ignore[attr-defined]
        attend_date=date(2026, 12, 3),
    )
    with pytest.raises(IntegrityError):  # 다른 날의 휴식은 가리킬 수 없다
        await _issue(other_day, type=IssueType.BREAK_WARNING, attendance_break_id=first.id)
    with pytest.raises(IntegrityError):  # 확인 항목이 걸린 휴식·일자는 지울 수 없다
        await AttendanceBreakModel.filter(id=first.id).delete()


@pytest.mark.parametrize(
    "overrides",
    [
        {"status": IssueStatus.RESOLVED},  # 결과·사유 없이 처리 완료
        {"result": IssueResult.LATE, "reason": IssueReason.NETWORK, "resolved_at": NOW},
        {
            "status": IssueStatus.RESOLVED,
            "result": IssueResult.ABSENT,
            "reason": IssueReason.OTHER,
            "memo": "  ",
            "resolved_at": NOW,
        },
        {
            "status": IssueStatus.RESOLVED,
            "result": IssueResult.LATE,
            "reason": IssueReason.NETWORK,
            "resolved_at": NOW,
            "handled_break_minutes": 5,  # 휴식 처리가 아닌데 분이 있음
        },
        {"hrd_reflected_at": NOW},  # 처리 전 HRD 반영
        {"hrd_recheck_result": HrdRecheckResult.MISMATCH, "hrd_rechecked_at": NOW},
    ],
)
async def test_issue_checks(overrides: dict[str, Any]) -> None:
    day = await _day()
    with pytest.raises(IntegrityError):
        await _issue(day, **overrides)


@pytest.mark.parametrize(
    ("table", "column", "value"),
    [
        ("attendance_breaks", "kind", "AWAY"),
        ("attendance_issues", "type", "SLEEP"),
        ("attendance_issues", "status", "DONE"),
        ("attendance_issues", "result", "SICK"),
        ("attendance_issues", "reason", "SICK"),
    ],
)
async def test_record_enum_checks(table: str, column: str, value: str) -> None:
    day = await _day()
    row = await (_break(day) if table == "attendance_breaks" else _issue(day))
    with pytest.raises(IntegrityError):
        await connections.get("default").execute_query(
            f'UPDATE {table} SET "{column}" = $1 WHERE id = $2', [value, row.id]
        )


async def _delivery(**overrides: Any) -> AttendanceDeliveryModel:
    values: dict[str, Any] = {
        "id": "a" * 64,
        "cohort_id": overrides.pop("cohort_id", None) or (await create_cohort()).id,
        "kind": DeliveryKind.LOG_ALERT,
        "channel": DeliveryChannel.SLACK,
        "delivery_revision": 1,
        "message": {"text": "알림"},
        "due_at": NOW,
    }
    values.update(overrides)
    return await AttendanceDeliveryModel.create(**values)


async def test_delivery_defaults_and_idempotent_key() -> None:
    row = await _delivery()
    await row.refresh_from_db()
    assert row.status == DeliveryStatus.PENDING
    assert (row.attempts, row.manual_retries, row.transitions) == (0, 0, [])
    assert row.resolution_update is None
    with pytest.raises(IntegrityError):
        await _delivery(cohort_id=row.cohort_id)  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("status", "RETRY"),
        ("kind", "ALERT"),  # 원본 구분은 없앴다
        ("channel", "EMAIL"),
        ("review_decision", "MAYBE"),
        ("manual_retries", 4),
        ("attempts", -1),
    ],
)
async def test_delivery_checks(column: str, value: object) -> None:
    row = await _delivery()
    with pytest.raises(IntegrityError):
        await connections.get("default").execute_query(
            f'UPDATE attendance_deliveries SET "{column}" = $1 WHERE id = $2', [value, row.id]
        )


async def test_removed_tables_are_gone() -> None:
    rows = await connections.get("default").execute_query_dict(
        "SELECT table_name FROM information_schema.tables WHERE table_name = ANY($1)",
        [
            [
                "attendance_inbox_events",
                "attendance_cohort_states",
                "attendance_daily_reports",
                "zep_daily_logs",  # T43
            ]
        ],
    )
    assert rows == []


async def test_student_zep_and_discord_unique_within_cohort() -> None:
    cohort, other = await create_cohort(), await create_cohort()
    repo = TortoiseStudentRepository()
    a, b, c = (
        make_student(cohort_id=cohort.id),
        make_student(cohort_id=cohort.id),
        make_student(cohort_id=other.id),
    )
    for s in (a, b, c):
        await repo.add(s)
    # 아직 연결하지 않은 수강생(NULL)은 여럿이어도 된다
    await StudentModel.filter(id=a.id).update(
        zep_nickname="김오즈", zep_nickname_source="MANUAL", discord_user_id="111"
    )
    await StudentModel.filter(id=c.id).update(
        zep_nickname="김오즈", zep_nickname_source="MANUAL", discord_user_id="111"
    )
    with pytest.raises(IntegrityError):
        await StudentModel.filter(id=b.id).update(
            zep_nickname="김오즈", zep_nickname_source="MANUAL"
        )
    with pytest.raises(IntegrityError):
        await StudentModel.filter(id=b.id).update(discord_user_id="111")


async def test_student_hrd_trainee_id_unique_within_cohort() -> None:
    """HRD 훈련생 ID (T46): 같은 기수 안에서만 유일, 연결 전(NULL)은 여럿."""
    cohort, other = await create_cohort(), await create_cohort()
    repo = TortoiseStudentRepository()
    a, b, c = (
        make_student(cohort_id=cohort.id),
        make_student(cohort_id=cohort.id),
        make_student(cohort_id=other.id),
    )
    for s in (a, b, c):
        await repo.add(s)
    await StudentModel.filter(id__in=[a.id, c.id]).update(hrd_trainee_id="T0001")
    with pytest.raises(IntegrityError):
        await StudentModel.filter(id=b.id).update(hrd_trainee_id="T0001")


@pytest.mark.parametrize(
    "values",
    [
        {"attendance_paused_until": date(2026, 12, 10)},  # 시작일 없이 끝일만
        {"attendance_pause_reason": "휴가"},  # 기간 없이 사유만
        {
            "attendance_paused_from": date(2026, 12, 10),
            "attendance_paused_until": date(2026, 12, 9),
        },
    ],
)
async def test_student_pause_check(values: dict[str, Any]) -> None:
    student = make_student(cohort_id=(await create_cohort()).id)
    await TortoiseStudentRepository().add(student)
    with pytest.raises(IntegrityError):
        await StudentModel.filter(id=student.id).update(**values)


async def test_student_pause_allows_open_end_and_same_day() -> None:
    student = make_student(cohort_id=(await create_cohort()).id)
    await TortoiseStudentRepository().add(student)
    await StudentModel.filter(id=student.id).update(attendance_paused_from=date(2026, 12, 10))
    await StudentModel.filter(id=student.id).update(
        attendance_paused_until=date(2026, 12, 10), attendance_pause_reason="병원"
    )


async def test_roster_saves_keep_attendance_columns() -> None:
    """T3·T13: 명단 동기화(save·save_many)는 출결 칸을 덮어쓰지 않는다.
    HRD 훈련생 ID는 Airtable `고유 ID`라 동기화가 쓴다(T50)."""
    student = make_student(cohort_id=(await create_cohort()).id)
    repo = TortoiseStudentRepository()
    await repo.add(student)
    attendance = {
        "zep_nickname": "김오즈/1조",
        "zep_nickname_source": "MANUAL",
        "discord_user_id": "123456789012345678",
        "attendance_paused_from": date(2026, 12, 1),
        "attendance_paused_until": date(2026, 12, 3),
        "attendance_pause_reason": "휴가",
    }
    await StudentModel.filter(id=student.id).update(**attendance)
    student.name = "이름 바뀜"
    student.hrd_trainee_id = "100000000001"
    await repo.save(student)
    await repo.save_many([student], now=NOW)
    row = await StudentModel.get(id=student.id)
    assert (row.name, row.hrd_trainee_id) == ("이름 바뀜", "100000000001")
    assert {k: getattr(row, k) for k in attendance} == attendance


async def test_employee_slack_member_id_unique() -> None:
    a, b = await create_employee(), await create_employee()
    await EmployeeModel.filter(id=a.id).update(slack_member_id="U012ABC")
    await EmployeeModel.filter(id=b.id).update(slack_member_id=None)  # 비워 둘 수 있다
    with pytest.raises(IntegrityError):
        await EmployeeModel.filter(id=b.id).update(slack_member_id="U012ABC")
