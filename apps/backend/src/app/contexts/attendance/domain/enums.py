"""출결 감시 값 종류와 기본값 (decisions T15·T19·T20·T22·T23).

시각은 멘토링과 같이 한국 시각의 '자정부터 지난 분'(0~1440)으로 다룬다.
"""

from enum import StrEnum


class AttendanceStatus(StrEnum):
    """기수 출결 운영 상태 (원본 lifecycle)."""

    DRAFT = "DRAFT"  # 준비 중
    RUNNING = "RUNNING"  # 감시 중
    PAUSED = "PAUSED"  # 중지
    COMPLETED = "COMPLETED"  # 종료
    ARCHIVED = "ARCHIVED"  # 보관


class AdminBasis(StrEnum):
    """행정 처리(외출 처리) 기준 (T19). 고른 쪽 초과가 '조치 필요', 다른 쪽은 '확인 필요'."""

    PER_BREAK = "PER_BREAK"  # 회당 휴식시간 초과
    DAILY_TOTAL = "DAILY_TOTAL"  # 휴식시간 총량 초과


class ZepEventType(StrEnum):
    ATTENDANCE = "ATTENDANCE"  # 입실·퇴실
    CAMERA = "CAMERA"  # 카메라 (휴식)


class LogCategory(StrEnum):
    """판정 구분 (T20·T23)."""

    NORMAL_ENTRY = "NORMAL_ENTRY"  # 정상 입실
    LATE_ENTRY = "LATE_ENTRY"  # 지각 입실
    NO_ENTRY = "NO_ENTRY"  # 미입실
    NORMAL_EXIT = "NORMAL_EXIT"  # 정상 퇴실
    EARLY_EXIT = "EARLY_EXIT"  # 조기 퇴실
    NORMAL_BREAK = "NORMAL_BREAK"  # 정상 휴식
    BREAK_OVER_LIMIT = "BREAK_OVER_LIMIT"  # 회당 휴식시간 초과
    DAILY_BREAK_OVER_LIMIT = "DAILY_BREAK_OVER_LIMIT"  # 휴식시간 총량 초과


class LogStatus(StrEnum):
    NORMAL = "NORMAL"  # 정상
    CHECK_REQUIRED = "CHECK_REQUIRED"  # 확인 필요
    ACTION_REQUIRED = "ACTION_REQUIRED"  # 조치 필요
    RESOLVED = "RESOLVED"  # 처리 완료


class ResolutionReason(StrEnum):
    """사유 처리 (T22). 목록은 코드에 고정한다."""

    NETWORK = "NETWORK"  # 네트워크 장애(재접속)
    PRE_APPROVED = "PRE_APPROVED"  # 사전 승인(지각·외출·조퇴)
    OUTING_ADMIN = "OUTING_ADMIN"  # 외출 처리(행정)
    BREAK_HANDLED = "BREAK_HANDLED"  # 휴식 시간 처리
    OTHER = "OTHER"  # 기타 (메모 필수)


class DeliveryKind(StrEnum):
    LOG_ALERT = "LOG_ALERT"  # 정상이 아닌 판정 알림 (T21)
    DAILY_SUMMARY = "DAILY_SUMMARY"  # 수업 종료 요약


class DeliveryChannel(StrEnum):
    SLACK = "SLACK"
    DISCORD = "DISCORD"


class DeliveryStatus(StrEnum):
    """발송 상태 머신 (원본 outbox): pending → sending → sent | failed | uncertain | cancelled.

    uncertain(전달 여부 불명)은 자동 재발송하지 않고 운영진 확인 처리로만 바꾼다.
    """

    PENDING = "PENDING"
    SENDING = "SENDING"
    SENT = "SENT"
    FAILED = "FAILED"
    UNCERTAIN = "UNCERTAIN"
    CANCELLED = "CANCELLED"


# 기수 감시 설정 기본값 (T19)
DEFAULT_CLASS_DAYS = (1, 2, 3, 4, 5)  # 월~금 (ISO 요일)
DEFAULT_ENTRY_MINUTE = 10 * 60 + 10  # 10:10
DEFAULT_EXIT_MINUTE = 18 * 60 + 40  # 18:40
DEFAULT_LATE_GRACE_MINUTES = 10
DEFAULT_LUNCH_START_MINUTE = 11 * 60 + 50  # 11:50
DEFAULT_LUNCH_END_MINUTE = 12 * 60 + 50  # 12:50
DEFAULT_BREAK_LIMIT_MINUTES = 20
DEFAULT_DAILY_BREAK_LIMIT_MINUTES = 60
DEFAULT_ADMIN_BASIS = AdminBasis.DAILY_TOTAL
DEFAULT_REENTRY_WAIT_MINUTES = 10

# 수강생 Discord DM을 보내는 구분 (정상이 아닌 판정, T19·T21)
DM_CATEGORIES = (
    LogCategory.LATE_ENTRY,
    LogCategory.NO_ENTRY,
    LogCategory.EARLY_EXIT,
    LogCategory.BREAK_OVER_LIMIT,
    LogCategory.DAILY_BREAK_OVER_LIMIT,
)
DEFAULT_DM_MESSAGES: dict[str, str] = {
    LogCategory.LATE_ENTRY: (
        "{이름} 님, 오늘 입실이 입실 시간보다 늦게 확인되어 안내드립니다.\n"
        "사정이 있었다면 담당 매니저에게 알려 주세요."
    ),
    LogCategory.NO_ENTRY: (
        "{이름} 님, 입실 시간이 지났지만 ZEP 입실이 확인되지 않아 안내드립니다.\n"
        "ZEP에 접속해 주세요."
    ),
    LogCategory.EARLY_EXIT: (
        "{이름} 님, 수업 시간 중 ZEP에서 나간 뒤 돌아오지 않아 안내드립니다.\n"
        "사정이 있었다면 담당 매니저에게 알려 주세요."
    ),
    LogCategory.BREAK_OVER_LIMIT: (
        "{이름} 님, 한 번의 휴식 시간이 기준을 넘어 안내드립니다.\n카메라를 켜 주세요."
    ),
    LogCategory.DAILY_BREAK_OVER_LIMIT: (
        "{이름} 님, 오늘 휴식 시간 합계가 기준을 넘어 안내드립니다.\n카메라를 켜 주세요."
    ),
}
DM_MESSAGE_MAX_LENGTH = 1000
MAX_CLOSED_DAYS = 366

# 알림 매니저로 보는 직위 이름 (T4: 과정 담당자 중 이 직위만 매니저)
MANAGER_POSITION_NAME = "운영 매니저"
