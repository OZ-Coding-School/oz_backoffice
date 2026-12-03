"""기수 서버 연결 (decisions G4, 계획 DB-3).

디스코드 › 서버 화면의 기수 연결·해제도 학사와 같은 `cohorts.discord_guild_id`를 바꾼다.
변경은 학사 서비스(`update_cohort`)로 하므로 감사 로그도 학사 규칙
(`academy.cohort.update`)대로 남는다.
"""

import uuid

from tortoise.exceptions import IntegrityError

from app.contexts.academy.application.academy_admin import AcademyAdminService
from app.contexts.academy.domain.entities import Cohort
from app.contexts.academy.infrastructure.models import CohortModel
from app.contexts.academy.infrastructure.repositories import (
    TortoiseBootcampRepository,
    TortoiseCohortRepository,
    TortoiseHrdNetBootcampCohortRepository,
    TortoiseHrdNetBootcampRepository,
)
from app.contexts.audit.application.recorder import AuditRecorder
from app.contexts.discord.application.guilds import GuildCohort
from app.core.uow import UnitOfWork
from app.shared.errors import ConflictError


class DiscordCohortLinksComposer:
    def __init__(self, audit: AuditRecorder) -> None:
        self._audit = audit

    async def by_guild_ids(self, guild_ids: list[str]) -> dict[str, GuildCohort]:
        if not guild_ids:
            return {}
        rows = await CohortModel.filter(discord_guild_id__in=guild_ids)
        repository = TortoiseCohortRepository()
        cohorts = [repository.to_entity(row) for row in rows]
        views = await self._views(cohorts)
        return {v.discord_guild_id: v for v in views if v.discord_guild_id}

    async def get(self, cohort_id: uuid.UUID) -> GuildCohort | None:
        cohort = await TortoiseCohortRepository().get(cohort_id)
        if cohort is None:
            return None
        return (await self._views([cohort]))[0]

    async def set_guild(
        self, cohort_id: uuid.UUID, guild_id: str | None, *, actor_id: uuid.UUID
    ) -> None:
        service = AcademyAdminService(
            hrd_bootcamps=TortoiseHrdNetBootcampRepository(),
            hrd_cohorts=TortoiseHrdNetBootcampCohortRepository(),
            bootcamps=TortoiseBootcampRepository(),
            cohorts=TortoiseCohortRepository(),
            audit=self._audit,
            uow=UnitOfWork(),
        )
        try:
            await service.update_cohort(
                cohort_id, {"discord_guild_id": guild_id}, actor_id=actor_id
            )
        except IntegrityError as e:  # 동시 요청으로 같은 서버가 다른 기수에 먼저 연결됨
            raise ConflictError("이미 연결된 서버입니다.", code="guild_already_connected") from e

    async def _views(self, cohorts: list[Cohort]) -> list[GuildCohort]:
        bootcamps = {b.id: b for b in await TortoiseBootcampRepository().list_all()}
        views = []
        for c in cohorts:
            bootcamp = bootcamps.get(c.bootcamp_id)
            views.append(
                GuildCohort(
                    id=c.id,
                    bootcamp_id=c.bootcamp_id,
                    bootcamp_name=bootcamp.name if bootcamp else "",
                    bootcamp_code=bootcamp.code if bootcamp else "",
                    cohort_number=c.cohort_number,
                    discord_guild_id=c.discord_guild_id,
                )
            )
        return views
