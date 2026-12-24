"""출결 히스토리 조회 API (AT-12a·재설계 R-2, decisions T53·T80·T82·T84)."""

import uuid
from datetime import UTC, date, datetime, timedelta

import pytest
from httpx import AsyncClient

from app.cli import create_super_admin
from app.contexts.academy.domain.entities import Cohort, Student
from app.contexts.academy.infrastructure.repositories import TortoiseStudentRepository
from app.contexts.attendance.domain.enums import (
    BreakEndReason,
    BreakKind,
    DeliveryChannel,
    DeliveryKind,
    DeliveryStatus,
    HistoryType,
    WarningDecision,
)
from app.contexts.attendance.domain.state import HistoryDraft, IntervalRow, Presence, SlackRef
from app.contexts.attendance.infrastructure.models import (
    AttendanceBreakModel,
    AttendanceDeliveryModel,
    AttendanceHistoryModel,
)
from app.contexts.attendance.infrastructure.repositories import TortoiseZepRecordStore
from app.contexts.identity.domain.entities import User
from app.contexts.identity.infrastructure.repositories import TortoiseUserRepository
from app.core.config import Settings
from app.core.security import JWTService
from app.shared.time import KST
from tests.factories.academy import create_cohort, make_student
from tests.factories.access import give_permissions
from tests.factories.staff_review import create_applicant

pytestmark = pytest.mark.api

DAY = date(2026, 12, 10)  # 목요일, 기본 일정 · 하루 휴식 80분


def kst(hour: int, minute: int = 0, day: date = DAY) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=KST)


def bearer(settings: Settings, user: User) -> dict[str, str]:
    token, _ = JWTService(settings).encode(str(user.id), "access", now=datetime.now(UTC))
    return {"Authorization": f"Bearer {token}"}


def url(cohort: Cohort, history_id: uuid.UUID | None = None, suffix: str = "") -> str:
    base = f"/api/v1/admin/cohorts/{cohort.id}/attendance/histories"
    return f"{base}/{history_id}{suffix}" if history_id else base


async def _staff(settings: Settings, codes: set[str], cohort: Cohort) -> dict[str, str]:
    user = await create_applicant()
    user.approve(now=datetime.now(UTC))
    await TortoiseUserRepository().save(user)
    await give_permissions(user.id, codes, cohort_ids=(cohort.id,))
    return bearer(settings, user)


async def _student(cohort: Cohort, name: str = "김수강") -> Student:
    student = make_student(cohort_id=cohort.id, name=name)
    await TortoiseStudentRepository().add(student)
    return student


def _interval(kind: BreakKind, start: datetime, minutes: int, **values: object) -> IntervalRow:
    return IntervalRow(
        id=uuid.uuid4(),
        kind=kind,
        started_at=start,
        start=SlackRef("1.1", "시작"),
        ended_at=start + timedelta(minutes=minutes),
        end=SlackRef("2.2", "끝"),
        end_reason=BreakEndReason.RETURNED,
        minutes=minutes,
        **values,  # type: ignore[arg-type]  # 테스트용 키워드
    )


async def _day(student: Student) -> tuple[IntervalRow, IntervalRow]:
    """그날: 09:55 준비, 10:30~11:30 카메라 OFF 60분(1회 초과), 13:59 퇴장 ~ 14:30 복귀 31분
    (14:20부터 1일 80분 초과 → 11분 불참)."""
    camera = _interval(
        BreakKind.CAMERA_OFF,
        kst(10, 30),
        60,
        over_limit_at=kst(10, 50),
        warning_decision=WarningDecision.PENDING,
    )
    exit_ = _interval(BreakKind.ZEP_EXIT, kst(13, 59), 31, overflow_minutes=11)
    draft = HistoryDraft
    await TortoiseZepRecordStore().save_zep(
        student.cohort_id,
        student.id,
        DAY,
        presence=Presence(online=True, online_at=kst(14, 30), ready_at=kst(9, 55)),
        breaks=[camera, exit_],
        histories=[
            draft(HistoryType.ZEP_ENTERED, kst(9, 54), message=SlackRef("0.1", "입장")),
            draft(HistoryType.READY, kst(9, 55)),
            draft(HistoryType.BREAK_START, kst(10, 30), camera.id),
            draft(HistoryType.BREAK_OVER_LIMIT, kst(10, 50), camera.id),
            draft(HistoryType.BREAK_END, kst(11, 30), camera.id),
            draft(HistoryType.BREAK_START, kst(13, 59), exit_.id, SlackRef("3.3", "퇴장")),
            draft(HistoryType.DAILY_BREAK_OVER, kst(14, 20), exit_.id),
            draft(HistoryType.BREAK_END, kst(14, 30), exit_.id, SlackRef("4.4", "카메라 ON")),
        ],
    )
    return camera, exit_


async def _history(student: Student, type_: HistoryType) -> AttendanceHistoryModel:
    row = await AttendanceHistoryModel.filter(student_id=student.id, type=type_).first()
    assert row is not None
    return row


@pytest.fixture
async def admin(settings: Settings) -> dict[str, str]:
    result = await create_super_admin("boss@nextrunners.co.kr", settings=settings)
    return bearer(settings, result.user)


async def test_list_counts_filters_and_cursor(client: AsyncClient, settings: Settings) -> None:
    cohort = await create_cohort("AH", cohort_number=7)
    kim = await _student(cohort)
    await _day(kim)
    reader = await _staff(settings, {"attendance.monitor.read"}, cohort)

    res = await client.get(url(cohort), headers=reader)
    assert res.status_code == 200
    body = res.json()
    assert [i["type"] for i in body["items"]] == [
        "BREAK_END",
        "DAILY_BREAK_OVER",
        "BREAK_START",
        "BREAK_END",
        "BREAK_OVER_LIMIT",
        "BREAK_START",
        "READY",
        "ZEP_ENTERED",
    ]
    assert "counts" not in body  # 묶음은 없다 (T94 ⑥)
    assert body["next_cursor"] is None
    end = body["items"][0]
    assert (end["student_name"], end["message_text"], end["check"], end["deliveries"]) == (
        "김수강",
        "카메라 ON",
        None,
        [],
    )
    assert end["interval"] == {
        "id": end["interval"]["id"],
        "kind": "ZEP_EXIT",
        "started_at": "2026-12-10T04:59:00Z",
        "ended_at": "2026-12-10T05:30:00Z",
        "end_reason": "RETURNED",
        "returned_by": None,
        "minutes": 31,
        "overflow_minutes": 11,
        "over_limit_at": None,
        "warning_decision": None,
    }

    typed = await client.get(
        url(cohort), params=[("type", "READY"), ("type", "ZEP_ENTERED")], headers=reader
    )
    assert [i["type"] for i in typed.json()["items"]] == ["READY", "ZEP_ENTERED"]
    other_day = await client.get(url(cohort), params={"from": "2026-12-11"}, headers=reader)
    assert other_day.json()["items"] == []

    first = await client.get(url(cohort), params={"limit": 5}, headers=reader)
    cursor = first.json()["next_cursor"]
    assert cursor == first.json()["items"][-1]["id"]
    rest = await client.get(url(cohort), params={"limit": 5, "cursor": cursor}, headers=reader)
    assert [i["type"] for i in rest.json()["items"]] == ["BREAK_START", "READY", "ZEP_ENTERED"]
    assert rest.json()["next_cursor"] is None


async def test_detail_and_not_found(client: AsyncClient, admin: dict[str, str]) -> None:
    cohort, other = (
        await create_cohort("AH", cohort_number=7),
        await create_cohort("AI", cohort_number=8),
    )
    kim = await _student(cohort)
    camera, _ = await _day(kim)
    over = await _history(kim, HistoryType.BREAK_OVER_LIMIT)
    res = await client.get(url(cohort, over.id), headers=admin)
    assert res.status_code == 200
    assert res.json()["interval"]["id"] == str(camera.id)
    assert res.json()["interval"]["kind"] == "CAMERA_OFF"
    assert res.json()["interval"]["warning_decision"] == "PENDING"
    assert (res.json()["check"], res.json()["warning_order"]) == ("WARNING_DECISION", None)
    missing = await client.get(url(other, over.id), headers=admin)
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "attendance_history_not_found"


async def test_permissions(client: AsyncClient, settings: Settings) -> None:
    cohort, other = (
        await create_cohort("AH", cohort_number=7),
        await create_cohort("AI", cohort_number=8),
    )
    kim = await _student(cohort)
    await _day(kim)
    reentry = await _history(kim, HistoryType.BREAK_OVER_LIMIT)
    assert (await client.get(url(cohort))).status_code == 401
    reader = await _staff(settings, {"attendance.monitor.read"}, cohort)
    assert (await client.get(url(cohort, reentry.id), headers=reader)).status_code == 200
    elsewhere = await _staff(settings, {"attendance.monitor.manage"}, other)
    assert (await client.get(url(cohort), headers=elsewhere)).status_code == 403


async def test_check_api_is_gone(client: AsyncClient, admin: dict[str, str]) -> None:
    """T82: 히스토리 확인 처리 API를 없앴다 (1회 초과 처리는 R-3에서 Slack 버튼으로)."""
    cohort = await create_cohort("AH", cohort_number=7)
    kim = await _student(cohort)
    await _day(kim)
    reentry = await _history(kim, HistoryType.BREAK_OVER_LIMIT)
    res = await client.post(url(cohort, reentry.id, "/check"), json={}, headers=admin)
    assert res.status_code in (404, 405)


async def test_check_warning_order_and_deliveries(
    client: AsyncClient, admin: dict[str, str]
) -> None:
    """T94 ⑥: 확인 필요·그달 경고 순번(2부터 외출 처리 대상)·보낸 알림을 함께 준다."""
    cohort = await create_cohort("AH", cohort_number=7)
    kim = await _student(cohort)
    camera, _ = await _day(kim)
    earlier = _interval(
        BreakKind.CAMERA_OFF,
        kst(10, 30, day=DAY.replace(day=3)),
        30,
        over_limit_at=kst(10, 50, day=DAY.replace(day=3)),
        warning_decision=WarningDecision.WARNED,
    )
    await TortoiseZepRecordStore().save_zep(
        cohort.id, kim.id, DAY.replace(day=3), presence=None, breaks=[earlier], histories=[]
    )
    await AttendanceBreakModel.filter(id=earlier.id).update(
        decided_at=kst(11, day=DAY.replace(day=3))
    )
    await AttendanceBreakModel.filter(id=camera.id).update(
        warning_decision=WarningDecision.WARNED, decided_at=kst(12)
    )
    over = await _history(kim, HistoryType.BREAK_OVER_LIMIT)
    await AttendanceDeliveryModel.create(
        id="dm-1",
        cohort_id=cohort.id,
        kind=DeliveryKind.STUDENT_DM,
        history_id=over.id,
        student_id=kim.id,
        channel=DeliveryChannel.DISCORD,
        delivery_revision=1,
        message={"notice": "BREAK_OVER_LIMIT", "content": "## [안내]\n본문"},
        status=DeliveryStatus.SENT,
        due_at=kst(10, 50),
        transitions=[
            {"at": kst(10, 50).isoformat(), "status": "PENDING"},
            {"at": kst(10, 51).isoformat(), "status": "SENT"},
        ],
    )
    slack = {
        "text": "1회 휴식 제한 초과 알림",
        "blocks": [{"type": "section", "text": {"type": "mrkdwn", "text": "⚠️ <@U1>"}}],
        "color": "#F59E0B",
        "mention_names": {"U1": "김조교"},
    }
    await AttendanceDeliveryModel.create(
        id="alert-1",
        cohort_id=cohort.id,
        kind=DeliveryKind.HISTORY_ALERT,
        history_id=over.id,
        channel=DeliveryChannel.SLACK,
        delivery_revision=1,
        message={"notice": "BREAK_OVER_LIMIT", "slack": slack},
        status=DeliveryStatus.SENT,
        due_at=kst(10, 51),
        transitions=[{"at": kst(10, 52).isoformat(), "status": "SENT"}],
    )
    res = await client.get(url(cohort, over.id), headers=admin)
    body = res.json()
    assert (body["check"], body["warning_order"]) == ("WARNING_DECISION", 2)
    # 단건 조회는 보낸 문구까지 (T96)
    assert body["deliveries"] == [
        {
            "kind": "STUDENT_DM",
            "notice": "BREAK_OVER_LIMIT",
            "status": "SENT",
            "sent_at": "2026-12-10T01:51:00Z",
            "slack": None,
            "dm_content": "## [안내]\n본문",
        },
        {
            "kind": "HISTORY_ALERT",
            "notice": "BREAK_OVER_LIMIT",
            "status": "SENT",
            "sent_at": "2026-12-10T01:52:00Z",
            "slack": slack,
            "dm_content": None,
        },
    ]
    # 목록은 문구 없이 종류·상태·시각만
    listed_over = await client.get(url(cohort), params={"type": "BREAK_OVER_LIMIT"}, headers=admin)
    (over_item,) = listed_over.json()["items"]
    assert [(d["kind"], d["slack"], d["dm_content"]) for d in over_item["deliveries"]] == [
        ("STUDENT_DM", None, None),
        ("HISTORY_ALERT", None, None),
    ]
    absence = await AttendanceHistoryModel.create(
        cohort_id=cohort.id,
        student_id=kim.id,
        attend_date=DAY,
        type=HistoryType.ABSENCE_TARGET,
        occurred_at=kst(15),
    )
    listed = await client.get(url(cohort), params={"type": "ABSENCE_TARGET"}, headers=admin)
    (item,) = listed.json()["items"]
    assert (item["id"], item["check"], item["deliveries"]) == (str(absence.id), "HRD_CHECK", [])
