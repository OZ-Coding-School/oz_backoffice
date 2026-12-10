"""일별 ZEP 판정 기록 (decisions T23·T28).

판정 한 건 = 한 행. 휴식 한 번은 한 행이고 구분은 진행에 따라 올라간다
(정상 → 회당 초과 → 총량 초과). 판정의 근거 Slack 메시지는 시작·끝으로 나눠 ts와 원문을 둔다.
영구 보관한다.
"""

from typing import Any

from tortoise import fields, models

from app.contexts.attendance.domain.enums import (
    LogCategory,
    LogStatus,
    ResolutionReason,
    ZepEventType,
)
from app.shared.ids import new_id


class ZepDailyLogModel(models.Model):
    id = fields.UUIDField(primary_key=True, default=new_id)
    cohort: fields.ForeignKeyRelation[Any] = fields.ForeignKeyField(
        "models.CohortModel", related_name=False, on_delete=fields.RESTRICT
    )
    student: fields.ForeignKeyRelation[Any] = fields.ForeignKeyField(
        "models.StudentModel", related_name=False, on_delete=fields.RESTRICT
    )
    log_date = fields.DateField()  # 한국 날짜
    event_type = fields.CharEnumField(ZepEventType, max_length=20)
    category = fields.CharEnumField(LogCategory, max_length=30)
    status = fields.CharEnumField(LogStatus, max_length=20)
    judged_status = fields.CharEnumField(LogStatus, max_length=20)  # 처리 완료 뒤에도 남김
    started_at = fields.DatetimeField()
    ended_at = fields.DatetimeField(null=True)
    break_minutes = fields.SmallIntField(null=True)  # 휴식 분 (감시 구간 안, 점심 제외)
    daily_break_minutes = fields.SmallIntField(null=True)  # 이 휴식까지 하루 누계
    ongoing = fields.BooleanField(default=False)  # 진행 중인 휴식·조기 퇴실
    # 판정 근거 Slack 메시지 (T28). 채널은 기수 설정의 ZEP 로그 채널
    start_message_ts = fields.CharField(max_length=32, null=True)
    start_message_text = fields.TextField(null=True)
    end_message_ts = fields.CharField(max_length=32, null=True)
    end_message_text = fields.TextField(null=True)
    # 사유 처리 (T22)
    resolution_reason = fields.CharEnumField(ResolutionReason, max_length=20, null=True)
    resolution_memo = fields.TextField(null=True)
    resolved_by: fields.ForeignKeyNullableRelation[Any] = fields.ForeignKeyField(
        "models.UserModel", related_name=False, null=True, on_delete=fields.SET_NULL
    )
    resolved_at = fields.DatetimeField(null=True)
    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "zep_daily_logs"
        indexes = (
            ("cohort", "log_date", "status"),
            ("student", "log_date"),
        )
