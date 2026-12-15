"""출결 값 종류와 기본값 (decisions T15·T19·T37·T39~T43).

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


class LogCategory(StrEnum):
    """DM 문구 구분 (T19). 알림 PR(AT-13)에서 새 확인 항목에 맞춰 다시 정한다(T37)."""

    NORMAL_ENTRY = "NORMAL_ENTRY"  # 정상 입실
    LATE_ENTRY = "LATE_ENTRY"  # 지각 입실
    NO_ENTRY = "NO_ENTRY"  # 미입실
    NORMAL_EXIT = "NORMAL_EXIT"  # 정상 퇴실
    EARLY_EXIT = "EARLY_EXIT"  # 조기 퇴실
    NORMAL_BREAK = "NORMAL_BREAK"  # 정상 휴식
    BREAK_OVER_LIMIT = "BREAK_OVER_LIMIT"  # 회당 휴식시간 초과
    DAILY_BREAK_OVER_LIMIT = "DAILY_BREAK_OVER_LIMIT"  # 휴식시간 총량 초과


class FinalAttendance(StrEnum):
    """최종 출결 (T41). 하루에 여럿일 수 있어 배열로 둔다."""

    PRESENT = "PRESENT"  # 정상 출석
    OUTING = "OUTING"  # 외출
    LATE = "LATE"  # 지각
    EARLY_LEAVE = "EARLY_LEAVE"  # 조퇴
    ABSENT = "ABSENT"  # 결석
    VACATION = "VACATION"  # 휴가
    CHECK_REQUIRED = "CHECK_REQUIRED"  # 확인 필요 (미처리 확인 항목)


class BreakKind(StrEnum):
    """휴식 기록 종류 (T39·T43)."""

    CAMERA_OFF = "CAMERA_OFF"  # 카메라 OFF 휴식 (휴식 한도에 넣음)
    ZEP_EXIT = "ZEP_EXIT"  # 수업 중 ZEP 퇴실 구간 (한도에 넣지 않음)


class IssueType(StrEnum):
    """확인 항목 유형 (T40)."""

    ZEP_LATE_ENTRY = "ZEP_LATE_ENTRY"  # ZEP 입실 지연 (5-2)
    BREAK_WARNING = "BREAK_WARNING"  # 1회 휴식 초과, 그달 첫 번째
    BREAK_OUTING_REQUIRED = "BREAK_OUTING_REQUIRED"  # 1회 휴식 초과, 그달 두 번째부터
    DAILY_BREAK_EXCEEDED = "DAILY_BREAK_EXCEEDED"  # 하루 휴식 총량 초과
    ZEP_REENTRY = "ZEP_REENTRY"  # 수업 중 ZEP 퇴실 후 재입실 (7-2)
    EARLY_EXIT = "EARLY_EXIT"  # 조기 퇴실 (카메라 꺼진 채 종료 포함, 7-2)
    LATE_CHECKOUT = "LATE_CHECKOUT"  # 늦은 퇴실 (퇴실 마감 뒤 QR)
    NO_CHECKOUT = "NO_CHECKOUT"  # 미퇴실
    NO_PARTICIPATION = "NO_PARTICIPATION"  # 종일 미참여 (종일 ZEP 미접속·카메라 안 켬, 8-4)


class IssueStatus(StrEnum):
    OPEN = "OPEN"  # 확인 필요
    RESOLVED = "RESOLVED"  # 처리 완료


class IssueResult(StrEnum):
    """확인 항목 처리 결과 (T40)."""

    OUTING = "OUTING"  # 외출
    LATE = "LATE"  # 지각
    EARLY_LEAVE = "EARLY_LEAVE"  # 조퇴
    ABSENT = "ABSENT"  # 결석
    BREAK = "BREAK"  # 휴식 처리
    NOT_APPLICABLE = "NOT_APPLICABLE"  # 해당없음


class IssueReason(StrEnum):
    """확인 항목 처리 사유 (T40). 기타는 메모 필수."""

    NETWORK = "NETWORK"  # 네트워크 장애
    ZEP_ERROR = "ZEP_ERROR"  # ZEP 오류
    DEVICE = "DEVICE"  # 장비 문제
    POWER_OUTAGE = "POWER_OUTAGE"  # 정전
    HRD_OUTAGE = "HRD_OUTAGE"  # HRD 장애
    PRE_SHARED = "PRE_SHARED"  # 사전 공유
    OTHER = "OTHER"  # 기타


class HrdRecheckResult(StrEnum):
    """HRD 반영 체크 뒤 다음 날 재조회 결과 (T40)."""

    MATCH = "MATCH"  # 일치
    MISMATCH = "MISMATCH"  # 불일치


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


# 기수 출결 설정 기본값 (T37)
DEFAULT_CLASS_DAYS = (1, 2, 3, 4, 5)  # 월~금 (ISO 요일)
DEFAULT_ENTRY_MINUTE = 10 * 60  # 일정 시작 10:00
DEFAULT_EXIT_MINUTE = 18 * 60 + 50  # 일정 종료 18:50
DEFAULT_LATE_GRACE_MINUTES = 10  # ZEP 미입실 유예
DEFAULT_LUNCH_START_MINUTE = 11 * 60 + 50  # 11:50
DEFAULT_LUNCH_END_MINUTE = 12 * 60 + 50  # 12:50
DEFAULT_BREAK_LIMIT_MINUTES = 20  # 1회 휴식 제한
MIN_BREAK_LIMIT_MINUTES = 10
MAX_BREAK_LIMIT_MINUTES = 30
DEFAULT_CHECKOUT_DEADLINE_MINUTES = 60  # 퇴실 마감 = 일정 종료 + 이 분 (T36)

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
