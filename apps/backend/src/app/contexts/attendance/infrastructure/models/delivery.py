"""발송 큐 겸 이력 (decisions T6·T21·T24, 원본 outbox).

상태 머신 pending → sending → sent | failed | uncertain | cancelled.
uncertain은 자동 재발송하지 않는다.
상태 이력(transitions)은 원본처럼 이 행의 배열로 둔다. 기수 종료 + 90일 뒤 정리 작업이 지운다.
"""

from typing import Any

from tortoise import fields, models

from app.contexts.attendance.domain.enums import DeliveryChannel, DeliveryKind, DeliveryStatus


class AttendanceDeliveryModel(models.Model):
    # 즉시 알림 sha256(HISTORY_ALERT:{history_id}:SLACK),
    # 수강생 DM sha256(STUDENT_DM:{히스토리·구간 id 또는 NO_ENTRY:수강생:날짜}:DISCORD)
    id = fields.CharField(max_length=64, primary_key=True)
    cohort: fields.ForeignKeyRelation[Any] = fields.ForeignKeyField(
        "models.CohortModel", related_name=False, on_delete=fields.RESTRICT
    )
    kind = fields.CharEnumField(DeliveryKind, max_length=20)
    # 즉시 알림의 히스토리 (HISTORY_ALERT면 필수, T58)
    history: fields.ForeignKeyNullableRelation[Any] = fields.ForeignKeyField(
        "models.AttendanceHistoryModel", related_name=False, null=True, on_delete=fields.CASCADE
    )
    # 수강생 DM 받는 수강생 (STUDENT_DM이면 필수, T62)
    student: fields.ForeignKeyNullableRelation[Any] = fields.ForeignKeyField(
        "models.StudentModel", related_name=False, null=True, on_delete=fields.CASCADE
    )
    # 휴가 신청 알림의 신청 묶음 (VA-3b, V15)
    vacation_request: fields.ForeignKeyNullableRelation[Any] = fields.ForeignKeyField(
        "models.VacationRequestModel", related_name=False, null=True, on_delete=fields.CASCADE
    )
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
    # 보낸 메시지 고치기 예약 (처리 줄 붙이기·버튼 되돌리기, T58 ④)
    update_due_at = fields.DatetimeField(null=True)
    update_attempts = fields.SmallIntField(default=0)
    update_error = fields.TextField(null=True)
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
            ("history",),
            ("student", "created_at"),
            ("update_due_at",),
            ("vacation_request",),
        )
