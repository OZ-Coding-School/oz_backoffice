"""attendance 컨텍스트 Tortoise 모델 (단일 app `models`, decisions B9·T14).

새 테이블은 5개다(`docs/implement_plans/attendance_backend.md` §3.2).
수강생 ZEP·Discord·일시 감시 제외는 `students` 칸, 직원 Slack ID는 `employees` 칸,
변경 이력은 `audit_logs`, 단기 중복 방지 데이터는 Redis에 둔다.
check 제약·배열 길이·GIN 인덱스·DB 기본값은 마이그레이션 raw SQL로 건다.
"""

from app.contexts.attendance.infrastructure.models.delivery import AttendanceDeliveryModel
from app.contexts.attendance.infrastructure.models.pipeline import (
    AttendanceCohortStateModel,
    AttendanceDailyReportModel,
    AttendanceInboxEventModel,
)
from app.contexts.attendance.infrastructure.models.settings import AttendanceSettingsModel

__all__ = [
    "AttendanceCohortStateModel",
    "AttendanceDailyReportModel",
    "AttendanceDeliveryModel",
    "AttendanceInboxEventModel",
    "AttendanceSettingsModel",
]
