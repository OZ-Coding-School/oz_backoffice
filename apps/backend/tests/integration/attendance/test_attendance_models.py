"""출결 테이블과 기존 테이블 칸의 DB 제약 (decisions T3·T4·T19·T24·T43·T54, 마이그레이션 43~61)."""

from datetime import UTC, date, datetime
from typing import Any

import pytest
from tortoise import connections
from tortoise.exceptions import IntegrityError

from app.contexts.academy.infrastructure.models import BootcampModel, StudentModel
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
    ],
)
async def test_settings_checks(overrides: dict[str, Any]) -> None:
    with pytest.raises(IntegrityError):
        await _settings(**overrides)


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
        "type": HistoryType.FIRST_ENTRY,
        "occurred_at": NOW,
    }
    values.update(overrides)
    return await AttendanceHistoryModel.create(**values)


def _pending(**values: Any) -> dict[str, Any]:
    return {"needs_check": True, "check_status": CheckStatus.PENDING, **values}


async def test_day_keeps_only_hrd_and_one_per_student_date() -> None:
    day = await _day(
        hrd_entry_minute=592,
        hrd_status_code="01",
        hrd_status_name="출석",
        hrd_first_fetched_at=NOW,
        hrd_fetched_at=NOW,
    )
    await day.refresh_from_db()
    assert (day.hrd_entry_minute, day.hrd_status_code) == (592, "01")
    cohort_id, student_id = day.cohort_id, day.student_id  # type: ignore[attr-defined]
    with pytest.raises(IntegrityError):
        await _day(cohort_id=cohort_id, student_id=student_id)
    await _day(cohort_id=cohort_id, student_id=student_id, attend_date=date(2026, 12, 3))


@pytest.mark.parametrize(
    "overrides",
    [
        {"hrd_entry_minute": 1440},
        {"hrd_exit_minute": -1},
        {"hrd_fetched_at": NOW},  # 처음 조회 시각 없이 마지막 조회만
    ],
)
async def test_day_checks(overrides: dict[str, Any]) -> None:
    with pytest.raises(IntegrityError):
        await _day(**overrides)


async def test_break_round_trip_and_uniques() -> None:
    owner = await _student()
    row = await _break(
        owner,
        ended_at=NOW.replace(minute=25),
        minutes=25,
        over_limit_seq=2,
        start_message_ts="1764637200.000100",
        start_message_text="[10:00] :camera: *AH_07_김오즈* 님이 카메라를 껐습니다.",
        end_message_ts="1764638700.000200",
        end_message_text="[10:25] :camera: *AH_07_김오즈* 님이 카메라를 켰습니다.",
    )
    await row.refresh_from_db()
    assert (row.minutes, row.over_limit_seq, row.counted_as_break) == (25, 2, False)
    with pytest.raises(IntegrityError):  # 같은 종류·같은 시작 시각은 하나
        await _break(owner, ended_at=NOW.replace(minute=30))
    # 진행 중인 구간은 수강생마다 종류별 하나
    await _break(owner, started_at=NOW.replace(minute=30))
    await _break(owner, kind=BreakKind.ZEP_EXIT, started_at=NOW.replace(minute=31))
    with pytest.raises(IntegrityError):
        await _break(owner, started_at=NOW.replace(minute=40), attend_date=date(2026, 12, 3))


@pytest.mark.parametrize(
    "overrides",
    [
        {"ended_at": NOW.replace(hour=0)},
        {"minutes": -1},
        {"over_limit_seq": 0},
        {"kind": BreakKind.ZEP_EXIT, "over_limit_seq": 1},  # ZEP 퇴실 구간은 1회 제한 밖
        {"counted_as_break": True},  # 휴식 처리는 ZEP 퇴실 구간만
        {"warning_canceled": True, "over_limit_seq": 1},  # 경고 취소면 순번 없음 (T61 ⑤)
    ],
)
async def test_break_checks(overrides: dict[str, Any]) -> None:
    owner = await _student()
    with pytest.raises(IntegrityError):
        await _break(owner, **overrides)


async def test_break_warning_on_counted_exit_only() -> None:
    owner = await _student()
    rest = await _break(owner, kind=BreakKind.ZEP_EXIT, counted_as_break=True, over_limit_seq=1)
    assert rest.warning_canceled is False
    with pytest.raises(IntegrityError):  # 휴식에서 빼려면 경고부터 빼야 한다
        await AttendanceBreakModel.filter(id=rest.id).update(counted_as_break=False)


async def test_history_check_flow() -> None:
    owner = await _student()
    reference = await _history(owner)
    await reference.refresh_from_db()
    assert reference.needs_check is False
    assert reference.check_status is None
    pending = await _history(owner, type=HistoryType.ZEP_LATE_ENTRY, **_pending())
    user_id = (await create_employee()).user_id
    await AttendanceHistoryModel.filter(id=pending.id).update(
        check_status=CheckStatus.DONE,
        check_result=CheckResult.CORRECTION_REQUESTED,
        checked_by_id=user_id,
        checked_at=NOW,
        memo="HRD 지각 정정 요청",
    )
    with pytest.raises(IntegrityError):  # 확인 완료를 결과 없이 되돌릴 수 없다
        await AttendanceHistoryModel.filter(id=pending.id).update(check_status=CheckStatus.PENDING)


@pytest.mark.parametrize(
    "overrides",
    [
        {"needs_check": True},  # 확인 필요인데 상태 없음
        {"check_status": CheckStatus.PENDING},  # 참고인데 상태 있음
        _pending(check_status=CheckStatus.DONE),  # 결과·확인 시각 없이 완료
        _pending(check_status=CheckStatus.DONE, check_result=CheckResult.NO_CORRECTION),
        _pending(check_result=CheckResult.NO_CORRECTION, checked_at=NOW),  # 대기인데 결과
    ],
)
async def test_history_checks(overrides: dict[str, Any]) -> None:
    owner = await _student()
    with pytest.raises(IntegrityError):
        await _history(owner, type=HistoryType.EARLY_EXIT, **overrides)


async def test_history_once_per_day_types() -> None:
    owner = await _student()
    await _history(owner)
    with pytest.raises(IntegrityError):
        await _history(owner, occurred_at=NOW.replace(minute=5))
    await _history(owner, attend_date=date(2026, 12, 3))  # 다른 날은 따로


async def test_history_ready_is_reference_once_per_day() -> None:
    owner = await _student()
    await _history(owner, type=HistoryType.READY)  # 수강 준비 완료 (T55)
    with pytest.raises(IntegrityError):
        await _history(owner, type=HistoryType.READY, occurred_at=NOW.replace(minute=5))


async def test_history_per_message_and_per_break() -> None:
    owner = await _student()
    await _history(owner, type=HistoryType.EXIT, message_ts="1.1")
    await _history(owner, type=HistoryType.EXIT, message_ts="1.2")  # 퇴실은 여러 번
    with pytest.raises(IntegrityError):
        await _history(owner, type=HistoryType.EXIT, message_ts="1.1")
    first, second = (
        await _break(owner, ended_at=NOW),
        await _break(owner, started_at=NOW.replace(minute=30), ended_at=NOW.replace(minute=55)),
    )
    over = {"type": HistoryType.BREAK_OVER_LIMIT}
    await _history(owner, attendance_break_id=first.id, **over)
    await _history(owner, attendance_break_id=second.id, **_pending(**over))
    with pytest.raises(IntegrityError):
        await _history(owner, attendance_break_id=first.id, **over)
    # ZEP 퇴실 제한 초과도 구간마다 하나, 1회 휴식 초과와는 따로 (T61 ②)
    exit_over = {"type": HistoryType.EXIT_OVER_LIMIT}
    await _history(owner, attendance_break_id=first.id, **_pending(**exit_over))
    with pytest.raises(IntegrityError):
        await _history(owner, attendance_break_id=first.id, **_pending(**exit_over))
    await _history(owner, type=HistoryType.MID_EXIT, message_ts="2.1")
    with pytest.raises(IntegrityError):
        await _history(owner, type=HistoryType.MID_EXIT, message_ts="2.1")


async def test_history_low_participation_once_and_followed_result() -> None:
    owner = await _student()
    low = {"type": HistoryType.LOW_PARTICIPATION}
    await _history(owner, **_pending(**low))
    with pytest.raises(IntegrityError):
        await _history(owner, **_pending(**low))
    followed = await _history(
        owner,
        type=HistoryType.EXIT_OVER_LIMIT,
        **_pending(
            check_status=CheckStatus.DONE,
            check_result=CheckResult.EARLY_EXIT_FOLLOWED,
            checked_at=NOW,
        ),
    )
    assert followed.checked_by_id is None  # type: ignore[attr-defined]  # 자동 확인


async def test_history_points_to_same_day_break_only() -> None:
    owner = await _student()
    rest = await _break(owner, kind=BreakKind.ZEP_EXIT, ended_at=NOW.replace(minute=10))
    await _history(owner, type=HistoryType.REENTRY, attendance_break_id=rest.id, **_pending())
    with pytest.raises(IntegrityError):  # 다른 날의 구간은 가리킬 수 없다
        await _history(
            owner,
            type=HistoryType.EARLY_EXIT,
            attendance_break_id=rest.id,
            attend_date=date(2026, 12, 3),
            **_pending(),
        )
    other = await _student()
    with pytest.raises(IntegrityError):  # 다른 수강생의 구간도
        await _history(
            other, type=HistoryType.EARLY_EXIT, attendance_break_id=rest.id, **_pending()
        )
    with pytest.raises(IntegrityError):  # 히스토리가 걸린 구간은 지울 수 없다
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
        ("attendance_histories", "type", "SLEEP"),
        ("attendance_histories", "check_status", "OPEN"),
        ("attendance_histories", "check_result", "SICK"),
    ],
)
async def test_record_enum_checks(table: str, column: str, value: str) -> None:
    owner = await _student()
    if table == "attendance_breaks":
        row_id = (await _break(owner)).id
    else:
        row_id = (await _history(owner, type=HistoryType.EARLY_EXIT, **_pending())).id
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
    history = await _history(owner, type=HistoryType.EARLY_EXIT, **_pending())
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
