"""수강생 휴가 신청 (decisions V1~V12).

휴가 신청 전용 테이블 하나다(V1 변경). 훈련일은 저장하지 않고 시작·종료일만 둔다(V12).
상태·관계 CHECK와 활성 신청의 기간 겹침 막기(EXCLUDE)는 마이그레이션 raw SQL에 있다.
"""

from typing import Any

from tortoise import fields, models

from app.contexts.attendance.domain.vacation import VacationStatus
from app.shared.ids import new_id


class VacationRequestModel(models.Model):
    """수강생 휴가 신청 한 건 (승인 대기 → 승인 / 반려, 수강생 취소, HRD 처리 완료)."""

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
    canceled_at = fields.DatetimeField(null=True)
    hrd_processed_at = fields.DatetimeField(null=True)  # [HRD 처리 완료] (V8)
    hrd_processed_by: fields.ForeignKeyNullableRelation[Any] = fields.ForeignKeyField(
        "models.UserModel", related_name=False, null=True, on_delete=fields.SET_NULL
    )
    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "vacation_requests"
        indexes = (("student", "start_date"), ("cohort", "status", "created_at"))
