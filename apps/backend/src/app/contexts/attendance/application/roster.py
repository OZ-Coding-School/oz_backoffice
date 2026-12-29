"""출결 수강생 연결: ZEP 닉네임·Discord·일시 감시 제외 (decisions T3·T18·T31·T33, 계획 AT-4).

- ZEP 닉네임은 수강생마다 저장돼 있다(T33). 자동(`auto`)은 학사가 `과정코드_기수(2자리)_이름`
  + 동명이인 A·B·C로 명단에 맞춰 다시 계산하고, 운영진이 직접 정하면 `manual`이다.
- 운영진이 닉네임을 비워 저장하면 자동으로 되돌리고, 지금 값 그대로면 출처를 바꾸지 않는다.
- 닉네임은 기수 안에서 유일하다(대소문자 무시): 다른 수강생의 닉네임과 같으면 409.
- 동명이인 표시(`duplicate_name`): 같은 기수에 같은 이름이 둘 이상이라 자동 닉네임에 A·B·C를
  붙였다는 뜻이다.
- 감시 대상: 수강 중이고 오늘 일시 감시 제외 기간이 아니며 승인된 휴가 날도 아닌 수강생
  (휴가는 자동 감시 제외, VA-3c-2·V18).
"""

import uuid
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal, Protocol

from app.contexts.attendance.application.settings_service import AttendanceCohort
from app.contexts.attendance.domain.schedule import is_paused
from app.core.clock import Clock
from app.shared.errors import BusinessRuleViolation, ConflictError, NotFoundError
from app.shared.time import business_date

NicknameSource = Literal["auto", "manual"]
ExcludedReason = Literal["not_enrolled", "paused", "vacation"]
ENROLLED = "ENROLLED"


@dataclass(frozen=True, slots=True)
class RosterLink:
    zep_nickname: str | None = None
    zep_nickname_source: NicknameSource | None = None
    zep_nickname_changed_at: datetime | None = None  # 자동 닉네임이 바뀐 시각 (읽기용)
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
    hrd_trainee_id: str | None = None  # HRD-Net 훈련생 ID, 명단 동기화가 채움 (T50, 읽기 전용)
    vacation_days: frozenset[date] = frozenset()  # 승인된 휴가 날 (V18, 읽기 전용)


@dataclass(frozen=True, slots=True)
class RosterEntry:
    student: RosterStudent
    duplicate_name: bool  # 동명이인이라 자동 닉네임에 구분자를 붙임
    monitored: bool
    excluded_reason: ExcludedReason | None


@dataclass(frozen=True, slots=True)
class RosterView:
    entries: tuple[RosterEntry, ...]

    @property
    def monitored_count(self) -> int:
        return sum(e.monitored for e in self.entries)

    @property
    def duplicate_name_count(self) -> int:
        return sum(e.duplicate_name for e in self.entries)

    @property
    def no_nickname_count(self) -> int:
        return sum(not e.student.link.zep_nickname for e in self.entries)

    @property
    def hrd_unlinked_count(self) -> int:
        return sum(not e.student.hrd_trainee_id for e in self.entries)


class RosterDirectory(Protocol):
    """`app.composition.attendance_cohorts`가 구현한다."""

    async def cohort(self, cohort_id: uuid.UUID) -> AttendanceCohort | None: ...

    async def roster(self, cohort_id: uuid.UUID) -> list[RosterStudent]: ...

    async def save_roster_link(
        self, student_id: uuid.UUID, link: RosterLink, *, actor_id: uuid.UUID
    ) -> None:
        """닉네임이 None이면 학사가 자동 닉네임을 다시 채운다."""
        ...


def build_entries(students: list[RosterStudent], today: date) -> tuple[RosterEntry, ...]:
    names = Counter(s.name for s in students)
    entries = []
    for s in students:
        excluded: ExcludedReason | None = None
        if s.status != ENROLLED:
            excluded = "not_enrolled"
        elif is_paused(s.link.paused_from, s.link.paused_until, today):
            excluded = "paused"
        elif today in s.vacation_days:
            excluded = "vacation"
        entries.append(
            RosterEntry(
                student=s,
                duplicate_name=names[s.name] > 1,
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
        await self._cohort(cohort_id)
        students = await self._directory.roster(cohort_id)
        return RosterView(entries=build_entries(students, self._today()))

    async def update(
        self,
        cohort_id: uuid.UUID,
        student_id: uuid.UUID,
        link: RosterLink,
        *,
        actor_id: uuid.UUID,
    ) -> RosterEntry:
        await self._cohort(cohort_id)
        students = await self._directory.roster(cohort_id)
        target = next((s for s in students if s.student_id == student_id), None)
        if target is None:
            raise NotFoundError("이 기수의 수강생이 아닙니다.", code="student_not_found")
        nickname = (link.zep_nickname or "").strip() or None
        source: NicknameSource | None = None
        if nickname is not None:
            current = target.link
            source = (
                current.zep_nickname_source
                if nickname == current.zep_nickname and current.zep_nickname_source
                else "manual"
            )
        discord = (link.discord_user_id or "").strip() or None
        reason = (link.pause_reason or "").strip() or None
        if link.paused_from is not None and reason is None:
            raise BusinessRuleViolation(
                "일시 감시 제외 사유를 적어 주세요.", code="invalid_student_attendance"
            )
        for other in students:
            if other.student_id == student_id:
                continue
            other_nickname = other.link.zep_nickname
            if (
                nickname is not None
                and other_nickname is not None
                and nickname.casefold() == other_nickname.casefold()
            ):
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
            zep_nickname_source=source,
            discord_user_id=discord,
            paused_from=link.paused_from,
            paused_until=link.paused_until if link.paused_from else None,
            pause_reason=reason if link.paused_from else None,
        )
        await self._directory.save_roster_link(student_id, saved, actor_id=actor_id)
        entries = build_entries(await self._directory.roster(cohort_id), self._today())
        return next(e for e in entries if e.student.student_id == student_id)

    async def _cohort(self, cohort_id: uuid.UUID) -> AttendanceCohort:
        cohort = await self._directory.cohort(cohort_id)
        if cohort is None:
            raise NotFoundError("기수를 찾을 수 없습니다.", code="cohort_not_found")
        return cohort

    def _today(self) -> date:
        return business_date(self._clock.now())
