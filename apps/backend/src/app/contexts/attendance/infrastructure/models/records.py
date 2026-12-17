"""출결 기록 (decisions T38·T39·T43·T53·T54, 계획 §3).

- `attendance_days`: 수강생 × 날짜 한 행. HRD 공식 출결(입실·퇴실 분, 코드)만 (T53).
- `attendance_breaks`: 카메라 OFF 휴식·수업 중 ZEP 퇴실 구간 한 번 = 한 행. 근거 Slack 메시지(T28).
- `attendance_histories`: ZEP 참고 히스토리와 확인 필요 유형의 확인 상태 (T53·T54).
- `attendance_presences`: 수강생 ZEP 현재 상태 (수강생당 한 행, 날짜를 넘어 이어짐, T53 ⑥).
- `attendance_corrections`·`attendance_correction_histories`: 출결 정정 기록·근거 (T56·T57).
시각 중 HRD 입실·퇴실은 한국 시각의 자정부터 지난 분(HRD가 분 단위로 준다), ZEP 시각은 Slack `ts`.
영구 보관한다(현재 상태는 고쳐 씀). 허용 값·관계 CHECK와 부분 유니크·복합 FK는
마이그레이션 raw SQL에 있다.
"""

from typing import Any

from tortoise import fields, models

from app.contexts.attendance.domain.correction import CorrectionStatus
from app.contexts.attendance.domain.enums import (
    BreakKind,
    CheckResult,
    CheckStatus,
    HistoryType,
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
    kind = fields.CharEnumField(BreakKind, max_length=20)
    started_at = fields.DatetimeField()
    ended_at = fields.DatetimeField(null=True)  # 진행 중이면 NULL
    minutes = fields.SmallIntField(default=0)  # 수업 시간 안(시작 ~ 종료, 점심 제외) 분, 올림
    # 근거 Slack 메시지 (T28). 채널은 기수 설정의 ZEP 로그 채널
    start_message_ts = fields.CharField(max_length=32, null=True)
    start_message_text = fields.TextField(null=True)
    end_message_ts = fields.CharField(max_length=32, null=True)
    end_message_text = fields.TextField(null=True)
    # 그달 경고 순번 (1회 휴식 초과·경고 붙인 ZEP 퇴실, 시작 시각 순, T54·T61 ⑤)
    over_limit_seq = fields.SmallIntField(null=True)
    # 휴식으로 본 ZEP 퇴실 구간 (하루 휴식에 넣음, 자동·확인, T54·T60 ⑦)
    counted_as_break = fields.BooleanField(default=False)
    # 운영진이 경고를 취소함 (순번 없음, 다시 저절로 매기지 않음, T61 ⑤)
    warning_canceled = fields.BooleanField(default=False)
    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "attendance_breaks"
        unique_together = (("student", "kind", "started_at"),)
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
    # 확인 (T53): 확인 필요면 확인 대기 → 확인 완료(정정 불필요 / 정정 요청함)
    needs_check = fields.BooleanField(default=False)
    check_status = fields.CharEnumField(CheckStatus, max_length=20, null=True)
    check_result = fields.CharEnumField(CheckResult, max_length=30, null=True)
    checked_by: fields.ForeignKeyNullableRelation[Any] = fields.ForeignKeyField(
        "models.UserModel", related_name=False, null=True, on_delete=fields.SET_NULL
    )
    checked_at = fields.DatetimeField(null=True)
    memo = fields.TextField(null=True)
    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "attendance_histories"
        indexes = (
            ("student", "attend_date"),
            ("cohort", "attend_date"),
            ("cohort", "check_status"),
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
    # 진행 중 ZEP 퇴실 구간의 시작과 근거 메시지. 재입실 뒤 카메라를 켜면 지운다 (T62 ①)
    away_since = fields.DatetimeField(null=True)
    away_message_ts = fields.CharField(max_length=32, null=True)
    away_message_text = fields.TextField(null=True)
    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "attendance_presences"


class AttendanceCorrectionModel(models.Model):
    """출결 정정 기록 (T56·T57). 근거 히스토리는 `attendance_correction_histories`."""

    id = fields.UUIDField(primary_key=True, default=new_id)
    cohort: fields.ForeignKeyRelation[Any] = fields.ForeignKeyField(
        "models.CohortModel", related_name=False, on_delete=fields.RESTRICT
    )
    student: fields.ForeignKeyRelation[Any] = fields.ForeignKeyField(
        "models.StudentModel", related_name=False, on_delete=fields.RESTRICT
    )
    attend_date = fields.DateField()  # 한국 날짜
    status = fields.CharEnumField(CorrectionStatus, max_length=20)
    # 요청 내용: HRD 출결 코드 01·02·03·04·05, 입실·퇴실 시각(자정부터 분, 선택), 사유
    requested_code = fields.CharField(max_length=2)
    requested_entry_minute = fields.SmallIntField(null=True)
    requested_exit_minute = fields.SmallIntField(null=True)
    reason = fields.TextField()
    memo = fields.TextField(null=True)
    requested_by: fields.ForeignKeyNullableRelation[Any] = fields.ForeignKeyField(
        "models.UserModel", related_name=False, null=True, on_delete=fields.SET_NULL
    )
    requested_at = fields.DatetimeField()  # 처음 요청한 시각 (30일 기준)
    # 반영됐을 때 시각과 그때 HRD 값
    reflected_at = fields.DatetimeField(null=True)
    reflected_hrd_status_code = fields.CharField(max_length=2, null=True)
    reflected_hrd_entry_minute = fields.SmallIntField(null=True)
    reflected_hrd_exit_minute = fields.SmallIntField(null=True)
    closed_at = fields.DatetimeField(null=True)  # 미반영·취소된 시각
    canceled_by: fields.ForeignKeyNullableRelation[Any] = fields.ForeignKeyField(
        "models.UserModel", related_name=False, null=True, on_delete=fields.SET_NULL
    )
    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "attendance_corrections"
        indexes = (("cohort", "attend_date"), ("cohort", "status"), ("student", "attend_date"))


class AttendanceCorrectionHistoryModel(models.Model):
    """정정 기록의 근거 히스토리 (취소된 정정의 근거도 남는다)."""

    id = fields.UUIDField(primary_key=True, default=new_id)
    correction: fields.ForeignKeyRelation[Any] = fields.ForeignKeyField(
        "models.AttendanceCorrectionModel", related_name=False, on_delete=fields.CASCADE
    )
    history: fields.ForeignKeyRelation[Any] = fields.ForeignKeyField(
        "models.AttendanceHistoryModel", related_name=False, on_delete=fields.RESTRICT
    )
    created_at = fields.DatetimeField(auto_now_add=True)

    class Meta:
        table = "attendance_correction_histories"
        unique_together = (("correction", "history"),)
        indexes = (("history",),)
