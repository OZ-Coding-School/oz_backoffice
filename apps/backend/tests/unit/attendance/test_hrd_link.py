"""HRD 훈련생 ↔ 수강생 연결 (AT-7b, decisions T46·T47): 이름 + 생년월일 규칙과 서비스."""

import uuid
from dataclasses import dataclass, field, replace
from datetime import date

import pytest

from app.contexts.attendance.application.hrd_link import HrdLinkService
from app.contexts.attendance.application.roster import RosterLink, RosterStudent
from app.contexts.attendance.domain.hrd_link import (
    LinkStudent,
    LinkTrainee,
    UnlinkedStudent,
    name_key,
    plan_links,
)
from app.integrations.hrd.client import HrdTrainee
from app.shared.errors import ConflictError, NotFoundError, ServiceUnavailableError

pytestmark = pytest.mark.unit

BIRTH = date(2000, 1, 1)
OTHER = date(1999, 5, 5)


def s(name: str, birth: date | None = BIRTH, linked: str | None = None) -> LinkStudent:
    return LinkStudent(uuid.uuid4(), name, birth, linked)


def test_name_key_ignores_spaces_and_case() -> None:
    assert name_key(" 김 오즈 ") == name_key("김오즈")
    assert name_key("Kim OZ") == name_key("kimoz")


def test_plan_links_unique_match_only() -> None:
    kim, lee, park = s("김 오즈"), s("이오즈", OTHER), s("박오즈", None)
    hong_a, hong_b = s("홍길동"), s("홍길동")
    choi = s("최오즈")
    manual = s("정오즈", linked="9")
    plan = plan_links(
        [kim, lee, park, hong_a, hong_b, choi, manual],
        [
            LinkTrainee("1", "김오즈", BIRTH),
            LinkTrainee("2", "이오즈", OTHER),
            LinkTrainee("3", "홍길동", BIRTH),
            LinkTrainee("4", "최오즈", OTHER),  # 생년월일이 다름
            LinkTrainee("5", "박오즈", None),
            LinkTrainee("9", "정오즈", BIRTH),  # 이미 수동 연결
        ],
    )
    assert plan.links == ((kim.student_id, "1"), (lee.student_id, "2"))
    assert plan.already_linked == 1
    assert plan.unlinked == (
        UnlinkedStudent(park.student_id, "no_birth_date"),
        UnlinkedStudent(hong_a.student_id, "ambiguous"),
        UnlinkedStudent(hong_b.student_id, "ambiguous"),
        UnlinkedStudent(choi.student_id, "not_found"),
    )
    assert plan.hrd_only == ("3", "4", "5")


def test_plan_links_two_trainees_same_key_ambiguous() -> None:
    kim = s("김오즈")
    plan = plan_links([kim], [LinkTrainee("1", "김오즈", BIRTH), LinkTrainee("2", "김오즈", BIRTH)])
    assert plan.links == ()
    assert plan.unlinked == (UnlinkedStudent(kim.student_id, "ambiguous"),)
    assert plan.hrd_only == ("1", "2")


def test_plan_links_taken_trainee_not_reused() -> None:
    manual, kim = s("다른이름", linked="1"), s("김오즈")
    plan = plan_links([manual, kim], [LinkTrainee("1", "김오즈", BIRTH)])
    assert plan.links == ()
    assert plan.unlinked == (UnlinkedStudent(kim.student_id, "not_found"),)
    assert plan.hrd_only == ()


TRAINEES = [
    HrdTrainee("1", "김오즈", BIRTH, "훈련중"),
    HrdTrainee("2", "이오즈", OTHER, "훈련중"),
]


def rs(name: str, birth: date | None = BIRTH, linked: str | None = None) -> RosterStudent:
    return RosterStudent(
        student_id=uuid.uuid4(),
        name=name,
        status="ENROLLED",
        link=RosterLink(hrd_trainee_id=linked),
        birth_date=birth,
    )


@dataclass
class FakeDirectory:
    students: list[RosterStudent]
    course: tuple[str, int] | None = ("AIG001", 7)
    ongoing: list[uuid.UUID] = field(default_factory=list)
    saved: list[tuple[list[tuple[uuid.UUID, str | None]], uuid.UUID | None]] = field(
        default_factory=list
    )

    async def hrd_course(self, cohort_id: uuid.UUID) -> tuple[str, int] | None:
        return self.course

    async def roster(self, cohort_id: uuid.UUID) -> list[RosterStudent]:
        return list(self.students)

    async def set_hrd_trainee_ids(
        self, changes: list[tuple[uuid.UUID, str | None]], *, actor_id: uuid.UUID | None
    ) -> None:
        self.saved.append((changes, actor_id))
        ids = dict(changes)
        self.students = [
            replace(x, link=replace(x.link, hrd_trainee_id=ids[x.student_id]))
            if x.student_id in ids
            else x
            for x in self.students
        ]

    async def ongoing_cohort_ids(self) -> list[uuid.UUID]:
        return self.ongoing


@dataclass
class FakeSource:
    rows: list[HrdTrainee]
    calls: list[tuple[str, int]] = field(default_factory=list)
    fail: bool = False

    async def trainees(self, course_id: str, degree: int) -> list[HrdTrainee]:
        self.calls.append((course_id, degree))
        if self.fail:
            raise ServiceUnavailableError("x", code="hrd_unavailable")
        return list(self.rows)


COHORT = uuid.uuid4()
ACTOR = uuid.uuid4()


async def test_auto_link_saves_and_reports() -> None:
    kim, nobody = rs("김오즈"), rs("최오즈")
    directory, source = FakeDirectory([kim, nobody]), FakeSource(TRAINEES)
    result = await HrdLinkService(directory=directory, source=source).auto_link(
        COHORT, actor_id=ACTOR
    )
    assert source.calls == [("AIG001", 7)]
    assert directory.saved == [([(kim.student_id, "1")], ACTOR)]
    assert (result.linked, result.already_linked) == (1, 0)
    assert [(u.name, u.reason) for u in result.unlinked] == [("최오즈", "not_found")]
    assert [t.trainee_id for t in result.hrd_only] == ["2"]

    again = await HrdLinkService(directory=directory, source=source).auto_link(
        COHORT, actor_id=None
    )
    assert (again.linked, again.already_linked) == (0, 1)


async def test_trainees_marks_linked_student() -> None:
    kim = rs("김오즈", linked="1")
    views = await HrdLinkService(
        directory=FakeDirectory([kim]), source=FakeSource(TRAINEES)
    ).trainees(COHORT)
    assert [(v.trainee_id, v.student_id) for v in views] == [("1", kim.student_id), ("2", None)]


async def test_set_link_rules() -> None:
    kim, lee = rs("김오즈", linked="1"), rs("이오즈")
    directory, source = FakeDirectory([kim, lee]), FakeSource(TRAINEES)
    service = HrdLinkService(directory=directory, source=source)

    with pytest.raises(NotFoundError) as e:
        await service.set_link(COHORT, uuid.uuid4(), "2", actor_id=ACTOR)
    assert e.value.code == "student_not_found"
    with pytest.raises(NotFoundError) as e:
        await service.set_link(COHORT, lee.student_id, "404", actor_id=ACTOR)
    assert e.value.code == "hrd_trainee_not_found"
    with pytest.raises(ConflictError) as c:
        await service.set_link(COHORT, lee.student_id, "1", actor_id=ACTOR)
    assert c.value.code == "attendance_hrd_trainee_taken"

    await service.set_link(COHORT, kim.student_id, "1", actor_id=ACTOR)  # 자기 것은 그대로
    await service.set_link(COHORT, lee.student_id, "2", actor_id=ACTOR)
    calls = len(source.calls)
    await service.set_link(COHORT, kim.student_id, None, actor_id=ACTOR)
    assert len(source.calls) == calls  # 해제는 HRD를 부르지 않는다
    assert directory.saved[-1] == ([(kim.student_id, None)], ACTOR)


async def test_not_configured_and_course_missing() -> None:
    directory = FakeDirectory([rs("김오즈")])
    with pytest.raises(ServiceUnavailableError) as e:
        await HrdLinkService(directory=directory, source=None).trainees(COHORT)
    assert e.value.code == "hrd_not_configured"
    directory.course = None
    with pytest.raises(NotFoundError) as n:
        await HrdLinkService(directory=directory, source=FakeSource(TRAINEES)).auto_link(
            COHORT, actor_id=None
        )
    assert n.value.code == "hrd_course_missing"


async def test_auto_link_ongoing_continues_on_failure() -> None:
    ok, failing = uuid.uuid4(), uuid.uuid4()
    directory = FakeDirectory([rs("김오즈")], ongoing=[failing, ok])
    source = FakeSource(TRAINEES)

    class FlakySource:
        async def trainees(self, course_id: str, degree: int) -> list[HrdTrainee]:
            if not source.calls:
                source.calls.append((course_id, degree))
                raise ServiceUnavailableError("x", code="hrd_unavailable")
            return await source.trainees(course_id, degree)

    results = await HrdLinkService(directory=directory, source=FlakySource()).auto_link_ongoing()
    assert results[failing] == "hrd_unavailable"
    linked = results[ok]
    assert not isinstance(linked, str)
    assert linked.linked == 1
