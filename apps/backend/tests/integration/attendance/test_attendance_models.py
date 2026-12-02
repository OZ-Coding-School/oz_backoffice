"""출결 감시 테이블과 기존 테이블 칸 추가의 DB 제약 (decisions T3·T4·T14, 마이그레이션 43)."""

from datetime import UTC, date, datetime
from typing import Any

import pytest
from tortoise import connections
from tortoise.exceptions import IntegrityError

from app.contexts.academy.infrastructure.models import StudentModel
from app.contexts.academy.infrastructure.repositories import TortoiseStudentRepository
from app.contexts.attendance.domain.enums import (
    DEFAULT_ABSENCE_MESSAGE,
    AttendanceStatus,
    DeliveryChannel,
    DeliveryKind,
    DeliveryStatus,
    DiscordMode,
)
from app.contexts.attendance.infrastructure.models import (
    AttendanceCohortStateModel,
    AttendanceDailyReportModel,
    AttendanceDeliveryModel,
    AttendanceInboxEventModel,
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


async def test_settings_defaults_follow_original() -> None:
    row = await _settings()
    await row.refresh_from_db()
    assert row.status == AttendanceStatus.DRAFT
    assert (row.monitoring_enabled, row.notifications_enabled) == (False, False)
    assert row.class_days == [1, 2, 3, 4, 5]
    assert (row.class_start_minute, row.class_end_minute) == (600, 1130)
    assert (row.lunch_start_minute, row.lunch_end_minute) == (710, 770)
    assert row.camera_on_confirm_minutes == 3
    assert row.zep_channel_ids == row.notice_channel_ids == row.closed_days == []
    assert row.discord_mode == DiscordMode.OFF
    assert row.cooldown_minutes == 60
    assert row.absence_message == DEFAULT_ABSENCE_MESSAGE
    assert (row.revision, row.delivery_revision) == (0, 0)


async def test_settings_arrays_round_trip_and_gin_lookup() -> None:
    row = await _settings(
        zep_channel_ids=["C1", "C2"],
        notice_channel_ids=["N1"],
        closed_days=[date(2026, 12, 24)],
        ignored_zep_nicknames=["강사", "녹화"],
    )
    await row.refresh_from_db()
    assert row.closed_days == [date(2026, 12, 24)]
    found = await connections.get("default").execute_query_dict(
        "SELECT cohort_id FROM attendance_settings WHERE zep_channel_ids @> ARRAY[$1]::text[]",
        ["C2"],
    )
    assert [r["cohort_id"] for r in found] == [row.cohort_id]  # type: ignore[attr-defined]


async def test_settings_one_per_cohort() -> None:
    row = await _settings()
    with pytest.raises(IntegrityError):
        await _settings(cohort_id=row.cohort_id)  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    "overrides",
    [
        {"zep_channel_ids": [f"C{i}" for i in range(6)]},
        {"notice_channel_ids": [f"N{i}" for i in range(6)]},
        {"ignored_zep_nicknames": [f"n{i}" for i in range(301)]},
        {"class_days": [1, 8]},
        {"class_days": []},
        {"class_start_minute": 1130, "class_end_minute": 600},
        {"class_end_minute": 1441},
        {"lunch_start_minute": 770, "lunch_end_minute": 770},
        {"camera_on_confirm_minutes": -1},
        {"revision": -1},
    ],
)
async def test_settings_checks(overrides: dict[str, Any]) -> None:
    with pytest.raises(IntegrityError):
        await _settings(**overrides)


@pytest.mark.parametrize(
    ("column", "value"),
    [("status", "RUNNNING"), ("discord_mode", "SMS")],
)
async def test_settings_enum_checks(column: str, value: str) -> None:
    row = await _settings()
    with pytest.raises(IntegrityError):
        await connections.get("default").execute_query(
            f'UPDATE attendance_settings SET "{column}" = $1 WHERE id = $2', [value, row.id]
        )


async def _delivery(**overrides: Any) -> AttendanceDeliveryModel:
    values: dict[str, Any] = {
        "id": "a" * 64,
        "cohort_id": overrides.pop("cohort_id", None) or (await create_cohort()).id,
        "kind": DeliveryKind.ALERT,
        "channel": DeliveryChannel.SLACK,
        "delivery_revision": 1,
        "message": {"stage": "assistant"},
        "due_at": NOW,
    }
    values.update(overrides)
    return await AttendanceDeliveryModel.create(**values)


async def test_delivery_defaults_and_idempotent_key() -> None:
    row = await _delivery()
    await row.refresh_from_db()
    assert row.status == DeliveryStatus.PENDING
    assert (row.attempts, row.manual_retries, row.transitions) == (0, 0, [])
    with pytest.raises(IntegrityError):
        await _delivery(cohort_id=row.cohort_id)  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("status", "RETRY"),
        ("kind", "SMS"),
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


async def test_pipeline_rows() -> None:
    cohort = await create_cohort()
    await AttendanceInboxEventModel.create(
        event_key="e" * 64,
        cohort_id=cohort.id,
        generation="g1",
        channel_id="C1",
        ts="1764637200.000100",
        text="[10:00] 수강생1 님이 입장했습니다.",
        order_key="1764637200000:1764637200.000100:C1:e",
        received_at=NOW,
    )
    with pytest.raises(IntegrityError):  # 같은 이벤트는 한 번만 쌓인다
        await AttendanceInboxEventModel.create(
            event_key="e" * 64,
            cohort_id=cohort.id,
            generation="g1",
            channel_id="C1",
            ts="1",
            text="",
            order_key="x",
            received_at=NOW,
        )
    state = await AttendanceCohortStateModel.create(cohort_id=cohort.id, generation="g1")
    await state.refresh_from_db()
    assert (state.pending_alerts, state.cooldowns, state.history) == ([], {}, {})
    with pytest.raises(IntegrityError):
        await AttendanceCohortStateModel.create(cohort_id=cohort.id, generation="g2")
    report: dict[str, Any] = {
        "generation": "g1",
        "revision": 1,
        "log_version": 3,
        "report": {"users": []},
    }
    await AttendanceDailyReportModel.create(
        cohort_id=cohort.id, report_date=date(2026, 12, 2), **report
    )
    with pytest.raises(IntegrityError):  # 기수·날짜당 하나
        await AttendanceDailyReportModel.create(
            cohort_id=cohort.id, report_date=date(2026, 12, 2), **report
        )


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
    await StudentModel.filter(id=a.id).update(zep_nickname="김오즈", discord_user_id="111")
    await StudentModel.filter(id=c.id).update(zep_nickname="김오즈", discord_user_id="111")
    with pytest.raises(IntegrityError):
        await StudentModel.filter(id=b.id).update(zep_nickname="김오즈")
    with pytest.raises(IntegrityError):
        await StudentModel.filter(id=b.id).update(discord_user_id="111")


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
        "discord_user_id": "123456789012345678",
        "attendance_paused_from": date(2026, 12, 1),
        "attendance_paused_until": date(2026, 12, 3),
        "attendance_pause_reason": "휴가",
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
