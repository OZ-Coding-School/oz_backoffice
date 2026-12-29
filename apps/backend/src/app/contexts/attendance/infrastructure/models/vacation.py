"""수강생 휴가 신청 (decisions V1~V13).

- `vacation_requests`: 신청 묶음 (기간·사유·서명·PDF, 승인·반려, 승인의 HRD 처리 완료).
- `vacation_days`: 신청 묶음 안의 하루 휴가 (훈련일마다 한 행, V13). 같은 수강생 × 날짜에
  사용 중(ACTIVE)인 행은 하나만 둔다(부분 유니크 인덱스).
- `vacation_cancellations`: 같이 취소한 날의 묶음 (HRD 처리가 필요한지, HRD 처리 완료).
상태·관계 CHECK와 부분 유니크 인덱스는 마이그레이션 raw SQL에 있다.
"""

from typing import Any

from tortoise import fields, models

from app.contexts.attendance.domain.vacation import VacationDayStatus, VacationStatus
from app.shared.ids import new_id


class VacationRequestModel(models.Model):
    """휴가 신청 묶음 (승인 대기 → 승인 / 반려, 모든 날 취소, 승인의 HRD 처리 완료)."""

    id = fields.UUIDField(primary_key=True, default=new_id)
    cohort: fields.ForeignKeyRelation[Any] = fields.ForeignKeyField(
        "models.CohortModel", related_name=False, on_delete=fields.RESTRICT
    )
    student: fields.ForeignKeyRelation[Any] = fields.ForeignKeyField(
        "models.StudentModel", related_name=False, on_delete=fields.RESTRICT
    )
    applicant: fields.ForeignKeyRelation[Any] = fields.ForeignKeyField(
        "models.UserModel", related_name=False, on_delete=fields.RESTRICT
    )
    status = fields.CharEnumField(VacationStatus, max_length=10)
    start_date = fields.DateField()
    end_date = fields.DateField()
    reason = fields.CharField(max_length=200, null=True)  # 선택, 비우면 PDF 기본 문구 (V6)
    signature_image_key = fields.CharField(max_length=1024)  # S3 서명 이미지 (V3)
    pdf_key = fields.CharField(max_length=1024, null=True)  # S3 휴가신청서 PDF (V3)
    decided_at = fields.DatetimeField(null=True)  # 승인·반려 시각
    decided_by: fields.ForeignKeyNullableRelation[Any] = fields.ForeignKeyField(
        "models.UserModel", related_name=False, null=True, on_delete=fields.SET_NULL
    )
    reject_reason = fields.CharField(max_length=300, null=True)
    canceled_at = fields.DatetimeField(null=True)  # 모든 날을 취소한 시각
    hrd_processed_at = fields.DatetimeField(null=True)  # [HRD 처리 완료] (V8)
    hrd_processed_by: fields.ForeignKeyNullableRelation[Any] = fields.ForeignKeyField(
        "models.UserModel", related_name=False, null=True, on_delete=fields.SET_NULL
    )
    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "vacation_requests"
        indexes = (("student", "start_date"), ("cohort", "status", "created_at"))


class VacationCancellationModel(models.Model):
    """같이 취소한 날의 묶음 (V13). HRD에 반영된 날을 취소했으면 HRD 처리 완료 때 반납한다."""

    id = fields.UUIDField(primary_key=True, default=new_id)
    request: fields.ForeignKeyRelation[Any] = fields.ForeignKeyField(
        "models.VacationRequestModel", related_name=False, on_delete=fields.CASCADE
    )
    canceled_at = fields.DatetimeField()
    canceled_by: fields.ForeignKeyRelation[Any] = fields.ForeignKeyField(
        "models.UserModel", related_name=False, on_delete=fields.RESTRICT
    )
    requires_hrd = fields.BooleanField()  # 승인·HRD 처리 완료된 날을 취소함
    reason = fields.CharField(max_length=300, null=True)  # 운영진 취소 사유 (V14)
    hrd_processed_at = fields.DatetimeField(null=True)
    hrd_processed_by: fields.ForeignKeyNullableRelation[Any] = fields.ForeignKeyField(
        "models.UserModel", related_name=False, null=True, on_delete=fields.SET_NULL
    )

    class Meta:
        table = "vacation_cancellations"
        indexes = (("request", "canceled_at"),)


class VacationDayModel(models.Model):
    """신청 묶음 안의 하루 휴가 (훈련일 하루 = 휴가 1개, V13)."""

    id = fields.UUIDField(primary_key=True, default=new_id)
    request: fields.ForeignKeyRelation[Any] = fields.ForeignKeyField(
        "models.VacationRequestModel", related_name=False, on_delete=fields.CASCADE
    )
    student: fields.ForeignKeyRelation[Any] = fields.ForeignKeyField(
        "models.StudentModel", related_name=False, on_delete=fields.RESTRICT
    )
    vacation_date = fields.DateField()
    status = fields.CharEnumField(VacationDayStatus, max_length=10)
    cancellation: fields.ForeignKeyNullableRelation[Any] = fields.ForeignKeyField(
        "models.VacationCancellationModel",
        related_name=False,
        null=True,
        on_delete=fields.RESTRICT,
    )

    class Meta:
        table = "vacation_days"
        unique_together = (("request", "vacation_date"),)
        indexes = (("student", "vacation_date"),)
