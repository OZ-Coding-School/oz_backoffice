"""기수 단계·역할부여 단계·cron 해석 (decisions G5·G14·B17, 원본 cohort_stage·task_status).

- 기수 단계: 종강 다음날부터 종료, 개강일~종강일 진행 중, 개강 전은 모집 시작일 이후면
  모집/베이스캠프(모집 시작일이 없으면 개강 전 전체), 그 전은 준비.
- 역할부여 단계: 모집 시작일(없으면 제한 없음)~개강 전날 = 베이스캠프, 개강일부터 14일 = 과정-기수.
- cron은 Asia/Seoul 기준이다. croniter는 타입 정보가 없어 이 모듈에서만 쓴다.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from enum import StrEnum

from croniter import croniter  # type: ignore[import-untyped]  # 타입 정보 없음 (B17)

from app.contexts.discord.domain.enums import CohortStage
from app.shared.time import KST

COURSE_PHASE_DAYS = 14  # 역할부여 과정-기수 단계: 개강일부터 이 일수 동안 (원본 봇 규칙)
STAGE_ORDER: tuple[CohortStage, ...] = (
    CohortStage.PREPARING,
    CohortStage.RECRUITING,
    CohortStage.IN_PROGRESS,
    CohortStage.FINISHED,
)


class RolePhase(StrEnum):
    BASECAMP = "BASECAMP"  # 베이스캠프 (모집 시작일~개강 전날)
    COURSE = "COURSE"  # 과정-기수 (개강일부터 14일)


@dataclass(frozen=True, slots=True)
class CohortSchedule:
    start_date: date
    end_date: date
    recruitment_start_date: date | None = None


def cohort_stage(schedule: CohortSchedule, today: date) -> CohortStage:
    if today > schedule.end_date:
        return CohortStage.FINISHED
    if today >= schedule.start_date:
        return CohortStage.IN_PROGRESS
    recruiting_from = schedule.recruitment_start_date
    if recruiting_from is None or today >= recruiting_from:
        return CohortStage.RECRUITING
    return CohortStage.PREPARING


def role_phase(schedule: CohortSchedule, today: date) -> RolePhase | None:
    if today < schedule.start_date:
        recruiting_from = schedule.recruitment_start_date
        if recruiting_from is not None and today < recruiting_from:
            return None
        return RolePhase.BASECAMP
    if today < schedule.start_date + timedelta(days=COURSE_PHASE_DAYS):
        return RolePhase.COURSE
    return None


def cron_is_valid(expression: str) -> bool:
    try:
        return bool(croniter.is_valid(expression))
    except (ValueError, TypeError):
        return False


def cron_times(expression: str, after: datetime) -> Iterator[datetime]:
    """after 다음부터의 실행 시각 (식은 서울 기준으로 해석, UTC로 돌려준다)."""
    iterator = croniter(expression, after.astimezone(KST))
    while True:
        at: datetime = iterator.get_next(datetime)
        yield at.astimezone(UTC)
