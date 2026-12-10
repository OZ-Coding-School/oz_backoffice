"""기수 출결 감시 설정 (decisions T15·T19·T24).

시각은 한국 시각의 자정부터 지난 분(0~1440, 멘토링과 같은 규칙).
알림 담당(조교·매니저)은 담당 배정에서 계산하므로 저장하지 않는다(T4).
과정 Slack 알림 채널은 `bootcamps.attendance_slack_channel_id`에 있다.
"""

from typing import Any

from tortoise import fields, models
from tortoise.contrib.postgres.fields import ArrayField

from app.contexts.attendance.domain.enums import (
    DEFAULT_ADMIN_BASIS,
    DEFAULT_BREAK_LIMIT_MINUTES,
    DEFAULT_DAILY_BREAK_LIMIT_MINUTES,
    DEFAULT_DM_MESSAGES,
    DEFAULT_ENTRY_MINUTE,
    DEFAULT_EXIT_MINUTE,
    DEFAULT_LATE_GRACE_MINUTES,
    DEFAULT_LUNCH_END_MINUTE,
    DEFAULT_LUNCH_START_MINUTE,
    DEFAULT_REENTRY_WAIT_MINUTES,
    AdminBasis,
    AttendanceStatus,
)
from app.shared.ids import new_id


class AttendanceSettingsModel(models.Model):
    id = fields.UUIDField(primary_key=True, default=new_id)
    cohort: fields.OneToOneRelation[Any] = fields.OneToOneField(
        "models.CohortModel", related_name=False, on_delete=fields.RESTRICT
    )
    status = fields.CharEnumField(AttendanceStatus, max_length=20, default=AttendanceStatus.DRAFT)
    monitoring_enabled = fields.BooleanField(default=False)
    notifications_enabled = fields.BooleanField(default=False)
    notify_slack = fields.BooleanField(default=True)
    notify_discord = fields.BooleanField(default=False)  # 수강생 Discord DM
    activated_at = fields.DatetimeField(null=True)  # 마지막 감시 시작 시각
    # ZEP 로그 Slack 채널 (여러 기수가 같은 채널을 써도 된다, T18·T19)
    zep_log_channel_id = fields.CharField(max_length=32, null=True, db_index=True)
    # 수업 일정 (ISO 요일 1~7, 분)
    class_days = ArrayField(element_type="smallint", default=lambda: [1, 2, 3, 4, 5])
    entry_minute = fields.SmallIntField(default=DEFAULT_ENTRY_MINUTE)
    exit_minute = fields.SmallIntField(default=DEFAULT_EXIT_MINUTE)
    late_grace_minutes = fields.SmallIntField(default=DEFAULT_LATE_GRACE_MINUTES)
    lunch_start_minute = fields.SmallIntField(default=DEFAULT_LUNCH_START_MINUTE)
    lunch_end_minute = fields.SmallIntField(default=DEFAULT_LUNCH_END_MINUTE)
    closed_days = ArrayField(element_type="date", default=list)  # 출결 휴강일 (T7)
    # 휴식 기준
    break_limit_minutes = fields.SmallIntField(default=DEFAULT_BREAK_LIMIT_MINUTES)
    daily_break_limit_minutes = fields.SmallIntField(default=DEFAULT_DAILY_BREAK_LIMIT_MINUTES)
    admin_basis = fields.CharEnumField(AdminBasis, max_length=20, default=DEFAULT_ADMIN_BASIS)
    reentry_wait_minutes = fields.SmallIntField(default=DEFAULT_REENTRY_WAIT_MINUTES)
    # 구분별 Discord DM 문구 (구분 5개 → 문구)
    dm_messages = fields.JSONField[dict[str, str]](default=lambda: dict(DEFAULT_DM_MESSAGES))
    # 설정 저장마다 +1(낙관적 잠금), 발송 조건이 바뀔 때만 +1(발송 유효성)
    revision = fields.IntField(default=0)
    delivery_revision = fields.IntField(default=0)
    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "attendance_settings"
