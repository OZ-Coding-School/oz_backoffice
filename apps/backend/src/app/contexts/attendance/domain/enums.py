"""출결 값 종류와 기본값 (decisions T15·T19·T37·T39·T53·T54).

시각은 멘토링과 같이 한국 시각의 '자정부터 지난 분'(0~1440)으로 다룬다.
"""

from enum import StrEnum


class BreakKind(StrEnum):
    """휴식이 시작된 원인 (T80 ③). 휴식은 하나의 종류이고 이 칸은 원인만 남긴다."""

    CAMERA_OFF = "CAMERA_OFF"  # 접속한 채 카메라 OFF
    ZEP_EXIT = "ZEP_EXIT"  # ZEP 퇴장 (또는 계산 시작 때 미접속)


class BreakEndReason(StrEnum):
    """휴식이 끝난 이유 (T84 ④)."""

    RETURNED = "RETURNED"  # ZEP 접속 + 카메라 ON으로 복귀
    CLASS_END = "CLASS_END"  # 정규 일정 종료 시각에 닫음
    EXCLUDED = "EXCLUDED"  # 하차·일시 감시 제외로 닫음


class WarningDecision(StrEnum):
    """1회 휴식 제한 초과의 경고 결정 (T82)."""

    PENDING = "PENDING"  # 결정 대기
    NO_SANCTION = "NO_SANCTION"  # 제재 없음 (사유 필수)
    WARNED = "WARNED"  # 경고 처리


class HistoryGroup(StrEnum):
    """히스토리 묶음 (재설계 계획 §4)."""

    RECORD = "RECORD"  # 기록
    ENTRY_CHECK = "ENTRY_CHECK"  # 입실 점검
    ALERT = "ALERT"  # 알림
    CORRECTION = "CORRECTION"  # 정정 필요


class HistoryType(StrEnum):
    """출결 히스토리 유형 (재설계 계획 §4, T80~T84)."""

    # 기록
    ZEP_ENTER = "ZEP_ENTER"  # ZEP 입장 (24시간)
    ZEP_EXIT = "ZEP_EXIT"  # ZEP 퇴장 (24시간)
    READY = "READY"  # 수강 준비 완료 (그날 처음 ZEP 접속 + 카메라 ON)
    BREAK_START = "BREAK_START"  # 휴식 시작
    BREAK_END = "BREAK_END"  # 휴식 종료 (복귀·수업 종료, 불참으로 본 분, T84)
    # 입실 점검 (R-3에서 만든다)
    QR_MISSING = "QR_MISSING"  # QR 미스캔 (정상 입실 마감 5분 전)
    ZEP_ABSENT = "ZEP_ABSENT"  # ZEP 미입실 (마감 1분 뒤)
    CAMERA_OFF = "CAMERA_OFF"  # 카메라 OFF (마감 1분 뒤)
    # 알림
    BREAK_OVER_LIMIT = "BREAK_OVER_LIMIT"  # 1회 휴식 제한 초과 (경고 결정)
    DAILY_BREAK_OVER = "DAILY_BREAK_OVER"  # 1일 휴식 제한 초과
    # 정정 필요
    OUTING_TARGET = "OUTING_TARGET"  # 외출 처리 대상 (경고 처리로 월 2회 이상, R-3)
    ABSENCE_TARGET = "ABSENCE_TARGET"  # 결석 처리 대상 (불참 ≥ 소정 절반)
    NO_CHECKOUT = "NO_CHECKOUT"  # 미퇴실 (00:10 조회)


HISTORY_GROUPS: dict[HistoryType, HistoryGroup] = {
    HistoryType.ZEP_ENTER: HistoryGroup.RECORD,
    HistoryType.ZEP_EXIT: HistoryGroup.RECORD,
    HistoryType.READY: HistoryGroup.RECORD,
    HistoryType.BREAK_START: HistoryGroup.RECORD,
    HistoryType.BREAK_END: HistoryGroup.RECORD,
    HistoryType.QR_MISSING: HistoryGroup.ENTRY_CHECK,
    HistoryType.ZEP_ABSENT: HistoryGroup.ENTRY_CHECK,
    HistoryType.CAMERA_OFF: HistoryGroup.ENTRY_CHECK,
    HistoryType.BREAK_OVER_LIMIT: HistoryGroup.ALERT,
    HistoryType.DAILY_BREAK_OVER: HistoryGroup.ALERT,
    HistoryType.OUTING_TARGET: HistoryGroup.CORRECTION,
    HistoryType.ABSENCE_TARGET: HistoryGroup.CORRECTION,
    HistoryType.NO_CHECKOUT: HistoryGroup.CORRECTION,
}

# 수강생·날짜마다 한 번만 만드는 히스토리 (DB 부분 유일 인덱스와 같게)
ONCE_PER_DAY = frozenset(
    {
        HistoryType.READY,
        HistoryType.QR_MISSING,
        HistoryType.ZEP_ABSENT,
        HistoryType.CAMERA_OFF,
        HistoryType.DAILY_BREAK_OVER,
        HistoryType.OUTING_TARGET,
        HistoryType.ABSENCE_TARGET,
        HistoryType.NO_CHECKOUT,
    }
)
# 휴식마다 한 번만 만드는 히스토리
ONCE_PER_BREAK = frozenset(
    {HistoryType.BREAK_START, HistoryType.BREAK_END, HistoryType.BREAK_OVER_LIMIT}
)


class DeliveryKind(StrEnum):
    HISTORY_ALERT = "HISTORY_ALERT"  # 히스토리 Slack 즉시 알림 (종류는 `SlackAlertKind`)
    STUDENT_DM = "STUDENT_DM"  # 수강생 Discord DM (종류는 `DmKind`)
    DAILY_SUMMARY = "DAILY_SUMMARY"  # 기수 × 날짜 Slack 요약 (종료 요약·미퇴실 공유, R-4)


class SlackAlertKind(StrEnum):
    """운영진 Slack 알림 종류 (재설계 문서 15~19·21번, T87 ①·T89 ①). 기수 설정에서 끈다."""

    BREAK_OVER_LIMIT = "BREAK_OVER_LIMIT"  # 1회 휴식 제한 초과
    DAILY_BREAK_OVER = "DAILY_BREAK_OVER"  # 1일 휴식 제한 초과
    NON_PARTICIPATION = "NON_PARTICIPATION"  # 1일 제한 초과로 인한 훈련 불참 발생 (휴식 종료)
    ABSENCE_TARGET = "ABSENCE_TARGET"  # 훈련 불참 누적으로 인한 결석 처리 대상
    END_SUMMARY = "END_SUMMARY"  # 출결 특이사항 정리 (정규 일정 종료 1분 뒤, R-4)
    NO_CHECKOUT_SHARE = "NO_CHECKOUT_SHARE"  # 미퇴실자 공유 (다음 감시일 09:00, R-4)


class DmKind(StrEnum):
    """수강생 Discord DM 종류 (재설계 문서 7·8·15~18·21번, T87 ①·T88 ⑤·T89 ①). 기수별로 끈다."""

    QR_MISSING = "QR_MISSING"  # HRD 입실 QR 미스캔 (정상 입실 마감 5분 전)
    ZEP_ABSENT = "ZEP_ABSENT"  # ZEP 미입실 (마감 1분 뒤)
    CAMERA_OFF = "CAMERA_OFF"  # 카메라 OFF (마감 1분 뒤)
    BREAK_OVER_LIMIT = "BREAK_OVER_LIMIT"  # 1회 휴식 제한 초과
    DAILY_BREAK_OVER = "DAILY_BREAK_OVER"  # 1일 휴식 제한 초과
    BREAK_REMAINING = "BREAK_REMAINING"  # 잔여 휴식시간 안내 (휴식 종료, 초과 없음)
    BREAK_OVERUSE = "BREAK_OVERUSE"  # 휴식 초과 사용 안내 (휴식 종료, 일부·이미 초과 두 문구)
    ABSENCE_TARGET = "ABSENCE_TARGET"  # 결석 처리 예정
    WARNING_CONFIRMED = "WARNING_CONFIRMED"  # 경고 부여 확정 ([경고 처리]를 누르면, R-3b)
    OUTING_TARGET = "OUTING_TARGET"  # 외출 처리 예정 (경고 처리로 그달 2회 이상, R-3b)
    NO_CHECKOUT = "NO_CHECKOUT"  # 퇴실 QR 미이행 자동 결석 안내 (다음 감시일 09:00, R-4)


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
QR_GRACE_MINUTES = 10  # HRD: 시작 후 10분까지 정상 입실, 종료 10분 전부터 정상 퇴실
DEFAULT_LUNCH_START_MINUTE = 11 * 60 + 50  # 11:50
DEFAULT_LUNCH_END_MINUTE = 12 * 60 + 50  # 12:50
DEFAULT_BREAK_LIMIT_MINUTES = 20  # 1회 휴식 제한
MIN_BREAK_LIMIT_MINUTES = 10
MAX_BREAK_LIMIT_MINUTES = 30

MAX_CLOSED_DAYS = 366

# 알림 매니저로 보는 직위 이름 (T4: 과정 담당자 중 이 직위만 매니저)
MANAGER_POSITION_NAME = "운영 매니저"
