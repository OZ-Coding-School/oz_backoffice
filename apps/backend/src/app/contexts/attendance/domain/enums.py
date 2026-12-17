"""출결 값 종류와 기본값 (decisions T15·T19·T37·T39·T53·T54).

시각은 멘토링과 같이 한국 시각의 '자정부터 지난 분'(0~1440)으로 다룬다.
"""

from enum import StrEnum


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


class BreakKind(StrEnum):
    """휴식 기록 종류 (T39·T43)."""

    CAMERA_OFF = "CAMERA_OFF"  # 카메라 OFF 휴식 (휴식 한도에 넣음)
    ZEP_EXIT = "ZEP_EXIT"  # 수업 중 ZEP 퇴실 구간 (한도에 넣지 않음)


class HistoryType(StrEnum):
    """ZEP 참고 히스토리 유형 (T53·T54·T55·T61)."""

    FIRST_ENTRY = "FIRST_ENTRY"  # 최초 입실 (그날 첫 ZEP 입장)
    READY = "READY"  # 수강 준비 완료 (그날 ZEP 입실 + 카메라 ON을 처음 맞춤, T55)
    EXIT = "EXIT"  # 퇴실 (감시 구간 안, 수업 시간 밖 ZEP 퇴장)
    MID_EXIT = "MID_EXIT"  # 중도 퇴실 (수업 시간(점심 제외) 중 ZEP 퇴장, T61)
    REENTRY = "REENTRY"  # 재입실 (감시 구간 안 두 번째부터의 입장)
    EXIT_OVER_LIMIT = "EXIT_OVER_LIMIT"  # ZEP 퇴실 제한 초과 (퇴실 구간이 1회 제한을 넘음, T61)
    ZEP_LATE_ENTRY = "ZEP_LATE_ENTRY"  # ZEP 입실 지연 (5-2)
    BREAK_OVER_LIMIT = "BREAK_OVER_LIMIT"  # 1회 휴식 제한 초과
    DAILY_BREAK_EXCEEDED = "DAILY_BREAK_EXCEEDED"  # 하루 휴식 제한 초과
    LOW_PARTICIPATION = "LOW_PARTICIPATION"  # 훈련 참여 시간 절반 미만 (T60 ④)
    EARLY_EXIT = "EARLY_EXIT"  # 조기 퇴실 (중도 퇴실 뒤 종료까지 돌아오지 않음, T60 ⑥)
    LATE_CHECKOUT = "LATE_CHECKOUT"  # 늦은 퇴실 (퇴실 마감 뒤 QR)
    NO_CHECKOUT = "NO_CHECKOUT"  # 미퇴실
    NO_PARTICIPATION = "NO_PARTICIPATION"  # 종일 미참여 (종일 ZEP 미접속·카메라 안 켬, 8-4)


# 수강생·날짜마다 한 번만 만드는 히스토리 (DB 부분 유일 인덱스와 같게)
ONCE_PER_DAY = frozenset(
    {
        HistoryType.FIRST_ENTRY,
        HistoryType.READY,
        HistoryType.ZEP_LATE_ENTRY,
        HistoryType.DAILY_BREAK_EXCEEDED,
        HistoryType.LOW_PARTICIPATION,
        HistoryType.EARLY_EXIT,
        HistoryType.LATE_CHECKOUT,
        HistoryType.NO_CHECKOUT,
        HistoryType.NO_PARTICIPATION,
    }
)


class CheckStatus(StrEnum):
    """확인 필요 히스토리의 확인 상태 (T53)."""

    PENDING = "PENDING"  # 확인 대기
    DONE = "DONE"  # 확인 완료


class CheckResult(StrEnum):
    NO_CORRECTION = "NO_CORRECTION"  # 정정 불필요
    CORRECTION_REQUESTED = "CORRECTION_REQUESTED"  # 정정 요청함 (HRD-Net 직권 정정)
    EARLY_EXIT_FOLLOWED = "EARLY_EXIT_FOLLOWED"  # 조기 퇴실로 이어짐 (자동, T61 ⑥)


class BreakTreatment(StrEnum):
    """ZEP 퇴실 구간 처리 (확인할 때 고름, T60 ⑦·T61 ④)."""

    BREAK = "BREAK"  # 휴식 처리 (경고 없음, 장애)
    BREAK_WITH_WARNING = "BREAK_WITH_WARNING"  # 휴식 처리 + 경고 1회 (단순 휴식)
    NOT_BREAK = "NOT_BREAK"  # 휴식에 넣지 않음


class WarningDecision(StrEnum):
    """1회 휴식 초과 경고 (확인할 때 고름, T60 ⑧·T61 ①)."""

    KEEP = "KEEP"  # 경고 유지
    CANCEL = "CANCEL"  # 경고 취소 (장애)


class DeliveryKind(StrEnum):
    HISTORY_ALERT = "HISTORY_ALERT"  # 수업 중 확인 필요 히스토리 즉시 알림 (T58 ①)
    DAILY_SUMMARY = "DAILY_SUMMARY"  # 아침 요약 (AT-13b)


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
