"""출결 기록 (decisions T38·T39·T43·T53·T54, 계획 §3).

- `attendance_days`: 수강생 × 날짜 한 행. HRD 공식 출결(입실·퇴실 분, 코드)만 (T53).
- `attendance_breaks`: 휴식 한 번 = 한 행 (T84: 퇴장·카메라 OFF 하나, ZEP 접속 + 카메라 ON에 끝).
  일일 제한을 넘은 불참 분과 1회 초과 경고 결정. 근거 Slack 메시지(T28).
- `attendance_histories`: 출결 히스토리 (기록·입실 점검·알림·출결 정정 필요, T80~T84).
- `attendance_presences`: 수강생 ZEP 현재 상태 (수강생당 한 행, 날짜를 넘어 이어짐, T53 ⑥).
시각 중 HRD 입실·퇴실은 한국 시각의 자정부터 지난 분(HRD가 분 단위로 준다), ZEP 시각은 Slack `ts`.
영구 보관한다(현재 상태는 고쳐 씀). 허용 값·관계 CHECK와 부분 유니크·복합 FK는
마이그레이션 raw SQL에 있다.
"""

from typing import Any

from tortoise import fields, models

from app.contexts.attendance.domain.enums import (
    BreakEndReason,
    BreakKind,
    BreakReturn,
    HistoryType,
    WarningDecision,
)
from app.shared.ids import new_id


class AttendanceDayModel(models.Model):
    id = fields.UUIDField(primary_key=True, default=new_id)
    cohort: fields.ForeignKeyRelation[Any] = fields.ForeignKeyField(
        "models.CohortModel", related_name=False, on_delete=fields.RESTRICT
    )
    student: fields.ForeignKeyRelation[Any] = fields.ForeignKeyField(
        "models.StudentModel", related_name=False, on_delete=fields.RESTRICT
    )
    attend_date = fields.DateField()  # 한국 날짜
    # HRD 공식 출결 (T38). 휴가는 코드 없이 이름만, 시각이 없으면 NULL
    hrd_entry_minute = fields.SmallIntField(null=True)
    hrd_exit_minute = fields.SmallIntField(null=True)
    hrd_status_code = fields.CharField(max_length=2, null=True)
    hrd_status_name = fields.CharField(max_length=20, null=True)
    hrd_first_fetched_at = fields.DatetimeField(null=True)  # 처음 HRD 값이 들어온 조회
    hrd_fetched_at = fields.DatetimeField(null=True)  # 마지막 조회
    hrd_rechecked_at = fields.DatetimeField(null=True)  # 다음 날 재조회
    # ZEP 누계 (T84 ⑤): 1일 휴식 제한(HRD 연결이면 QR 입실을 받은 뒤), 휴식·불참 분 실시간 누계
    daily_break_limit_minutes = fields.SmallIntField(null=True)
    break_minutes = fields.SmallIntField(default=0)
    non_participation_minutes = fields.SmallIntField(default=0)
    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "attendance_days"
        unique_together = (("student", "attend_date"),)
        indexes = (("cohort", "attend_date"),)


class AttendanceBreakModel(models.Model):
    id = fields.UUIDField(primary_key=True, default=new_id)
    cohort: fields.ForeignKeyRelation[Any] = fields.ForeignKeyField(
        "models.CohortModel", related_name=False, on_delete=fields.RESTRICT
    )
    student: fields.ForeignKeyRelation[Any] = fields.ForeignKeyField(
        "models.StudentModel", related_name=False, on_delete=fields.RESTRICT
    )
    attend_date = fields.DateField()  # 한국 날짜
    kind = fields.CharEnumField(BreakKind, max_length=20)  # 시작 원인 (T84 ①)
    started_at = fields.DatetimeField()
    ended_at = fields.DatetimeField(null=True)  # 진행 중이면 NULL
    end_reason = fields.CharEnumField(BreakEndReason, max_length=20, null=True)
    # 복귀로 끝날 때의 근거 (카메라 ON·ZEP 재입실, T95 ④). 복귀가 아니면 없음
    returned_by = fields.CharEnumField(BreakReturn, max_length=20, null=True)
    minutes = fields.SmallIntField(default=0)  # 수업 시간 안(점심 제외) 분, 올림
    # 일일 휴식 제한을 넘어 훈련 불참으로 보는 분 (T84 ⑤)
    overflow_minutes = fields.SmallIntField(default=0)
    # 근거 Slack 메시지 (T28). 채널은 기수 설정의 ZEP 로그 채널
    start_message_ts = fields.CharField(max_length=32, null=True)
    start_message_text = fields.TextField(null=True)
    end_message_ts = fields.CharField(max_length=32, null=True)
    end_message_text = fields.TextField(null=True)
    # 1회 휴식 제한 초과 (T80): 닿은 시각과 경고 결정(대기 → 제재 없음 / 경고 처리)
    over_limit_at = fields.DatetimeField(null=True)
    warning_decision = fields.CharEnumField(WarningDecision, max_length=20, null=True)
    warning_reason = fields.TextField(null=True)
    decided_by: fields.ForeignKeyNullableRelation[Any] = fields.ForeignKeyField(
        "models.UserModel", related_name=False, null=True, on_delete=fields.SET_NULL
    )
    decided_at = fields.DatetimeField(null=True)
    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "attendance_breaks"
        unique_together = (("student", "started_at"),)
        indexes = (("student", "attend_date"), ("cohort", "attend_date"))


class AttendanceHistoryModel(models.Model):
    id = fields.UUIDField(primary_key=True, default=new_id)
    cohort: fields.ForeignKeyRelation[Any] = fields.ForeignKeyField(
        "models.CohortModel", related_name=False, on_delete=fields.RESTRICT
    )
    student: fields.ForeignKeyRelation[Any] = fields.ForeignKeyField(
        "models.StudentModel", related_name=False, on_delete=fields.RESTRICT
    )
    attend_date = fields.DateField()  # 한국 날짜
    type = fields.CharEnumField(HistoryType, max_length=30)
    occurred_at = fields.DatetimeField()  # 일이 생긴 시각 (이벤트 시각·제한에 닿은 시각 등)
    # 근거 구간 (휴식 초과·재입실·조기 퇴실). 같은 수강생·같은 날 구간만 (복합 FK)
    attendance_break: fields.ForeignKeyNullableRelation[Any] = fields.ForeignKeyField(
        "models.AttendanceBreakModel", related_name=False, null=True, on_delete=fields.RESTRICT
    )
    # 근거 Slack 메시지 (입장·퇴장 등, T28)
    message_ts = fields.CharField(max_length=32, null=True)
    message_text = fields.TextField(null=True)
    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "attendance_histories"
        indexes = (
            ("student", "attend_date"),
            ("cohort", "attend_date"),
        )


class AttendancePresenceModel(models.Model):
    id = fields.UUIDField(primary_key=True, default=new_id)
    cohort: fields.ForeignKeyRelation[Any] = fields.ForeignKeyField(
        "models.CohortModel", related_name=False, on_delete=fields.RESTRICT
    )
    student: fields.OneToOneRelation[Any] = fields.OneToOneField(
        "models.StudentModel", related_name=False, on_delete=fields.CASCADE
    )
    online = fields.BooleanField(default=False)  # ZEP 접속
    online_changed_at = fields.DatetimeField(null=True)
    online_message_ts = fields.CharField(max_length=32, null=True)
    online_message_text = fields.TextField(null=True)
    camera_on = fields.BooleanField(default=False)
    camera_changed_at = fields.DatetimeField(null=True)
    camera_message_ts = fields.CharField(max_length=32, null=True)
    camera_message_text = fields.TextField(null=True)
    # 마지막으로 준비된 날의 ZEP 입실 + 카메라 ON 처음 시각
    ready_at = fields.DatetimeField(null=True)
    last_event_at = fields.DatetimeField(null=True)
    # 마지막으로 활성(접속 + 카메라 ON)이 끝난 시각과 근거 메시지. 카메라를 켜면 지운다 (T84 ①)
    away_since = fields.DatetimeField(null=True)
    away_message_ts = fields.CharField(max_length=32, null=True)
    away_message_text = fields.TextField(null=True)
    away_kind = fields.CharEnumField(BreakKind, max_length=20, null=True)  # 꺼진 원인 (T84 ①)
    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "attendance_presences"


class AttendanceDayNoteModel(models.Model):
    """수강생 × 날짜 메모 (T90 ⑤⑥). 여러 개, 작성자 본인만 고치거나 지운다."""

    id = fields.UUIDField(primary_key=True, default=new_id)
    cohort: fields.ForeignKeyRelation[Any] = fields.ForeignKeyField(
        "models.CohortModel", related_name=False, on_delete=fields.RESTRICT
    )
    student: fields.ForeignKeyRelation[Any] = fields.ForeignKeyField(
        "models.StudentModel", related_name=False, on_delete=fields.RESTRICT
    )
    attend_date = fields.DateField()  # 한국 날짜
    body = fields.TextField()  # 1~1,000자 (CHECK)
    author: fields.ForeignKeyNullableRelation[Any] = fields.ForeignKeyField(
        "models.UserModel", related_name=False, null=True, on_delete=fields.SET_NULL
    )
    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "attendance_day_notes"
        indexes = (("student", "attend_date"),)
