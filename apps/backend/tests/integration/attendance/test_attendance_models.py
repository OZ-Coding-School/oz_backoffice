"""출결 테이블과 기존 테이블 칸의 DB 제약 (decisions T3·T4·T19·T24·T43·T54, 마이그레이션 43~61)."""

from datetime import UTC, date, datetime
from typing import Any

import pytest
from tortoise import connections
from tortoise.exceptions import IntegrityError

from app.contexts.academy.infrastructure.models import BootcampModel, StudentModel
from app.contexts.academy.infrastructure.repositories import TortoiseStudentRepository
from app.contexts.attendance.domain.enums import (
    BreakEndReason,
    BreakKind,
    DeliveryChannel,
    DeliveryKind,
    DeliveryStatus,
    DmKind,
    HistoryType,
    SlackAlertKind,
    WarningDecision,
)
from app.contexts.attendance.infrastructure.models import (
    AttendanceBreakModel,
    AttendanceDayModel,
    AttendanceDeliveryModel,
    AttendanceHistoryModel,
    AttendancePresenceModel,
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
    assert row.slack_alerts_enabled is False
    assert row.class_days == [1, 2, 3, 4, 5]
    assert (row.entry_minute, row.exit_minute) == (600, 1130)
    assert (row.lunch_start_minute, row.lunch_end_minute) == (710, 770)
    assert row.break_limit_minutes == 20
    assert row.zep_log_channel_id is None
    assert row.closed_days == []
    assert row.student_dm_enabled is False
    assert (row.slack_alert_kinds_off, row.dm_kinds_off) == ([], [])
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
        {"entry_minute": 1110, "exit_minute": 1120},  # 정상 입실 마감(시작 + 10분)이 종료
        {"exit_minute": 1441},
        {"lunch_start_minute": 770, "lunch_end_minute": 770},
        {"break_limit_minutes": 9},
        {"break_limit_minutes": 31},
        {"closed_days": [date(2026, 1, 1)] * 367},
        {"revision": -1},
        {"slack_alert_kinds_off": ["QR_MISSING"]},  # DM 종류 (T87 ①)
        {"dm_kinds_off": ["NON_PARTICIPATION"]},  # Slack 종류
        {"dm_kinds_off": ["NOPE"]},
    ],
)
async def test_settings_checks(overrides: dict[str, Any]) -> None:
    with pytest.raises(IntegrityError):
        await _settings(**overrides)


async def test_settings_accept_every_kind() -> None:
    row = await _settings(
        dm_kinds_off=[k.value for k in DmKind],
        slack_alert_kinds_off=[k.value for k in SlackAlertKind],
    )
    assert len(row.dm_kinds_off) == 11  # 경고 확정·외출 예정(T88)·미퇴실(T89) 포함
    assert len(row.slack_alert_kinds_off) == 6  # 종료 요약·미퇴실 공유 포함 (T89)


async def test_bootcamp_attendance_channel_column() -> None:
    cohort = await create_cohort()
    await BootcampModel.filter(id=cohort.bootcamp_id).update(attendance_slack_channel_id="C0ALERT1")
    row = await BootcampModel.get(id=cohort.bootcamp_id)
    assert row.attendance_slack_channel_id == "C0ALERT1"


DAY = date(2026, 12, 2)


async def _student() -> tuple[Any, Any]:
    """(기수 id, 수강생 id)"""
    cohort_id = (await create_cohort()).id
    student = make_student(cohort_id=cohort_id)
    await TortoiseStudentRepository().add(student)
    return cohort_id, student.id


async def _day(**overrides: Any) -> AttendanceDayModel:
    if "student_id" not in overrides:
        overrides["cohort_id"], overrides["student_id"] = await _student()
    values: dict[str, Any] = {"attend_date": DAY}
    values.update(overrides)
    return await AttendanceDayModel.create(**values)


async def _break(owner: tuple[Any, Any], **overrides: Any) -> AttendanceBreakModel:
    values: dict[str, Any] = {
        "cohort_id": owner[0],
        "student_id": owner[1],
        "attend_date": DAY,
        "kind": BreakKind.CAMERA_OFF,
        "started_at": NOW,
    }
    values.update(overrides)
    return await AttendanceBreakModel.create(**values)


async def _history(owner: tuple[Any, Any], **overrides: Any) -> AttendanceHistoryModel:
    values: dict[str, Any] = {
        "cohort_id": owner[0],
        "student_id": owner[1],
        "attend_date": DAY,
        "type": HistoryType.READY,
        "occurred_at": NOW,
    }
    values.update(overrides)
    return await AttendanceHistoryModel.create(**values)


async def test_day_keeps_hrd_and_zep_totals_one_per_student_date() -> None:
    day = await _day(
        hrd_entry_minute=592,
        hrd_status_code="01",
        hrd_status_name="출석",
        hrd_first_fetched_at=NOW,
        hrd_fetched_at=NOW,
        daily_break_limit_minutes=80,
        break_minutes=95,
        non_participation_minutes=15,
    )
    await day.refresh_from_db()
    assert (day.hrd_entry_minute, day.hrd_status_code) == (592, "01")
    assert (day.daily_break_limit_minutes, day.break_minutes, day.non_participation_minutes) == (
        80,
        95,
        15,
    )
    cohort_id, student_id = day.cohort_id, day.student_id  # type: ignore[attr-defined]
    with pytest.raises(IntegrityError):
        await _day(cohort_id=cohort_id, student_id=student_id)
    blank = await _day(cohort_id=cohort_id, student_id=student_id, attend_date=date(2026, 12, 3))
    await blank.refresh_from_db()
    assert (blank.daily_break_limit_minutes, blank.break_minutes) == (None, 0)


@pytest.mark.parametrize(
    "overrides",
    [
        {"hrd_entry_minute": 1440},
        {"hrd_exit_minute": -1},
        {"hrd_fetched_at": NOW},  # 처음 조회 시각 없이 마지막 조회만
        {"daily_break_limit_minutes": -1},
        {"break_minutes": -1},
        {"non_participation_minutes": -1},
    ],
)
async def test_day_checks(overrides: dict[str, Any]) -> None:
    with pytest.raises(IntegrityError):
        await _day(**overrides)


async def test_break_round_trip_and_one_open_per_student() -> None:
    owner = await _student()
    user_id = (await create_employee()).user_id
    row = await _break(
        owner,
        kind=BreakKind.ZEP_EXIT,
        ended_at=NOW.replace(minute=25),
        end_reason=BreakEndReason.RETURNED,
        minutes=25,
        overflow_minutes=5,
        over_limit_at=NOW.replace(minute=20),
        warning_decision=WarningDecision.WARNED,
        warning_reason="반복 초과",
        decided_by_id=user_id,
        decided_at=NOW.replace(minute=40),
        start_message_ts="1764637200.000100",
        start_message_text="[10:00] :door: *AH_07_김오즈* 님이 퇴장했습니다.",
        end_message_ts="1764638700.000200",
        end_message_text="[10:25] :camera: *AH_07_김오즈* 님이 카메라를 켰습니다.",
    )
    await row.refresh_from_db()
    assert (row.end_reason, row.minutes, row.overflow_minutes) == (BreakEndReason.RETURNED, 25, 5)
    assert row.warning_decision is WarningDecision.WARNED
    with pytest.raises(IntegrityError):  # 같은 시작 시각은 하나 (원인이 달라도)
        await _break(owner, ended_at=NOW.replace(minute=30), end_reason=BreakEndReason.RETURNED)
    # 진행 중인 휴식은 수강생마다 하나 (원인 구분 없음, T80 ③)
    await _break(owner, started_at=NOW.replace(minute=30))
    with pytest.raises(IntegrityError):
        await _break(owner, kind=BreakKind.ZEP_EXIT, started_at=NOW.replace(minute=31))


@pytest.mark.parametrize(
    "overrides",
    [
        {"ended_at": NOW.replace(hour=0), "end_reason": BreakEndReason.RETURNED},  # 시작 전
        {"ended_at": NOW.replace(minute=5)},  # 끝났는데 이유 없음
        {"end_reason": BreakEndReason.CLASS_END},  # 진행 중인데 이유
        {"minutes": -1},
        {"minutes": 5, "overflow_minutes": 6},  # 불참 분은 휴식 분 안
        {"overflow_minutes": -1},
        {"over_limit_at": NOW},  # 초과했는데 결정 칸 없음
        {"warning_decision": WarningDecision.PENDING},  # 초과 시각 없이 결정
        {  # 대기인데 결정 시각
            "over_limit_at": NOW,
            "warning_decision": WarningDecision.PENDING,
            "decided_at": NOW,
        },
        {  # 결정 시각 없이 결정한 사람
            "over_limit_at": NOW,
            "warning_decision": WarningDecision.WARNED,
        },
    ],
)
async def test_break_checks(overrides: dict[str, Any]) -> None:
    owner = await _student()
    if overrides.get("warning_decision") is WarningDecision.WARNED:
        overrides["decided_by_id"] = (await create_employee()).user_id
    with pytest.raises(IntegrityError):
        await _break(owner, **overrides)


async def test_break_decider_cleared_when_user_deleted() -> None:
    owner = await _student()
    employee = await create_employee()
    row = await _break(
        owner,
        over_limit_at=NOW,
        warning_decision=WarningDecision.NO_SANCTION,
        warning_reason="수업 중 질문",
        decided_by_id=employee.user_id,
        decided_at=NOW,
    )
    await connections.get("default").execute_query(
        "DELETE FROM employees WHERE user_id = $1", [employee.user_id]
    )
    await connections.get("default").execute_query(
        "DELETE FROM users WHERE id = $1", [employee.user_id]
    )
    await row.refresh_from_db()
    assert row.decided_by_id is None  # type: ignore[attr-defined]
    assert row.decided_at == NOW


async def test_history_once_per_day_types() -> None:
    owner = await _student()
    for type_ in (HistoryType.READY, HistoryType.ABSENCE_TARGET, HistoryType.NO_CHECKOUT):
        await _history(owner, type=type_)
        with pytest.raises(IntegrityError):
            await _history(owner, type=type_, occurred_at=NOW.replace(minute=5))
    await _history(owner, attend_date=date(2026, 12, 3))  # 다른 날은 따로


async def test_history_per_message_and_per_break() -> None:
    owner = await _student()
    await _history(owner, type=HistoryType.ZEP_EXIT, message_ts="1.1")
    await _history(owner, type=HistoryType.ZEP_EXIT, message_ts="1.2")  # 퇴장은 여러 번
    with pytest.raises(IntegrityError):
        await _history(owner, type=HistoryType.ZEP_EXIT, message_ts="1.1")
    await _history(owner, type=HistoryType.ZEP_ENTER, message_ts="1.1")  # 유형이 다르면 따로
    first = await _break(owner, ended_at=NOW, end_reason=BreakEndReason.RETURNED)
    second = await _break(owner, started_at=NOW.replace(minute=30))
    for type_ in (HistoryType.BREAK_START, HistoryType.BREAK_END, HistoryType.BREAK_OVER_LIMIT):
        await _history(owner, type=type_, attendance_break_id=first.id)
        await _history(owner, type=type_, attendance_break_id=second.id)
        with pytest.raises(IntegrityError):  # 휴식마다 하나
            await _history(owner, type=type_, attendance_break_id=first.id)


async def test_history_points_to_same_day_break_only() -> None:
    owner = await _student()
    rest = await _break(owner, kind=BreakKind.ZEP_EXIT)
    await _history(owner, type=HistoryType.BREAK_START, attendance_break_id=rest.id)
    with pytest.raises(IntegrityError):  # 다른 날의 휴식은 가리킬 수 없다
        await _history(
            owner,
            type=HistoryType.BREAK_END,
            attendance_break_id=rest.id,
            attend_date=date(2026, 12, 3),
        )
    other = await _student()
    with pytest.raises(IntegrityError):  # 다른 수강생의 휴식도
        await _history(other, type=HistoryType.BREAK_END, attendance_break_id=rest.id)
    with pytest.raises(IntegrityError):  # 히스토리가 걸린 휴식은 지울 수 없다
        await AttendanceBreakModel.filter(id=rest.id).delete()


async def test_presence_one_per_student_and_camera_needs_online() -> None:
    cohort_id, student_id = await _student()
    row = await AttendancePresenceModel.create(
        cohort_id=cohort_id, student_id=student_id, online=True, camera_on=True, ready_at=NOW
    )
    await row.refresh_from_db()
    assert (row.online, row.camera_on, row.ready_at) == (True, True, NOW)
    with pytest.raises(IntegrityError):
        await AttendancePresenceModel.create(cohort_id=cohort_id, student_id=student_id)
    other_cohort, other_student = await _student()
    with pytest.raises(IntegrityError):  # 카메라는 접속한 동안만
        await AttendancePresenceModel.create(
            cohort_id=other_cohort, student_id=other_student, online=False, camera_on=True
        )


@pytest.mark.parametrize(
    ("table", "column", "value"),
    [
        ("attendance_breaks", "kind", "AWAY"),
        ("attendance_breaks", "end_reason", "SLEEP"),
        ("attendance_breaks", "warning_decision", "MAYBE"),
        ("attendance_histories", "type", "SLEEP"),
        ("attendance_histories", "type", "FIRST_ENTRY"),  # T84에서 없앤 유형
        ("attendance_histories", "type", "EARLY_EXIT"),
    ],
)
async def test_record_enum_checks(table: str, column: str, value: str) -> None:
    owner = await _student()
    if table == "attendance_breaks":
        closed = await _break(
            owner,
            ended_at=NOW,
            end_reason=BreakEndReason.RETURNED,
            over_limit_at=NOW,
            warning_decision=WarningDecision.PENDING,
        )
        row_id = closed.id
    else:
        row_id = (await _history(owner)).id
    with pytest.raises(IntegrityError):
        await connections.get("default").execute_query(
            f'UPDATE {table} SET "{column}" = $1 WHERE id = $2', [value, row_id]
        )


async def _delivery(**overrides: Any) -> AttendanceDeliveryModel:
    kind = overrides.pop("kind", DeliveryKind.STUDENT_DM)
    cohort_id = overrides.pop("cohort_id", None)
    values: dict[str, Any] = {
        "id": "a" * 64,
        "kind": kind,
        "delivery_revision": 1,
        "message": {"text": "알림"},
        "due_at": NOW,
    }
    if kind is DeliveryKind.STUDENT_DM:
        owner = (cohort_id, overrides.pop("student_id")) if cohort_id else await _student()
        values |= {
            "cohort_id": owner[0],
            "student_id": owner[1],
            "channel": DeliveryChannel.DISCORD,
        }
    else:
        values |= {
            "cohort_id": cohort_id or (await create_cohort()).id,
            "channel": DeliveryChannel.SLACK,
        }
    values.update(overrides)
    return await AttendanceDeliveryModel.create(**values)


async def test_delivery_defaults_and_idempotent_key() -> None:
    row = await _delivery()
    await row.refresh_from_db()
    assert row.status == DeliveryStatus.PENDING
    assert (row.attempts, row.manual_retries, row.transitions) == (0, 0, [])
    assert (row.update_due_at, row.update_attempts, row.history_id) == (None, 0, None)  # type: ignore[attr-defined]
    with pytest.raises(IntegrityError):
        await _delivery(cohort_id=row.cohort_id, student_id=row.student_id)  # type: ignore[attr-defined]


async def test_history_alert_needs_history_and_follows_its_deletion() -> None:
    owner = await _student()
    with pytest.raises(IntegrityError):
        await _delivery(cohort_id=owner[0], kind=DeliveryKind.HISTORY_ALERT)
    history = await _history(owner, type=HistoryType.DAILY_BREAK_OVER)
    row = await _delivery(cohort_id=owner[0], kind=DeliveryKind.HISTORY_ALERT, history=history)
    await history.delete()
    assert not await AttendanceDeliveryModel.filter(id=row.id).exists()


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("status", "RETRY"),
        ("kind", "ALERT"),  # 원본 구분은 없앴다
        ("kind", "LOG_ALERT"),  # T58에서 HISTORY_ALERT로
        ("kind", "DAILY_SUMMARY"),  # T81에서 아침 요약을 없앴다
        ("update_attempts", -1),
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
                "attendance_issues",  # T54
                "attendance_corrections",  # T82
                "attendance_correction_histories",  # T82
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
