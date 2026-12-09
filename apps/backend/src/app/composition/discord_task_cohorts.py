"""봇 작업의 대상 기수 정보 (decisions G5·G14): 과정 이름·코드, 기수 일정, 기수 서버 ID."""

import uuid
from collections.abc import Iterable
from datetime import date

from app.contexts.academy.domain.entities import Bootcamp, Cohort
from app.contexts.academy.domain.enums import CohortStatus
from app.contexts.academy.infrastructure.models import CohortModel
from app.contexts.academy.infrastructure.repositories import (
    TortoiseBootcampRepository,
    TortoiseCohortRepository,
)
from app.contexts.discord.application.bot_tasks import TaskCohort
from app.contexts.discord.application.dashboard import DashboardBootcamp
from app.contexts.discord.domain.schedule import CohortSchedule


class DiscordTaskCohortsComposer:
    async def get_many(self, cohort_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, TaskCohort]:
        cohorts = await TortoiseCohortRepository().list_by_ids(set(cohort_ids))
        return {c.id: c for c in await self._views(cohorts)}

    async def list_unfinished(self, today: date) -> list[TaskCohort]:
        """종강일이 오늘 이후인 기수 (보관 제외, 대시보드 DB-10a)."""
        repository = TortoiseCohortRepository()
        rows = await CohortModel.filter(end_date__gte=today).exclude(status=CohortStatus.ARCHIVED)
        return await self._views([repository.to_entity(row) for row in rows])

    async def list_by_bootcamp(self, bootcamp_id: uuid.UUID) -> list[TaskCohort]:
        """이 과정의 기수 전체 (보관 제외, 과정 대시보드 G41)."""
        repository = TortoiseCohortRepository()
        rows = await CohortModel.filter(bootcamp_id=bootcamp_id).exclude(
            status=CohortStatus.ARCHIVED
        )
        return await self._views([repository.to_entity(row) for row in rows])

    async def get_bootcamp(self, bootcamp_id: uuid.UUID) -> DashboardBootcamp | None:
        bootcamp = await TortoiseBootcampRepository().get(bootcamp_id)
        return _bootcamp(bootcamp) if bootcamp else None

    async def bootcamp_names(self, codes: Iterable[str]) -> dict[str, str]:
        """과정 코드 → 과정 이름 (수료생 현황 DB-10b)."""
        wanted = set(codes)
        if not wanted:
            return {}
        return {
            b.code: b.name
            for b in await TortoiseBootcampRepository().list_all()
            if b.code in wanted
        }

    async def _views(self, cohorts: list[Cohort]) -> list[TaskCohort]:
        if not cohorts:
            return []
        bootcamps = {b.id: b for b in await TortoiseBootcampRepository().list_all()}
        result: list[TaskCohort] = []
        for c in cohorts:
            bootcamp = bootcamps.get(c.bootcamp_id)
            result.append(
                TaskCohort(
                    id=c.id,
                    bootcamp_id=c.bootcamp_id,
                    bootcamp_name=bootcamp.name if bootcamp else "",
                    bootcamp_code=bootcamp.code if bootcamp else "",
                    cohort_number=c.cohort_number,
                    schedule=CohortSchedule(
                        start_date=c.start_date,
                        end_date=c.end_date,
                        recruitment_start_date=c.recruitment_start_date,
                    ),
                    discord_guild_id=c.discord_guild_id,
                    crm_base_id=bootcamp.crm_base_id if bootcamp else None,
                )
            )
        return result


def _bootcamp(bootcamp: Bootcamp) -> DashboardBootcamp:
    return DashboardBootcamp(id=bootcamp.id, name=bootcamp.name, code=bootcamp.code)
