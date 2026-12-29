"""attendance 컨텍스트 Tortoise 모델 (단일 app `models`, decisions B9·T24).

새 테이블은 출결 설정·기록(일자·휴식 구간·히스토리)·수강생 현재 상태·발송이다
(`docs/implement_plans/attendance_backend.md` §3, T53·T54).
수강생 ZEP·Discord·일시 감시 제외는 `students` 칸, 직원 Slack ID는 `employees` 칸, 과정 알림
채널은 `bootcamps` 칸, 변경 이력은 `audit_logs`에 둔다.
휴가 신청은 `vacation_requests`·`vacation_days`·`vacation_cancellations`(V1·V13).
check 제약·부분 유니크·DB 기본값은 마이그레이션 raw SQL로 건다.
"""

from app.contexts.attendance.infrastructure.models.delivery import AttendanceDeliveryModel
from app.contexts.attendance.infrastructure.models.records import (
    AttendanceBreakModel,
    AttendanceDayModel,
    AttendanceDayNoteModel,
    AttendanceHistoryModel,
    AttendancePresenceModel,
)
from app.contexts.attendance.infrastructure.models.settings import AttendanceSettingsModel
from app.contexts.attendance.infrastructure.models.vacation import (
    VacationCancellationModel,
    VacationDayModel,
    VacationRequestModel,
)

__all__ = [
    "AttendanceBreakModel",
    "AttendanceDayModel",
    "AttendanceDayNoteModel",
    "AttendanceDeliveryModel",
    "AttendanceHistoryModel",
    "AttendancePresenceModel",
    "AttendanceSettingsModel",
    "VacationCancellationModel",
    "VacationDayModel",
    "VacationRequestModel",
]
