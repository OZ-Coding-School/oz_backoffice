"""수료생 서버 역할부여 규칙 (decisions G11·G22, 계획 DB-11b, 원본 봇 `alumni_role_automation.py`).

- 명단은 취업운영시트 대신 우리 수강생 명단(G22): 수료 계열(조기취업 제외) 등록 →
  닉네임 `과정코드_기수 2자리_이름`. 취업산정이 끝났으면(기수 종료일 + 6개월이 지남) 도약반,
  아니면 집중반.
- 일치한 멤버: 수료생·`<과정 코드> 수료생`·집중반/도약반을 붙이고, 반대 상태·예전 과정 역할·
  예전 과정 기수 수료생 역할을 뗀다. 대기자 역할은 붙이거나 떼지 않는다(G11).
- 대상(target)은 역할 변경이 필요한 멤버만 센다: 일치한 멤버는 바꿀 역할이 있을 때,
  명단에 없거나 닉네임 규칙을 어긴 멤버는 아직 수료생 역할이 없을 때.
"""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Protocol

from app.contexts.discord.domain.role_automation import (
    RoleUpdateResult,
    format_members,
)

GRADUATE_ROLE = "수료생"
IN_PROGRESS_ROLE = "집중반"  # 취업산정 중
FINISHED_ROLE = "도약반"  # 취업산정 끝
STATUS_ROLES = frozenset({GRADUATE_ROLE, IN_PROGRESS_ROLE, FINISHED_ROLE})
NON_TARGET_ROLES = frozenset({"운영자", "관리자", "기업담당자", "직행", "멘토"})
# 예전 과정 역할 (원본 OZ_NEXT_CONFIG_MAP의 role) — `<과정 코드> 수료생`으로 바꾸며 뗀다
LEGACY_COURSE_ROLES = frozenset(
    {
        "헬스케어",
        "AI리더",
        "백엔드",
        "사업개발",
        "BX",
        "CEO",
        "프론트",
        "풀스택",
        "게임개발",
        "창업가",
        "MVP",
        "PD",
        "UD",
    }
)
LEGACY_COHORT_ROLE_REGEX = re.compile(r"^[A-Z]+ [0-9]+기 수료생$")  # 예: AH 6기 수료생
COURSE_ROLE_REGEX = re.compile(r"^(?P<course>[A-Z]+) 수료생$")
EMPLOYMENT_PERIOD_MONTHS = 6  # 취업산정 기간: 기수 종료일부터 (G22)

GUIDE_DOCS_LINK = (
    "https://legend-palm-1f1.notion.site/2bccaf5650aa80a99228cfb7de54baeb?source=copy_link"
)
NICKNAME_NOTIFICATION_MESSAGE = f"""## [오즈 코딩스쿨 수료생 디스코드 서버 닉네임 변경 요청]
안녕하세요! 오즈코딩스쿨입니다!
현재 수료생 디스코드 서버(OZ.NEXT)의 닉네임이 지정된 형식과 일치하지 않습니다.
원활한 취업 정보 공유를 위해서 닉네임 컨벤션 양식에 맞게 닉네임을 변경해주세요!

- 닉네임 컨벤션: 과정 코드\\_기수\\_이름(본명) (예: AH\\_06\\_홍길동)
- 가이드 문서: {GUIDE_DOCS_LINK}
"""

_FAILED_GROUP_TITLES = {
    "grant_failed": "역할 변경에 실패한 멤버",
    "unmatched": "수료생 명단에서 찾을 수 없는 멤버",
    "other_cohort": "다른 과정-기수 닉네임을 사용 중인 멤버",
    "invalid_nickname": "닉네임 컨벤션을 지키지 않은 멤버",
    "dm_failed": "닉네임 안내 DM을 받지 못한 멤버",
}


def course_role_name(course_code: str) -> str:
    return f"{course_code} 수료생"


def add_months(day: date, months: int) -> date:
    """달을 더한다 (그 달에 없는 날이면 말일)."""
    month_index = day.month - 1 + months
    year, month = day.year + month_index // 12, month_index % 12 + 1
    for last in (31, 30, 29, 28):
        try:
            return day.replace(year=year, month=month, day=min(day.day, last))
        except ValueError:
            continue
    raise ValueError(day)  # 도달하지 않음


def employment_finished(cohort_end: date, today: date) -> bool:
    """기수 종료일 + 6개월이 지났으면 취업산정 끝 (G22)."""
    return today > add_months(cohort_end, EMPLOYMENT_PERIOD_MONTHS)


@dataclass(frozen=True, slots=True)
class Graduate:
    course_code: str
    cohort_number: int
    name: str
    finished: bool  # 도약반, 아니면 집중반

    @property
    def nickname(self) -> str:
        return f"{self.course_code}_{self.cohort_number:02d}_{self.name}"


@dataclass(frozen=True, slots=True)
class GraduateRow:
    """수료생 등록 하나 (명단 어댑터가 돌려준다)."""

    course_code: str
    cohort_number: int
    name: str
    cohort_end: date


def graduates_by_nickname(rows: Iterable[GraduateRow], today: date) -> dict[str, Graduate]:
    result: dict[str, Graduate] = {}
    for row in rows:
        name = row.name.strip()
        if not name or not row.course_code:
            continue
        graduate = Graduate(
            course_code=row.course_code,
            cohort_number=row.cohort_number,
            name=name,
            finished=employment_finished(row.cohort_end, today),
        )
        result[graduate.nickname] = graduate
    return result


def role_changes(current: Mapping[str, str], graduate: Graduate) -> tuple[list[str], list[str]]:
    """current {역할 ID: 이름} → (붙일 역할 이름, 뗄 역할 ID). 대기자는 건드리지 않는다(G11)."""
    status, other = (
        (FINISHED_ROLE, IN_PROGRESS_ROLE)
        if graduate.finished
        else (IN_PROGRESS_ROLE, FINISHED_ROLE)
    )
    wanted = [GRADUATE_ROLE, course_role_name(graduate.course_code), status]
    names = set(current.values())
    add = [name for name in wanted if name not in names]
    remove = [
        role_id
        for role_id, name in current.items()
        if name == other or name in LEGACY_COURSE_ROLES or LEGACY_COHORT_ROLE_REGEX.fullmatch(name)
    ]
    return add, remove


def count_alumni_roles(members: Iterable[set[str]]) -> dict[str, Any]:
    """대시보드 수료생 현황: 역할별·과정별 인원. '대기'는 상태 역할이 없는 멤버(G11)."""
    role_counts = {"graduate": 0, "in_progress": 0, "finished": 0, "waiting": 0}
    courses: dict[str, dict[str, int]] = {}
    for names in members:
        role_counts["graduate"] += GRADUATE_ROLE in names
        role_counts["in_progress"] += IN_PROGRESS_ROLE in names
        role_counts["finished"] += FINISHED_ROLE in names
        role_counts["waiting"] += not (names & STATUS_ROLES)
        for name in names:
            if match := COURSE_ROLE_REGEX.fullmatch(name):
                course = courses.setdefault(
                    match["course"], {"graduate": 0, "in_progress": 0, "finished": 0}
                )
                course["graduate"] += 1
                course["in_progress"] += IN_PROGRESS_ROLE in names
                course["finished"] += FINISHED_ROLE in names
    course_counts = [{"course_code": code, **counts} for code, counts in sorted(courses.items())]
    return {"role_counts": role_counts, "course_counts": course_counts}


def build_log_message(result: RoleUpdateResult, now_kst: datetime) -> str:
    lines = [
        f"## [{now_kst.strftime('%Y년 %m월 %d일 %H:%M')}] 수료생 역할 업데이트 내역",
        f"- 역할 변경이 필요한 멤버 수: {result.target_count}",
        f"- 명단과 일치: {len(result.matched)}",
        f"- 역할 변경 성공: {len(result.granted)}",
        f"- 역할 변경 실패: {len(result.grant_failed)}",
        f"- 수료생 명단에 없음: {len(result.unmatched)}",
        f"- 닉네임 컨벤션 미준수 멤버 수: {len(result.invalid_nickname)}",
    ]
    if result.dm_sent is not None:
        lines.append(f"- 닉네임 컨벤션 안내 DM 전송 성공: {result.dm_sent}")
        lines.append(f"- 닉네임 컨벤션 안내 DM 전송 실패: {len(result.dm_failed)}")
    for key, refs in result.failed_groups().items():
        if refs:
            lines.append(f"- {_FAILED_GROUP_TITLES[key]}\n{format_members(refs)}")
    return "\n".join(lines)


class GraduateRoster(Protocol):
    async def graduates(self) -> list[GraduateRow]:
        """수료 계열 등록 전체 (조기취업·지워진 행 제외, G22)."""
        ...
