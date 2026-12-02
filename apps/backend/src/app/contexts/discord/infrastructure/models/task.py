"""봇 작업·기수 대상·실행 이력 (decisions G1·G3·G10, 원본 bot_tasks·cohort_bot_tasks·실행 이력).

- 작업 ID는 원본 봇 계약의 정수 ID라 bigint다(G3). 서버 대상 작업(수료생·취업지원)의 대상 서버는
  작업 1 : 서버 1이라 작업 행의 `guild_*` 칸에 둔다.
- 실행 이력은 기수 대상(`target`·`cohort` 있음)과 서버 대상(둘 다 없음)을 한 테이블에 둔다.
- 작업을 지우면 대상·실행 이력도 함께 지운다(원본 규칙, 대기·진행 중이면 서비스가 막는다).
"""

from typing import Any

from tortoise import fields, models
from tortoise.contrib.postgres.fields import ArrayField

from app.contexts.discord.domain.enums import (
    BotTaskExecutionBy,
    BotTaskScheduleType,
    BotTaskType,
    DiscordGuildType,
    ExecutionStatus,
)
from app.shared.ids import new_id


class DiscordBotTaskModel(models.Model):
    id = fields.BigIntField(primary_key=True)
    name = fields.CharField(max_length=100)
    description = fields.CharField(max_length=300, null=True)
    task_type = fields.CharEnumField(BotTaskType, max_length=30)
    target_type = fields.CharEnumField(
        DiscordGuildType, max_length=20, default=DiscordGuildType.COHORT
    )
    schedule_type = fields.CharEnumField(BotTaskScheduleType, max_length=10)
    cron_expression = fields.CharField(max_length=100, null=True)  # Asia/Seoul
    once_scheduled_at = fields.DatetimeField(null=True)
    result_channel_name = fields.CharField(max_length=50, null=True)
    # 예약 메시지 (템플릿을 쓰면 등록할 때 본문·변수 선언·범위를 복사)
    message_body = fields.CharField(max_length=2000, null=True)
    target_channel_name = fields.CharField(max_length=50, null=True)
    template: fields.ForeignKeyNullableRelation[Any] = fields.ForeignKeyField(
        "models.DiscordMessageTemplateModel",
        related_name=False,
        null=True,
        on_delete=fields.SET_NULL,
    )
    template_bootcamp: fields.ForeignKeyNullableRelation[Any] = fields.ForeignKeyField(
        "models.BootcampModel", related_name=False, null=True, on_delete=fields.RESTRICT
    )
    template_cohort: fields.ForeignKeyNullableRelation[Any] = fields.ForeignKeyField(
        "models.CohortModel", related_name=False, null=True, on_delete=fields.RESTRICT
    )
    message_variables = fields.JSONField[list[Any] | None](null=True)
    message_values = fields.JSONField[dict[str, Any] | None](null=True)
    send_stages = ArrayField(element_type="text", null=True)  # CohortStage 값 (스케줄링 메시지)
    send_until = fields.DateField(null=True)
    send_immediately = fields.BooleanField(default=False)
    is_active = fields.BooleanField(default=True)
    # 서버 대상 작업의 대상 서버 (원본 guild_bot_tasks)
    guild: fields.ForeignKeyNullableRelation[Any] = fields.ForeignKeyField(
        "models.DiscordGuildModel", related_name=False, null=True, on_delete=fields.RESTRICT
    )
    guild_target_active = fields.BooleanField(default=True)
    guild_target_channel_id = fields.CharField(max_length=32, null=True)  # 결과 채널 직접 선택
    guild_result_disabled = fields.BooleanField(default=False)
    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "discord_bot_tasks"


class DiscordTaskTargetModel(models.Model):
    """기수 대상·기수별 on/off (원본 cohort_bot_tasks)."""

    id = fields.BigIntField(primary_key=True)
    bot_task: fields.ForeignKeyRelation[DiscordBotTaskModel] = fields.ForeignKeyField(
        "models.DiscordBotTaskModel", related_name="targets", on_delete=fields.CASCADE
    )
    cohort: fields.ForeignKeyRelation[Any] = fields.ForeignKeyField(
        "models.CohortModel", related_name=False, on_delete=fields.RESTRICT
    )
    is_active = fields.BooleanField(default=True)
    message_values = fields.JSONField[dict[str, Any] | None](null=True)  # 기수별 변수 값
    # 예약 메시지: 보낼 채널 / 역할부여: 결과 채널 (직접 선택, 없으면 작업의 채널 이름)
    target_channel_id = fields.CharField(max_length=32, null=True)
    result_disabled = fields.BooleanField(default=False)
    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "discord_task_targets"
        unique_together = (("bot_task", "cohort"),)
        indexes = (("cohort",),)


class DiscordBotExecutionModel(models.Model):
    id = fields.UUIDField(primary_key=True, default=new_id)
    bot_task: fields.ForeignKeyRelation[DiscordBotTaskModel] = fields.ForeignKeyField(
        "models.DiscordBotTaskModel", related_name=False, on_delete=fields.CASCADE
    )
    # 기수 대상 실행이면 대상·기수가 있고, 서버 대상 실행이면 둘 다 없다
    target: fields.ForeignKeyNullableRelation[DiscordTaskTargetModel] = fields.ForeignKeyField(
        "models.DiscordTaskTargetModel", related_name=False, null=True, on_delete=fields.CASCADE
    )
    cohort: fields.ForeignKeyNullableRelation[Any] = fields.ForeignKeyField(
        "models.CohortModel", related_name=False, null=True, on_delete=fields.RESTRICT
    )
    execution_by = fields.CharEnumField(
        BotTaskExecutionBy, max_length=10, default=BotTaskExecutionBy.AUTO
    )
    executed_by: fields.ForeignKeyNullableRelation[Any] = fields.ForeignKeyField(
        "models.UserModel", related_name=False, null=True, on_delete=fields.SET_NULL
    )
    status = fields.CharEnumField(ExecutionStatus, max_length=20, default=ExecutionStatus.PENDING)
    scheduled_at = fields.DatetimeField(null=True)  # 정기 실행 예정 시각
    dry_run = fields.BooleanField(default=False)
    notify_nickname = fields.BooleanField(default=False)
    message_body = fields.TextField(null=True)  # 변수를 채운 본문 (예약 메시지)
    result = fields.JSONField[dict[str, Any] | None](null=True)
    error_message = fields.TextField(null=True)
    failure_reason = fields.CharField(max_length=40, null=True)  # ExecutionFailureReason
    attempt = fields.IntField(default=1)
    progress = fields.JSONField[dict[str, Any] | None](null=True)
    started_at = fields.DatetimeField(null=True)
    finished_at = fields.DatetimeField(null=True)
    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "discord_bot_executions"
        indexes = (
            ("status", "created_at"),
            ("cohort", "created_at"),
            ("bot_task", "created_at"),
        )
