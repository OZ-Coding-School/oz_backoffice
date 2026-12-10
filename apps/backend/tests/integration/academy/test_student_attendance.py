"""수강생 출결 연결 칸 (AT-4a, decisions T3): 저장·감사 로그·동기화가 덮어쓰지 않음·기수 안 유일."""

from datetime import UTC, date, datetime

import pytest

from app.contexts.academy.application.student_attendance import StudentAttendanceService
from app.contexts.academy.domain.entities import StudentAttendanceLink
from app.contexts.academy.infrastructure.repositories import TortoiseStudentRepository
from app.contexts.audit.application.recorder import AuditRecorder
from app.contexts.audit.infrastructure.models import AuditLogModel
from app.contexts.audit.infrastructure.repositories import TortoiseAuditLogRepository
from app.contexts.identity.infrastructure.repositories import TortoiseUserRepository
from app.core.clock import FixedClock
from app.core.uow import UnitOfWork
from app.shared.errors import BusinessRuleViolation, ConflictError, NotFoundError
from app.shared.ids import new_id
from tests.factories.academy import create_cohort, make_student
from tests.factories.identity import make_user

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 10, 1, 0, tzinfo=UTC)
LINK = StudentAttendanceLink(
    zep_nickname="AH7_홍길동",
    discord_user_id="123456789012345678",
    paused_from=date(2026, 12, 10),
    pause_reason="병가",
)


def service() -> StudentAttendanceService:
    return StudentAttendanceService(
        students=TortoiseStudentRepository(),
        audit=AuditRecorder(TortoiseAuditLogRepository(), FixedClock(NOW)),
        uow=UnitOfWork(),
    )


async def test_save_link_round_trip_audit_and_sync_keeps_it() -> None:
    actor = make_user()
    await TortoiseUserRepository().add(actor)
    cohort = await create_cohort()
    repo = TortoiseStudentRepository()
    student = make_student(cohort_id=cohort.id, name="홍길동")
    await repo.add(student)

    await service().save_link(student.id, LINK, actor_id=actor.id)
    await service().save_link(student.id, LINK, actor_id=actor.id)  # 같으면 기록하지 않는다
    rows = await service().cohort_roster(cohort.id)
    assert [(s.name, link) for s, link in rows] == [("홍길동", LINK)]
    logs = await AuditLogModel.filter(action="academy.student.attendance")
    assert len(logs) == 1
    assert logs[0].before == {
        "zep_nickname": None,
        "discord_user_id": None,
        "paused_from": None,
        "paused_until": None,
        "pause_reason": None,
    }
    assert logs[0].after is not None
    assert logs[0].after["paused_from"] == "2026-12-10"

    # 명단 동기화의 저장(save_many)은 출결 칸을 건드리지 않는다
    loaded = await repo.get(student.id)
    assert loaded is not None
    await repo.save_many([loaded], now=NOW)
    assert (await repo.attendance_links([student.id]))[student.id] == LINK


async def test_unique_in_cohort_and_validation() -> None:
    actor = make_user()
    await TortoiseUserRepository().add(actor)
    cohort, other_cohort = await create_cohort(), await create_cohort()
    repo = TortoiseStudentRepository()
    a = make_student(cohort_id=cohort.id)
    b = make_student(cohort_id=cohort.id)
    c = make_student(cohort_id=other_cohort.id)
    for s in (a, b, c):
        await repo.add(s)
    await service().save_link(a.id, LINK, actor_id=actor.id)
    await service().save_link(c.id, LINK, actor_id=actor.id)  # 다른 기수는 같아도 된다

    with pytest.raises(ConflictError) as e:
        await service().save_link(
            b.id, StudentAttendanceLink(zep_nickname=LINK.zep_nickname), actor_id=actor.id
        )
    assert e.value.code == "attendance_nickname_taken"
    with pytest.raises(ConflictError) as e:
        await service().save_link(
            b.id, StudentAttendanceLink(discord_user_id=LINK.discord_user_id), actor_id=actor.id
        )
    assert e.value.code == "attendance_discord_taken"
    assert await AuditLogModel.filter(target_id=b.id).count() == 0
    with pytest.raises(NotFoundError):
        await service().save_link(new_id(), LINK, actor_id=actor.id)

    for bad in (
        {"paused_until": date(2026, 12, 1)},
        {"paused_from": date(2026, 12, 2), "paused_until": date(2026, 12, 1), "pause_reason": "x"},
        {"paused_from": date(2026, 12, 2)},
        {"discord_user_id": "abc"},
    ):
        with pytest.raises(BusinessRuleViolation):
            StudentAttendanceLink(**bad)
