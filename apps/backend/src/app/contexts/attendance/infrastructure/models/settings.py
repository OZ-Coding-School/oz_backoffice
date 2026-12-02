"""기수 출결 설정 (decisions T1·T7·T11·T14, 원본 cohort 문서의 settings).

시각은 한국 시각의 자정부터 지난 분(0~1440, 멘토링과 같은 규칙).
채널·휴강일·제외 닉네임은 배열 칸에 둔다.
알림 담당(조교·매니저)은 담당 배정에서 계산하므로 저장하지 않는다(T4).
"""

from typing import Any

from tortoise import fields, models
from tortoise.contrib.postgres.fields import ArrayField

from app.contexts.attendance.domain.enums import (
    DEFAULT_ABSENCE_MESSAGE,
    DEFAULT_CAMERA_OFF_MESSAGE,
    DEFAULT_CAMERA_ON_CONFIRM_MINUTES,
    DEFAULT_CLASS_END_MINUTE,
    DEFAULT_CLASS_START_MINUTE,
    DEFAULT_DISCORD_COOLDOWN_MINUTES,
    DEFAULT_LUNCH_END_MINUTE,
    DEFAULT_LUNCH_START_MINUTE,
    DEFAULT_TRACKING_DELAY_MINUTES,
    AttendanceStatus,
    DiscordMode,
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
    notify_discord = fields.BooleanField(default=False)
    activated_at = fields.DatetimeField(null=True)
    # Slack 채널: ZEP 로그(한 채널은 한 기수만), 사전 공유(여러 기수 공유 가능)
    zep_channel_ids = ArrayField(element_type="text", default=list)
    notice_channel_ids = ArrayField(element_type="text", default=list)
    # 수업 시간표 (ISO 요일 1~7, 분)
    class_days = ArrayField(element_type="smallint", default=lambda: [1, 2, 3, 4, 5])
    class_start_minute = fields.SmallIntField(default=DEFAULT_CLASS_START_MINUTE)
    class_end_minute = fields.SmallIntField(default=DEFAULT_CLASS_END_MINUTE)
    lunch_start_minute = fields.SmallIntField(default=DEFAULT_LUNCH_START_MINUTE)
    lunch_end_minute = fields.SmallIntField(default=DEFAULT_LUNCH_END_MINUTE)
    tracking_delay_minutes = fields.SmallIntField(default=DEFAULT_TRACKING_DELAY_MINUTES)
    camera_on_confirm_minutes = fields.SmallIntField(default=DEFAULT_CAMERA_ON_CONFIRM_MINUTES)
    closed_days = ArrayField(element_type="date", default=list)  # 출결 휴강일 (T7)
    ignored_zep_nicknames = ArrayField(element_type="text", default=list)
    # 수강생 Discord 안내
    discord_mode = fields.CharEnumField(DiscordMode, max_length=10, default=DiscordMode.OFF)
    discord_channel_id = fields.CharField(max_length=32, null=True)
    fallback_to_channel = fields.BooleanField(default=False)
    cooldown_minutes = fields.SmallIntField(default=DEFAULT_DISCORD_COOLDOWN_MINUTES)
    notify_absence = fields.BooleanField(default=True)
    notify_camera_off = fields.BooleanField(default=True)
    absence_message = fields.TextField(default=DEFAULT_ABSENCE_MESSAGE)
    camera_off_message = fields.TextField(default=DEFAULT_CAMERA_OFF_MESSAGE)
    # 설정 저장마다 +1(낙관적 잠금), 발송 조건이 바뀔 때만 +1(발송 유효성)
    revision = fields.IntField(default=0)
    delivery_revision = fields.IntField(default=0)
    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "attendance_settings"
