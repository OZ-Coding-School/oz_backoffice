"""발송 큐 겸 이력 (decisions T6·T14, 원본 outbox).

상태 머신 pending → sending → sent | failed | uncertain | cancelled.
uncertain은 자동 재발송하지 않는다.
상태 이력(transitions)은 원본처럼 이 행의 배열로 둔다. 기수 종료 + 90일 뒤 정리 작업이 지운다.
"""

from typing import Any

from tortoise import fields, models

from app.contexts.attendance.domain.enums import DeliveryChannel, DeliveryKind, DeliveryStatus


class AttendanceDeliveryModel(models.Model):
    # 일반 알림 sha256(cohort:delivery:[recovered:]stage:alertKey)
    # 요약 sha256(cohort:slack:daily_summary:date:part)
    id = fields.CharField(max_length=64, primary_key=True)
    cohort: fields.ForeignKeyRelation[Any] = fields.ForeignKeyField(
        "models.CohortModel", related_name=False, on_delete=fields.RESTRICT
    )
    kind = fields.CharEnumField(DeliveryKind, max_length=20)
    channel = fields.CharEnumField(DeliveryChannel, max_length=10)
    delivery_revision = fields.IntField()
    message = fields.JSONField[dict[str, Any]]()
    status = fields.CharEnumField(DeliveryStatus, max_length=20, default=DeliveryStatus.PENDING)
    due_at = fields.DatetimeField()
    attempts = fields.SmallIntField(default=0)
    lease_until = fields.DatetimeField(null=True)
    sending_at = fields.DatetimeField(null=True)
    error = fields.TextField(null=True)
    provider_message_id = fields.CharField(max_length=64, null=True)
    provider_channel_id = fields.CharField(max_length=32, null=True)
    message_url = fields.CharField(max_length=500, null=True)
    transitions = fields.JSONField[list[Any]](default=list)
    slack_confirmation = fields.JSONField[dict[str, Any] | None](null=True)
    recovery_confirmation = fields.JSONField[dict[str, Any] | None](null=True)
    guidance_completion = fields.JSONField[dict[str, Any] | None](null=True)
    guidance_update = fields.JSONField[dict[str, Any] | None](null=True)
    edit_lease_until = fields.DatetimeField(null=True)
    manual_retries = fields.SmallIntField(default=0)
    reviewed_by: fields.ForeignKeyNullableRelation[Any] = fields.ForeignKeyField(
        "models.UserModel", related_name=False, null=True, on_delete=fields.SET_NULL
    )
    reviewed_at = fields.DatetimeField(null=True)
    review_decision = fields.CharField(max_length=20, null=True)
    created_at = fields.DatetimeField(auto_now_add=True)

    class Meta:
        table = "attendance_deliveries"
        indexes = (
            ("status", "due_at"),
            ("status", "lease_until"),
            ("cohort", "created_at"),
            ("cohort", "status", "created_at"),
        )
