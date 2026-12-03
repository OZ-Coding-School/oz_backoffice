"""디스코드 관리 테이블과 기존 테이블 칸 추가의 DB 제약 (decisions G4~G10, 마이그레이션 44)."""

import dataclasses
from datetime import UTC, date, datetime
from typing import Any

import pytest
from tortoise import connections
from tortoise.exceptions import IntegrityError

from app.contexts.academy.infrastructure.models import BootcampModel, CohortModel
from app.contexts.academy.infrastructure.repositories import (
    TortoiseBootcampRepository,
    TortoiseCohortRepository,
)
from app.contexts.discord.domain.enums import (
    BotTaskScheduleType,
    BotTaskType,
    DiscordGuildType,
    ExecutionStatus,
)
from app.contexts.discord.infrastructure.models import (
    DiscordBotExecutionModel,
    DiscordBotTaskModel,
    DiscordGuildModel,
    DiscordGuildTemplateApplicationModel,
    DiscordGuildTemplateModel,
    DiscordMessageTemplateModel,
    DiscordTaskTargetModel,
)
from app.contexts.organization.infrastructure.models import EmployeeModel
from app.contexts.organization.infrastructure.repositories import TortoiseEmployeeRepository
from tests.factories.academy import create_cohort
from tests.factories.organization import create_employee

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 2, 1, 0, tzinfo=UTC)
CRON: dict[str, Any] = {"schedule_type": BotTaskScheduleType.CRON, "cron_expression": "0 * * * *"}


async def _role_task(**overrides: Any) -> DiscordBotTaskModel:
    values: dict[str, Any] = {"name": "역할부여", "task_type": BotTaskType.ROLE_AUTOMATION, **CRON}
    values.update(overrides)
    return await DiscordBotTaskModel.create(**values)


async def _message_task(**overrides: Any) -> DiscordBotTaskModel:
    values: dict[str, Any] = {
        "name": "주간 만족도",
        "task_type": BotTaskType.RESERVATION_MESSAGE,
        "message_body": "${cohort_role} 만족도 조사입니다.",
        "target_channel_name": "공지방",
        **CRON,
    }
    values.update(overrides)
    return await DiscordBotTaskModel.create(**values)


async def _sql(query: str, values: list[Any]) -> None:
    await connections.get("default").execute_query(query, values)


async def test_guild_types_and_unique_id() -> None:
    await DiscordGuildModel.create(discord_guild_id="111", guild_type=DiscordGuildType.ALUMNI)
    with pytest.raises(IntegrityError):  # 같은 서버는 한 번만
        await DiscordGuildModel.create(
            discord_guild_id="111", guild_type=DiscordGuildType.INTERNSHIP
        )
    with pytest.raises(IntegrityError):  # 기수 서버는 cohorts.discord_guild_id (G4)
        await DiscordGuildModel.create(discord_guild_id="222", guild_type=DiscordGuildType.COHORT)


async def test_task_ids_are_integers_and_defaults() -> None:
    first, second = await _role_task(), await _message_task()
    assert isinstance(first.id, int)  # 봇 계약의 정수 ID (G3)
    assert second.id == first.id + 1
    await first.refresh_from_db()
    assert (first.target_type, first.is_active, first.send_immediately) == (
        DiscordGuildType.COHORT,
        True,
        False,
    )


@pytest.mark.parametrize(
    "overrides",
    [
        {"cron_expression": None},  # CRON인데 식 없음
        {"once_scheduled_at": NOW},  # CRON인데 1회 시각
        {"message_body": "본문"},  # 역할부여에 메시지
        {"target_type": DiscordGuildType.ALUMNI},  # 서버 대상인데 서버 없음
        {"send_stages": ["BASECAMP"]},  # 없는 단계 (G5: 4단계)
    ],
)
async def test_role_task_checks(overrides: dict[str, Any]) -> None:
    with pytest.raises(IntegrityError):
        await _role_task(**overrides)


async def test_message_task_checks() -> None:
    with pytest.raises(IntegrityError):  # 메시지 작업인데 본문 없음
        await _message_task(message_body=None)
    cohort = await create_cohort()
    bootcamp = await BootcampModel.get(id=cohort.bootcamp_id)
    with pytest.raises(IntegrityError):  # 템플릿 범위는 과정·기수 중 하나
        await _message_task(template_bootcamp_id=bootcamp.id, template_cohort_id=cohort.id)
    guild = await DiscordGuildModel.create(discord_guild_id="9", guild_type=DiscordGuildType.ALUMNI)
    with pytest.raises(IntegrityError):  # 서버 대상 작업은 역할부여만
        await _message_task(target_type=DiscordGuildType.ALUMNI, guild_id=guild.id)
    stages = await _message_task(send_stages=["RECRUITING", "IN_PROGRESS"])
    await stages.refresh_from_db()
    assert stages.send_stages == ["RECRUITING", "IN_PROGRESS"]


async def test_guild_target_task() -> None:
    guild = await DiscordGuildModel.create(discord_guild_id="5", guild_type=DiscordGuildType.ALUMNI)
    task = await _role_task(target_type=DiscordGuildType.ALUMNI, guild_id=guild.id)
    with pytest.raises(IntegrityError):  # 기수 대상 작업에 서버를 둘 수 없음
        await _role_task(guild_id=guild.id)
    with pytest.raises(IntegrityError):  # 작업이 있는 서버는 지울 수 없음 (해제 409)
        await guild.delete()
    assert task.guild_id == guild.id  # type: ignore[attr-defined]


async def test_targets_and_executions_cascade_and_unique() -> None:
    cohort = await create_cohort()
    task = await _role_task()
    target = await DiscordTaskTargetModel.create(bot_task=task, cohort_id=cohort.id)
    with pytest.raises(IntegrityError):  # 작업·기수당 대상 하나
        await DiscordTaskTargetModel.create(bot_task=task, cohort_id=cohort.id)
    scheduled: dict[str, Any] = {
        "bot_task": task,
        "target": target,
        "cohort_id": cohort.id,
        "scheduled_at": NOW,
    }
    execution = await DiscordBotExecutionModel.create(**scheduled)
    assert (execution.status, execution.attempt) == (ExecutionStatus.PENDING, 1)
    with pytest.raises(IntegrityError):  # 같은 예정 시각은 한 번만
        await DiscordBotExecutionModel.create(**scheduled)
    # 수동 실행(예정 시각 없음)은 여럿이어도 된다
    await DiscordBotExecutionModel.create(bot_task=task, target=target, cohort_id=cohort.id)
    await DiscordBotExecutionModel.create(bot_task=task, target=target, cohort_id=cohort.id)
    await task.delete()  # 작업을 지우면 대상·실행 이력도 지운다
    assert await DiscordTaskTargetModel.all().count() == 0
    assert await DiscordBotExecutionModel.all().count() == 0


async def test_guild_execution_unique_per_schedule() -> None:
    guild = await DiscordGuildModel.create(discord_guild_id="7", guild_type=DiscordGuildType.ALUMNI)
    task = await _role_task(target_type=DiscordGuildType.ALUMNI, guild_id=guild.id)
    await DiscordBotExecutionModel.create(bot_task=task, scheduled_at=NOW)
    with pytest.raises(IntegrityError):
        await DiscordBotExecutionModel.create(bot_task=task, scheduled_at=NOW)


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("status", "EXPIRED"),
        ("execution_by", "BOT"),
        ("failure_reason", "UNKNOWN"),  # PENDING인데 실패 사유
        ("attempt", 0),
    ],
)
async def test_execution_checks(column: str, value: object) -> None:
    cohort = await create_cohort()
    task = await _role_task()
    target = await DiscordTaskTargetModel.create(bot_task=task, cohort_id=cohort.id)
    row = await DiscordBotExecutionModel.create(bot_task=task, target=target, cohort_id=cohort.id)
    with pytest.raises(IntegrityError):
        await _sql(
            f'UPDATE discord_bot_executions SET "{column}" = $1 WHERE id = $2', [value, row.id]
        )


async def test_execution_target_and_cohort_together() -> None:
    cohort = await create_cohort()
    task = await _role_task()
    with pytest.raises(IntegrityError):  # 기수만 있고 대상 없음
        await DiscordBotExecutionModel.create(bot_task=task, cohort_id=cohort.id)


async def test_message_template_scope_and_names() -> None:
    cohort = await create_cohort()
    bootcamp_id = cohort.bootcamp_id
    body: dict[str, Any] = {"body": "안녕하세요"}
    await DiscordMessageTemplateModel.create(name="공지", **body)
    with pytest.raises(IntegrityError):  # 전체 템플릿끼리 이름 고유 (부분 UNIQUE)
        await DiscordMessageTemplateModel.create(name="공지", **body)
    await DiscordMessageTemplateModel.create(name="공지", bootcamp_id=bootcamp_id, **body)
    await DiscordMessageTemplateModel.create(name="공지", cohort_id=cohort.id, **body)
    with pytest.raises(IntegrityError):
        await DiscordMessageTemplateModel.create(name="공지", bootcamp_id=bootcamp_id, **body)
    with pytest.raises(IntegrityError):  # 범위는 하나
        await DiscordMessageTemplateModel.create(
            name="둘", bootcamp_id=bootcamp_id, cohort_id=cohort.id, **body
        )


async def test_guild_templates_and_applications() -> None:
    cohort = await create_cohort()
    content: dict[str, Any] = {"roles": [], "categories": []}
    common = await DiscordGuildTemplateModel.create(name="기본", content=content)
    with pytest.raises(IntegrityError):  # 공통 템플릿끼리 이름 고유
        await DiscordGuildTemplateModel.create(name="기본", content=content)
    await DiscordGuildTemplateModel.create(
        name="기본", bootcamp_id=cohort.bootcamp_id, content=content
    )
    application = await DiscordGuildTemplateApplicationModel.create(
        template=common,
        template_name=common.name,
        cohort_id=cohort.id,
        guild_id="123",
        inputs={},
        plan={"items": []},
    )
    await common.delete()  # 템플릿을 지워도 이력은 남는다
    await application.refresh_from_db()
    assert application.template_id is None  # type: ignore[attr-defined]
    assert application.template_name == "기본"


async def test_sync_saves_keep_discord_columns() -> None:
    """G5·G6·G10: 과정·기수 동기화는 새 칸을 덮어쓰지 않는다.

    동기화(cohort_master_sync)처럼 DB에서 읽은 엔티티의 동기화 대상 값만 바꿔 저장한다.
    """
    cohort = await create_cohort()
    await CohortModel.filter(id=cohort.id).update(recruitment_start_date=date(2026, 9, 1))
    await BootcampModel.filter(id=cohort.bootcamp_id).update(
        crm_base_id="appABCDEFGHIJKLMN", employment_sheet_alias="헬스케어"
    )
    cohorts, bootcamps = TortoiseCohortRepository(), TortoiseBootcampRepository()
    loaded = await cohorts.get(cohort.id)
    assert loaded is not None
    await cohorts.save(dataclasses.replace(loaded, end_date=date(2027, 5, 31)))
    bootcamp = await bootcamps.get(cohort.bootcamp_id)
    assert bootcamp is not None
    await bootcamps.save(dataclasses.replace(bootcamp, airtable_cohort_prefix="헬스케어"))
    assert (await CohortModel.get(id=cohort.id)).recruitment_start_date == date(2026, 9, 1)
    row = await BootcampModel.get(id=cohort.bootcamp_id)
    assert (row.crm_base_id, row.employment_sheet_alias) == ("appABCDEFGHIJKLMN", "헬스케어")


async def test_employment_sheet_alias_unique() -> None:
    a, b = await create_cohort(), await create_cohort()
    await BootcampModel.filter(id=a.bootcamp_id).update(employment_sheet_alias="헬스케어")
    with pytest.raises(IntegrityError):
        await BootcampModel.filter(id=b.bootcamp_id).update(employment_sheet_alias="헬스케어")


async def test_employee_discord_user_id_unique_and_saved() -> None:
    """G13: 직원 디스코드 사용자 ID는 비워 둘 수 있고 직원끼리 겹치지 않는다."""
    a, b = await create_employee(), await create_employee()
    a.change_discord_user_id(" 123456789012345678 ")
    await TortoiseEmployeeRepository().save(a)
    assert (await EmployeeModel.get(id=a.id)).discord_user_id == "123456789012345678"
    await EmployeeModel.filter(id=b.id).update(discord_user_id=None)
    with pytest.raises(IntegrityError):
        await EmployeeModel.filter(id=b.id).update(discord_user_id="123456789012345678")
