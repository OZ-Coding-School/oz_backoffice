"""출결 감시 테이블과 기존 테이블 칸의 DB 제약 (decisions T3·T4·T19·T23·T24, 마이그레이션 43·55)."""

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
    DeliveryChannel,
    DeliveryKind,
    DeliveryStatus,
    LogCategory,
    LogStatus,
    ResolutionReason,
    ZepEventType,
)
from app.contexts.attendance.infrastructure.models import (
    AttendanceDeliveryModel,
    AttendanceSettingsModel,
    ZepDailyLogModel,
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


async def _log(**overrides: Any) -> ZepDailyLogModel:
    cohort_id = overrides.pop("cohort_id", None) or (await create_cohort()).id
    if "student_id" not in overrides:
        student = make_student(cohort_id=cohort_id)
        await TortoiseStudentRepository().add(student)
        overrides["student_id"] = student.id
    values: dict[str, Any] = {
        "cohort_id": cohort_id,
        "log_date": date(2026, 12, 2),
        "event_type": ZepEventType.CAMERA,
        "category": LogCategory.NORMAL_BREAK,
        "status": LogStatus.NORMAL,
        "judged_status": LogStatus.NORMAL,
        "started_at": NOW,
    }
    values.update(overrides)
    return await ZepDailyLogModel.create(**values)


async def test_zep_log_round_trip_with_source_messages() -> None:
    row = await _log(
        ended_at=NOW.replace(minute=25),
        break_minutes=25,
        daily_break_minutes=25,
        category=LogCategory.BREAK_OVER_LIMIT,
        status=LogStatus.CHECK_REQUIRED,
        judged_status=LogStatus.CHECK_REQUIRED,
        start_message_ts="1764637200.000100",
        start_message_text="[10:00] :camera: *AH_7_김오즈* 님이 카메라를 껐습니다.",
        end_message_ts="1764638700.000200",
        end_message_text="[10:25] :camera: *AH_7_김오즈* 님이 카메라를 켰습니다.",
    )
    await row.refresh_from_db()
    assert row.ongoing is False
    assert row.start_message_ts == "1764637200.000100"
    assert row.end_message_text is not None
    assert "켰습니다" in row.end_message_text


async def test_zep_log_daily_uniques() -> None:
    first = await _log(event_type=ZepEventType.ATTENDANCE, category=LogCategory.NORMAL_ENTRY)
    same = {
        "cohort_id": first.cohort_id,  # type: ignore[attr-defined]
        "student_id": first.student_id,  # type: ignore[attr-defined]
        "event_type": ZepEventType.ATTENDANCE,
    }
    # 입실은 정상·지각 합쳐 하루 하나, 미입실 하나, 정상 퇴실 하나
    with pytest.raises(IntegrityError):
        await _log(
            **same,
            category=LogCategory.LATE_ENTRY,
            status=LogStatus.CHECK_REQUIRED,
            judged_status=LogStatus.CHECK_REQUIRED,
        )
    await _log(
        **same,
        category=LogCategory.NO_ENTRY,
        status=LogStatus.CHECK_REQUIRED,
        judged_status=LogStatus.CHECK_REQUIRED,
    )
    with pytest.raises(IntegrityError):
        await _log(
            **same,
            category=LogCategory.NO_ENTRY,
            status=LogStatus.CHECK_REQUIRED,
            judged_status=LogStatus.CHECK_REQUIRED,
        )
    await _log(**same, category=LogCategory.NORMAL_EXIT)
    with pytest.raises(IntegrityError):
        await _log(**same, category=LogCategory.NORMAL_EXIT)
    # 조기 퇴실·휴식은 여러 번
    for _ in range(2):
        await _log(
            **same,
            category=LogCategory.EARLY_EXIT,
            status=LogStatus.CHECK_REQUIRED,
            judged_status=LogStatus.CHECK_REQUIRED,
        )
        await _log(**{**same, "event_type": ZepEventType.CAMERA})
    # 다른 날은 따로
    await _log(**same, category=LogCategory.NORMAL_ENTRY, log_date=date(2026, 12, 3))


@pytest.mark.parametrize(
    "overrides",
    [
        {"event_type": ZepEventType.ATTENDANCE, "category": LogCategory.NORMAL_BREAK},
        {"event_type": ZepEventType.CAMERA, "category": LogCategory.NORMAL_ENTRY},
        {"judged_status": LogStatus.RESOLVED},
        {"status": LogStatus.RESOLVED},  # 사유 없이 처리 완료
        {"resolution_reason": ResolutionReason.NETWORK, "resolved_at": NOW},  # 사유만
        {
            "status": LogStatus.RESOLVED,
            "resolution_reason": ResolutionReason.OTHER,
            "resolution_memo": "  ",
            "resolved_at": NOW,
        },
        {"ended_at": NOW.replace(hour=0)},
        {"break_minutes": -1},
        {"daily_break_minutes": -1},
    ],
)
async def test_zep_log_checks(overrides: dict[str, Any]) -> None:
    with pytest.raises(IntegrityError):
        await _log(**overrides)


@pytest.mark.parametrize(
    ("column", "value"),
    [("category", "AWAY"), ("status", "DONE"), ("resolution_reason", "SICK")],
)
async def test_zep_log_enum_checks(column: str, value: str) -> None:
    row = await _log()
    with pytest.raises(IntegrityError):
        await connections.get("default").execute_query(
            f'UPDATE zep_daily_logs SET "{column}" = $1 WHERE id = $2', [value, row.id]
        )


async def test_zep_log_resolved_with_other_memo() -> None:
    row = await _log(
        status=LogStatus.RESOLVED,
        judged_status=LogStatus.ACTION_REQUIRED,
        category=LogCategory.DAILY_BREAK_OVER_LIMIT,
        resolution_reason=ResolutionReason.OTHER,
        resolution_memo="병원 진료",
        resolved_at=NOW,
    )
    assert row.status == LogStatus.RESOLVED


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


async def test_delivery_defaults_idempotent_key_and_log_link() -> None:
    log = await _log()
    row = await _delivery(cohort_id=log.cohort_id, zep_daily_log_id=log.id)  # type: ignore[attr-defined]
    await row.refresh_from_db()
    assert row.status == DeliveryStatus.PENDING
    assert (row.attempts, row.manual_retries, row.transitions) == (0, 0, [])
    assert row.resolution_update is None
    with pytest.raises(IntegrityError):
        await _delivery(cohort_id=row.cohort_id)  # type: ignore[attr-defined]
    with pytest.raises(IntegrityError):  # 알림이 걸린 판정 기록은 지울 수 없다
        await ZepDailyLogModel.filter(id=log.id).delete()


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
        [["attendance_inbox_events", "attendance_cohort_states", "attendance_daily_reports"]],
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
    """T3·T13: 명단 동기화(save·save_many)는 출결 칸을 덮어쓰지 않는다."""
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
        "hrd_trainee_id": "T0001",
    }
    await StudentModel.filter(id=student.id).update(**attendance)
    student.name = "이름 바뀜"
    await repo.save(student)
    await repo.save_many([student], now=NOW)
    row = await StudentModel.get(id=student.id)
    assert row.name == "이름 바뀜"
    assert {k: getattr(row, k) for k in attendance} == attendance


async def test_employee_slack_member_id_unique() -> None:
    a, b = await create_employee(), await create_employee()
    await EmployeeModel.filter(id=a.id).update(slack_member_id="U012ABC")
    await EmployeeModel.filter(id=b.id).update(slack_member_id=None)  # 비워 둘 수 있다
    with pytest.raises(IntegrityError):
        await EmployeeModel.filter(id=b.id).update(slack_member_id="U012ABC")
