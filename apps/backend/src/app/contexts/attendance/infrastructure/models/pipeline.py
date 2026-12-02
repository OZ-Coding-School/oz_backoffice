"""수집 대기 이벤트·기수 엔진 상태·수업 종료 집계 (decisions T2·T6·T14).

- 수집 대기 이벤트: Slack 웹훅이 저장하고 1분 작업이 엔진 상태와 같은 트랜잭션에서 처리한 뒤 지운다.
  처리 영수증·수정 기록·일일 마커는 Redis에 둔다.
- 기수 엔진 상태: 원본 state·history·events 문서를 한 행으로 합쳤다. 매분 덮어쓴다.
- 수업 종료 집계: 날짜별 영구 보관.
"""

from typing import Any

from tortoise import fields, models

from app.shared.ids import new_id


class AttendanceInboxEventModel(models.Model):
    # sha256(generation:channel:ts:version:text|deleted) — 중복 수신 방지 키
    event_key = fields.CharField(max_length=64, primary_key=True)
    cohort: fields.ForeignKeyRelation[Any] = fields.ForeignKeyField(
        "models.CohortModel", related_name=False, on_delete=fields.CASCADE
    )
    generation = fields.CharField(max_length=36)
    channel_id = fields.CharField(max_length=32)
    ts = fields.CharField(max_length=32)  # Slack 메시지 ts
    text = fields.TextField()
    is_notice = fields.BooleanField(default=False)  # 사전 공유 채널 메시지
    deleted = fields.BooleanField(default=False)
    version = fields.IntField(default=0)
    order_key = fields.CharField(max_length=120)  # 발생시각13자리:ts:channel:id
    received_at = fields.DatetimeField()

    class Meta:
        table = "attendance_inbox_events"
        indexes = (("cohort", "generation", "order_key"), ("received_at",))


class AttendanceCohortStateModel(models.Model):
    id = fields.UUIDField(primary_key=True, default=new_id)
    cohort: fields.OneToOneRelation[Any] = fields.OneToOneField(
        "models.CohortModel", related_name=False, on_delete=fields.CASCADE
    )
    generation = fields.CharField(max_length=36)
    log_version = fields.IntField(default=0)
    processed_at = fields.DatetimeField(null=True)
    caught_up = fields.BooleanField(default=False)
    checkpoint = fields.JSONField[dict[str, Any] | None](null=True)
    dashboard = fields.JSONField[dict[str, Any] | None](null=True)
    pending_alerts = fields.JSONField[list[Any]](default=list)
    cooldowns = fields.JSONField[dict[str, Any]](default=dict)
    daily_counters = fields.JSONField[dict[str, Any]](default=dict)
    observed_names = fields.JSONField[list[Any]](default=list)
    unregistered_names = fields.JSONField[list[Any]](default=list)
    alert_audit = fields.JSONField[dict[str, Any] | None](null=True)
    summary_snapshot = fields.JSONField[dict[str, Any] | None](null=True)
    # Slack 이력 복구 진행 (mode·complete·channels·cursor·next_at·last_synced_at·error 등)
    history = fields.JSONField[dict[str, Any]](default=dict)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "attendance_cohort_states"


class AttendanceDailyReportModel(models.Model):
    id = fields.UUIDField(primary_key=True, default=new_id)
    cohort: fields.ForeignKeyRelation[Any] = fields.ForeignKeyField(
        "models.CohortModel", related_name=False, on_delete=fields.RESTRICT
    )
    report_date = fields.DateField()  # 한국 날짜
    report = fields.JSONField[dict[str, Any]]()
    generation = fields.CharField(max_length=36)
    revision = fields.IntField()
    log_version = fields.IntField()
    created_at = fields.DatetimeField(auto_now_add=True)

    class Meta:
        table = "attendance_daily_reports"
        unique_together = (("cohort", "report_date"),)
