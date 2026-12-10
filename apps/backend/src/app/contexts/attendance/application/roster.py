"""출결 수강생 연결: ZEP 닉네임·Discord·일시 감시 제외 (decisions T3·T18·T31, 계획 AT-4a).

- ZEP 닉네임 기본값은 `과정코드_기수_이름`이고 저장하지 않고 계산한다. 저장한 닉네임이
  기본값과 같으면 비운다(T18).
- 닉네임은 기수 안에서 유일하다: 다른 수강생의 저장 닉네임 또는 기본값과 같으면 409.
- 동명이인: 수강 중이고 닉네임을 저장하지 않은 수강생끼리 이름이 같으면 기본 닉네임으로
  누구인지 알 수 없다. '동명이인 - ZEP 닉네임 구분 필요'로 표시하고, 닉네임을 저장하면 사라진다.
- 감시 대상: 수강 중이고 오늘 일시 감시 제외 기간이 아닌 수강생.
"""

import uuid
from dataclasses import dataclass, replace
from datetime import date
from typing import Literal, Protocol

from app.contexts.attendance.application.settings_service import AttendanceCohort
from app.core.clock import Clock
from app.shared.errors import BusinessRuleViolation, ConflictError, NotFoundError
from app.shared.time import business_date

NicknameSource = Literal["saved", "default"]
ExcludedReason = Literal["not_enrolled", "paused"]
ENROLLED = "ENROLLED"


@dataclass(frozen=True, slots=True)
class RosterLink:
    zep_nickname: str | None = None
    discord_user_id: str | None = None
    paused_from: date | None = None
    paused_until: date | None = None
    pause_reason: str | None = None


@dataclass(frozen=True, slots=True)
class RosterStudent:
    student_id: uuid.UUID
    name: str
    status: str  # 수강 상태 (EnrollmentStatus 값)
    link: RosterLink


@dataclass(frozen=True, slots=True)
class RosterEntry:
    student: RosterStudent
    default_nickname: str
    nickname: str  # 판정에 쓰는 닉네임 (저장값 또는 기본값)
    nickname_source: NicknameSource
    needs_nickname: bool  # 동명이인 - ZEP 닉네임 구분 필요
    monitored: bool
    excluded_reason: ExcludedReason | None


@dataclass(frozen=True, slots=True)
class RosterView:
    entries: tuple[RosterEntry, ...]

    @property
    def monitored_count(self) -> int:
        return sum(e.monitored for e in self.entries)

    @property
    def needs_nickname_count(self) -> int:
        return sum(e.needs_nickname for e in self.entries)


class RosterDirectory(Protocol):
    """`app.composition.attendance_cohorts`가 구현한다."""

    async def cohort(self, cohort_id: uuid.UUID) -> AttendanceCohort | None: ...

    async def roster(self, cohort_id: uuid.UUID) -> list[RosterStudent]: ...

    async def save_roster_link(
        self, student_id: uuid.UUID, link: RosterLink, *, actor_id: uuid.UUID
    ) -> None: ...


def default_nickname(bootcamp_code: str, cohort_number: int, name: str) -> str:
    return f"{bootcamp_code}_{cohort_number}_{name}"


def is_paused(link: RosterLink, today: date) -> bool:
    if link.paused_from is None or today < link.paused_from:
        return False
    return link.paused_until is None or today <= link.paused_until


def build_entries(
    cohort: AttendanceCohort, students: list[RosterStudent], today: date
) -> tuple[RosterEntry, ...]:
    unsaved_names: dict[str, int] = {}
    for s in students:
        if s.status == ENROLLED and not s.link.zep_nickname:
            unsaved_names[s.name] = unsaved_names.get(s.name, 0) + 1
    entries = []
    for s in students:
        default = default_nickname(cohort.bootcamp_code, cohort.cohort_number, s.name)
        saved = s.link.zep_nickname
        excluded: ExcludedReason | None = None
        if s.status != ENROLLED:
            excluded = "not_enrolled"
        elif is_paused(s.link, today):
            excluded = "paused"
        entries.append(
            RosterEntry(
                student=s,
                default_nickname=default,
                nickname=saved or default,
                nickname_source="saved" if saved else "default",
                needs_nickname=(
                    s.status == ENROLLED and not saved and unsaved_names.get(s.name, 0) > 1
                ),
                monitored=excluded is None,
                excluded_reason=excluded,
            )
        )
    return tuple(entries)


class AttendanceRosterService:
    def __init__(self, *, directory: RosterDirectory, clock: Clock) -> None:
        self._directory = directory
        self._clock = clock

    async def roster(self, cohort_id: uuid.UUID) -> RosterView:
        cohort = await self._cohort(cohort_id)
        students = await self._directory.roster(cohort_id)
        return RosterView(entries=build_entries(cohort, students, self._today()))

    async def update(
        self,
        cohort_id: uuid.UUID,
        student_id: uuid.UUID,
        link: RosterLink,
        *,
        actor_id: uuid.UUID,
    ) -> RosterEntry:
        cohort = await self._cohort(cohort_id)
        students = await self._directory.roster(cohort_id)
        target = next((s for s in students if s.student_id == student_id), None)
        if target is None:
            raise NotFoundError("이 기수의 수강생이 아닙니다.", code="student_not_found")
        default = default_nickname(cohort.bootcamp_code, cohort.cohort_number, target.name)
        nickname = (link.zep_nickname or "").strip() or None
        if nickname == default:
            nickname = None  # 기본값과 같으면 저장하지 않는다 (T18)
        discord = (link.discord_user_id or "").strip() or None
        reason = (link.pause_reason or "").strip() or None
        if link.paused_from is not None and reason is None:
            raise BusinessRuleViolation(
                "일시 감시 제외 사유를 적어 주세요.", code="invalid_student_attendance"
            )
        others = [s for s in students if s.student_id != student_id]
        for other in others:
            other_nickname = other.link.zep_nickname or default_nickname(
                cohort.bootcamp_code, cohort.cohort_number, other.name
            )
            # 다른 수강생의 기본값이 같은 것은 동명이인이라 막지 않는다(저장 닉네임으로 구분)
            if nickname is not None and nickname == other_nickname:
                raise ConflictError(
                    f"같은 기수의 {other.name} 수강생이 이미 쓰는 ZEP 닉네임입니다.",
                    code="attendance_nickname_taken",
                )
            if discord is not None and discord == other.link.discord_user_id:
                raise ConflictError(
                    f"같은 기수의 {other.name} 수강생이 이미 쓰는 Discord 사용자 ID입니다.",
                    code="attendance_discord_taken",
                )
        saved = RosterLink(
            zep_nickname=nickname,
            discord_user_id=discord,
            paused_from=link.paused_from,
            paused_until=link.paused_until if link.paused_from else None,
            pause_reason=reason if link.paused_from else None,
        )
        await self._directory.save_roster_link(student_id, saved, actor_id=actor_id)
        updated = [replace(s, link=saved) if s.student_id == student_id else s for s in students]
        entries = build_entries(cohort, updated, self._today())
        return next(e for e in entries if e.student.student_id == student_id)

    async def _cohort(self, cohort_id: uuid.UUID) -> AttendanceCohort:
        cohort = await self._directory.cohort(cohort_id)
        if cohort is None:
            raise NotFoundError("기수를 찾을 수 없습니다.", code="cohort_not_found")
        return cohort

    def _today(self) -> date:
        return business_date(self._clock.now())
