"""수강생 출결 연결 칸 (AT-4a·AT-4c, decisions T3·T33): 저장·감사 로그·동기화가 덮어쓰지 않음·
기수 안 유일·ZEP 닉네임 자동 채우기."""

from datetime import UTC, date, datetime

import pytest
from tortoise.exceptions import IntegrityError

from app.contexts.academy.application.student_attendance import StudentAttendanceService
from app.contexts.academy.application.zep_nicknames import ZepNicknameRefresher
from app.contexts.academy.domain.entities import StudentAttendanceLink
from app.contexts.academy.domain.enums import ZepNicknameSource
from app.contexts.academy.infrastructure.models import StudentModel
from app.contexts.academy.infrastructure.repositories import (
    TortoiseBootcampRepository,
    TortoiseCohortRepository,
    TortoiseStudentRepository,
)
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
    zep_nickname_source=ZepNicknameSource.MANUAL,
    discord_user_id="123456789012345678",
    paused_from=date(2026, 12, 10),
    pause_reason="병가",
)


def refresher() -> ZepNicknameRefresher:
    clock = FixedClock(NOW)
    return ZepNicknameRefresher(
        students=TortoiseStudentRepository(),
        cohorts=TortoiseCohortRepository(),
        bootcamps=TortoiseBootcampRepository(),
        audit=AuditRecorder(TortoiseAuditLogRepository(), clock),
        clock=clock,
    )


def service() -> StudentAttendanceService:
    return StudentAttendanceService(
        students=TortoiseStudentRepository(),
        nicknames=refresher(),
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
        "zep_nickname_source": None,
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
            b.id,
            StudentAttendanceLink(
                zep_nickname=LINK.zep_nickname, zep_nickname_source=ZepNicknameSource.MANUAL
            ),
            actor_id=actor.id,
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
        {"zep_nickname": "닉"},  # 출처 없음
        {"zep_nickname_source": ZepNicknameSource.AUTO},  # 닉네임 없음
    ):
        with pytest.raises(BusinessRuleViolation):
            StudentAttendanceLink(**bad)


async def nick(student_id: object) -> tuple[str | None, str | None, datetime | None]:
    row = await StudentModel.get(id=student_id)
    return row.zep_nickname, row.zep_nickname_source, row.zep_nickname_changed_at


async def test_auto_nicknames_fill_rename_and_revert() -> None:
    actor = make_user()
    await TortoiseUserRepository().add(actor)
    cohort = await create_cohort("AH", cohort_number=7)
    repo = TortoiseStudentRepository()
    hong1 = make_student(cohort_id=cohort.id, name="홍길동")
    kim = make_student(cohort_id=cohort.id, name="김수강")
    for s in (hong1, kim):
        await repo.add(s)

    async with UnitOfWork():
        assert await refresher().refresh([cohort.id]) == 2
    assert await nick(hong1.id) == ("AH_07_홍길동", "AUTO", None)
    assert await AuditLogModel.filter(action="academy.student.zep_nickname_auto").count() == 0

    # 나중에 같은 이름이 들어오면 기존은 A, 새 사람은 B (값을 서로 바꿔도 유니크가 깨지지 않음)
    hong2 = make_student(cohort_id=cohort.id, name="홍길동")
    await repo.add(hong2)
    async with UnitOfWork():
        assert await refresher().refresh([cohort.id]) == 2
        assert await refresher().refresh([cohort.id]) == 0  # 멱등
    assert await nick(hong1.id) == ("AH_07_홍길동A", "AUTO", NOW)
    assert await nick(hong2.id) == ("AH_07_홍길동B", "AUTO", None)
    logs = await AuditLogModel.filter(action="academy.student.zep_nickname_auto")
    assert [(log.before, log.after) for log in logs] == [
        ({"zep_nickname": "AH_07_홍길동"}, {"zep_nickname": "AH_07_홍길동A"})
    ]

    # 직접 지정 → 자동으로 되돌리면 바로 다시 채운다
    manual = StudentAttendanceLink(
        zep_nickname="김씨", zep_nickname_source=ZepNicknameSource.MANUAL
    )
    await service().save_link(kim.id, manual, actor_id=actor.id)
    assert await nick(kim.id) == ("김씨", "MANUAL", None)
    await service().save_link(kim.id, StudentAttendanceLink(), actor_id=actor.id)
    assert await nick(kim.id) == ("AH_07_김수강", "AUTO", None)


async def test_source_check_constraint() -> None:
    cohort = await create_cohort()
    student = make_student(cohort_id=cohort.id)
    await TortoiseStudentRepository().add(student)
    with pytest.raises(IntegrityError):
        await StudentModel.filter(id=student.id).update(zep_nickname="닉")
    with pytest.raises(IntegrityError):
        await StudentModel.filter(id=student.id).update(zep_nickname_source="AUTO")


async def test_set_hrd_trainee_ids_audit_and_unique_per_cohort() -> None:
    """HRD 훈련생 ID (AT-7b, T46·T47): 바뀐 행만 감사 로그, 같은 기수 안에서만 유일."""
    cohort, other = await create_cohort(), await create_cohort()
    repo = TortoiseStudentRepository()
    a, b = make_student(cohort_id=cohort.id), make_student(cohort_id=cohort.id)
    c = make_student(cohort_id=other.id)
    for s in (a, b, c):
        await repo.add(s)

    await service().set_hrd_trainee_ids([(a.id, "1"), (c.id, "1")], actor_id=None)
    await service().set_hrd_trainee_ids([(a.id, "1")], actor_id=None)  # 그대로면 건너뜀
    assert await AuditLogModel.filter(action="academy.student.hrd_trainee").count() == 2
    links = await repo.attendance_links([a.id, c.id])
    assert (links[a.id].hrd_trainee_id, links[c.id].hrd_trainee_id) == ("1", "1")

    with pytest.raises(ConflictError) as e:
        await service().set_hrd_trainee_ids([(b.id, "2"), (b.id, "1")], actor_id=None)
    assert e.value.code == "attendance_hrd_trainee_taken"
    assert (await repo.attendance_links([b.id]))[b.id].hrd_trainee_id is None  # 함께 되돌림

    with pytest.raises(NotFoundError):
        await service().set_hrd_trainee_ids([(new_id(), "3")], actor_id=None)
    with pytest.raises(IntegrityError):
        await StudentModel.filter(id=b.id).update(hrd_trainee_id="1")
