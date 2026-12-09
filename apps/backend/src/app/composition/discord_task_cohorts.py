"""봇 작업의 대상 기수 정보 (decisions G5·G14): 과정 이름·코드, 기수 일정, 기수 서버 ID."""

import uuid
from collections.abc import Iterable

from app.contexts.academy.domain.entities import Cohort
from app.contexts.academy.infrastructure.repositories import (
    TortoiseBootcampRepository,
    TortoiseCohortRepository,
)
from app.contexts.discord.application.bot_tasks import TaskCohort
from app.contexts.discord.domain.schedule import CohortSchedule


class DiscordTaskCohortsComposer:
    async def get_many(self, cohort_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, TaskCohort]:
        cohorts = await TortoiseCohortRepository().list_by_ids(set(cohort_ids))
        return {c.id: c for c in await self._views(cohorts)}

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
