"""출결 기록 (decisions T39~T43, 계획 §3.3~3.5).

- `attendance_days`: 수강생 × 날짜 한 행. HRD 공식 출결(입실·퇴실 분, 코드), ZEP 근거, 휴식 누계,
  최종 출결·판별 사유 배열.
- `attendance_breaks`: 카메라 OFF 휴식·수업 중 ZEP 퇴실 구간 한 번 = 한 행. 근거 Slack 메시지(T28).
- `attendance_issues`: 운영진 확인 항목과 처리 결과·HRD 반영 체크.
시각 중 HRD 입실·퇴실은 한국 시각의 자정부터 지난 분(HRD가 분 단위로 준다), ZEP 시각은 Slack `ts`.
영구 보관한다. 허용 값·관계 CHECK와 부분 유니크는 마이그레이션 raw SQL에 있다.
"""

from typing import Any

from tortoise import fields, models
from tortoise.contrib.postgres.fields import ArrayField

from app.contexts.attendance.domain.enums import (
    BreakKind,
    HrdRecheckResult,
    IssueReason,
    IssueResult,
    IssueStatus,
    IssueType,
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
    # ZEP 근거 (T35): 최초 입실, 입실 뒤 카메라 ON(= 입실 완료 근거)
    zep_first_entry_at = fields.DatetimeField(null=True)
    zep_camera_on_at = fields.DatetimeField(null=True)
    # 휴식 (T39): 하루 총량(규정 계산), 카메라 OFF 휴식 누계, 확인 항목에서 휴식으로 처리된 분
    daily_break_allowance_minutes = fields.SmallIntField(null=True)
    break_minutes = fields.SmallIntField(default=0)
    handled_break_minutes = fields.SmallIntField(default=0)
    # 최종 출결·판별 사유 (T41). 사유 코드는 판정 도메인(AT-9)이 정한다
    final_statuses = ArrayField(element_type="varchar(20)", default=list)
    reasons = ArrayField(element_type="varchar(40)", default=list)
    finalized_at = fields.DatetimeField(null=True)  # 마감 시각
    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "attendance_days"
        unique_together = (("student", "attend_date"),)
        indexes = (("cohort", "attend_date"),)


class AttendanceBreakModel(models.Model):
    id = fields.UUIDField(primary_key=True, default=new_id)
    day: fields.ForeignKeyRelation[Any] = fields.ForeignKeyField(
        "models.AttendanceDayModel", related_name=False, on_delete=fields.RESTRICT
    )
    kind = fields.CharEnumField(BreakKind, max_length=20)
    started_at = fields.DatetimeField()
    ended_at = fields.DatetimeField(null=True)  # 진행 중이면 NULL
    minutes = fields.SmallIntField(default=0)  # 휴식 구간 안(시작 ~ 종료, 점심 제외) 분
    # 근거 Slack 메시지 (T28). 채널은 기수 설정의 ZEP 로그 채널
    start_message_ts = fields.CharField(max_length=32, null=True)
    start_message_text = fields.TextField(null=True)
    end_message_ts = fields.CharField(max_length=32, null=True)
    end_message_text = fields.TextField(null=True)
    # 경고 (T39): 1회 제한 초과면 그달 몇 번째 초과인지(1 경고, 2부터 외출 처리 필요)
    over_limit_seq = fields.SmallIntField(null=True)
    over_daily = fields.BooleanField(default=False)  # 이 휴식에서 하루 총량을 넘음
    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "attendance_breaks"
        indexes = (("day", "started_at"),)


class AttendanceIssueModel(models.Model):
    id = fields.UUIDField(primary_key=True, default=new_id)
    day: fields.ForeignKeyRelation[Any] = fields.ForeignKeyField(
        "models.AttendanceDayModel", related_name=False, on_delete=fields.RESTRICT
    )
    attendance_break: fields.ForeignKeyNullableRelation[Any] = fields.ForeignKeyField(
        "models.AttendanceBreakModel", related_name=False, null=True, on_delete=fields.RESTRICT
    )
    type = fields.CharEnumField(IssueType, max_length=30)
    status = fields.CharEnumField(IssueStatus, max_length=20, default=IssueStatus.OPEN)
    # 처리 (T40)
    result = fields.CharEnumField(IssueResult, max_length=20, null=True)
    reason = fields.CharEnumField(IssueReason, max_length=20, null=True)
    memo = fields.TextField(null=True)  # 기타면 필수
    handled_break_minutes = fields.SmallIntField(default=0)  # '휴식 처리'로 하루 휴식에 더한 분
    resolved_by: fields.ForeignKeyNullableRelation[Any] = fields.ForeignKeyField(
        "models.UserModel", related_name=False, null=True, on_delete=fields.SET_NULL
    )
    resolved_at = fields.DatetimeField(null=True)
    # HRD 반영 체크와 다음 날 재조회 결과 (T40)
    hrd_reflected_by: fields.ForeignKeyNullableRelation[Any] = fields.ForeignKeyField(
        "models.UserModel", related_name=False, null=True, on_delete=fields.SET_NULL
    )
    hrd_reflected_at = fields.DatetimeField(null=True)
    hrd_recheck_result = fields.CharEnumField(HrdRecheckResult, max_length=10, null=True)
    hrd_rechecked_at = fields.DatetimeField(null=True)
    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "attendance_issues"
        indexes = (("day", "status"), ("status", "created_at"))
