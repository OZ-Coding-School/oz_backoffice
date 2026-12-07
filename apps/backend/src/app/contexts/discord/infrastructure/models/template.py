"""메시지 템플릿·기수 서버 템플릿·적용 이력 (decisions G1, 원본 08·07 문서)."""

from typing import Any

from tortoise import fields, models

from app.contexts.discord.domain.enums import (
    GuildTemplateApplicationStatus,
    MessageTemplateCategory,
)
from app.shared.ids import new_id


class DiscordMessageTemplateModel(models.Model):
    """범위: 과정·기수 둘 다 없으면 전체, 하나만 있으면 그 범위 (만든 뒤 바꾸지 않음)."""

    id = fields.UUIDField(primary_key=True, default=new_id)
    bootcamp: fields.ForeignKeyNullableRelation[Any] = fields.ForeignKeyField(
        "models.BootcampModel", related_name=False, null=True, on_delete=fields.RESTRICT
    )
    cohort: fields.ForeignKeyNullableRelation[Any] = fields.ForeignKeyField(
        "models.CohortModel", related_name=False, null=True, on_delete=fields.RESTRICT
    )
    name = fields.CharField(max_length=50)
    description = fields.CharField(max_length=300, null=True)
    category = fields.CharEnumField(
        MessageTemplateCategory, max_length=30, default=MessageTemplateCategory.ETC
    )
    body = fields.CharField(max_length=2000)  # 디스코드 마크다운 + ${변수}
    variables = fields.JSONField[list[Any]](default=list)  # [{key, label, default, input}]
    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "discord_message_templates"
        unique_together = (("bootcamp", "name"), ("cohort", "name"))


class DiscordGuildTemplateModel(models.Model):
    """과정별(bootcamp 있음)·공통(없음) 기수 서버 템플릿. 구성은 content JSON 하나."""

    id = fields.UUIDField(primary_key=True, default=new_id)
    bootcamp: fields.ForeignKeyNullableRelation[Any] = fields.ForeignKeyField(
        "models.BootcampModel", related_name=False, null=True, on_delete=fields.RESTRICT
    )
    name = fields.CharField(max_length=50)
    description = fields.CharField(max_length=300, null=True)
    content = fields.JSONField[dict[str, Any]]()
    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "discord_guild_templates"
        unique_together = (("bootcamp", "name"),)


class DiscordGuildTemplateApplicationModel(models.Model):
    """적용 이력. 템플릿을 지워도 남는다(이름·계획 스냅샷), 기수를 지우면 함께 지운다."""

    id = fields.UUIDField(primary_key=True, default=new_id)
    template: fields.ForeignKeyNullableRelation[DiscordGuildTemplateModel] = fields.ForeignKeyField(
        "models.DiscordGuildTemplateModel",
        related_name=False,
        null=True,
        on_delete=fields.SET_NULL,
    )
    template_name = fields.CharField(max_length=50)
    cohort: fields.ForeignKeyRelation[Any] = fields.ForeignKeyField(
        "models.CohortModel", related_name=False, on_delete=fields.CASCADE
    )
    guild_id = fields.CharField(max_length=32)  # 적용 당시 기수 서버
    requested_by: fields.ForeignKeyNullableRelation[Any] = fields.ForeignKeyField(
        "models.UserModel", related_name=False, null=True, on_delete=fields.SET_NULL
    )
    status = fields.CharEnumField(
        GuildTemplateApplicationStatus,
        max_length=20,
        default=GuildTemplateApplicationStatus.PENDING,
    )
    inputs = fields.JSONField[dict[str, Any]]()
    plan = fields.JSONField[dict[str, Any]]()
    # 이번 적용에 쓴 구성 (G33, DB-9f 이전 이력은 null)과 템플릿 구성과 달랐는지
    content = fields.JSONField[dict[str, Any] | None](null=True)
    adjusted = fields.BooleanField(default=False)
    result = fields.JSONField[dict[str, Any] | None](null=True)
    error_message = fields.CharField(max_length=500, null=True)
    created_at = fields.DatetimeField(auto_now_add=True)
    started_at = fields.DatetimeField(null=True)
    finished_at = fields.DatetimeField(null=True)

    class Meta:
        table = "discord_guild_template_applications"
        indexes = (("cohort", "created_at"),)
