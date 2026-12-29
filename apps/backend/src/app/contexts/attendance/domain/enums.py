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


class BreakReturn(StrEnum):
    """휴식이 복귀로 끝날 때의 근거 (T95 ④). 휴식은 접속 + 카메라 ON에서만 끝난다."""

    CAMERA_ON = "CAMERA_ON"  # 접속한 채 카메라 ON
    ZEP_REENTRY = "ZEP_REENTRY"  # 휴식 중 나갔다가 ZEP 재입실 뒤 카메라 ON


class HistoryType(StrEnum):
    """출결 히스토리 유형 10가지 (T94·T95). 수강생의 하루를 차례로 보여 준다.

    입실 점검은 히스토리 없이 DM만, 외출 처리 대상은 1회 초과의 경고 결정으로 본다 (T94).
    """

    HRD_ENTERED = "HRD_ENTERED"  # HRD 입실 완료 (HRD 조회에서 입실 시각 확인, 바뀌면 시각을 고침)
    HRD_EXITED = "HRD_EXITED"  # HRD 퇴실 완료
    ZEP_ENTERED = "ZEP_ENTERED"  # ZEP 입실 완료 (감시 시작 뒤 그날 처음 입장)
    READY = "READY"  # 수강 준비 완료 (그날 처음 ZEP 접속 + 카메라 ON)
    BREAK_START = "BREAK_START"  # 휴식 시작 (근거는 휴식 원인)
    BREAK_END = "BREAK_END"  # 휴식 종료 (근거는 복귀 근거·수업 종료, 감시 제외면 만들지 않음)
    BREAK_OVER_LIMIT = "BREAK_OVER_LIMIT"  # 1회 휴식 제한 초과 (경고 결정·외출 처리 대상)
    DAILY_BREAK_OVER = "DAILY_BREAK_OVER"  # 1일 휴식 제한 초과
    ABSENCE_TARGET = "ABSENCE_TARGET"  # 훈련 불참 시간 결석 기준 초과 (불참 ≥ 소정 절반)
    NO_CHECKOUT = "NO_CHECKOUT"  # 미퇴실 (00:10 조회)


# 수강생·날짜마다 한 번만 만드는 히스토리 (DB 부분 유일 인덱스와 같게)
ONCE_PER_DAY = frozenset(
    {
        HistoryType.HRD_ENTERED,
        HistoryType.HRD_EXITED,
        HistoryType.ZEP_ENTERED,
        HistoryType.READY,
        HistoryType.DAILY_BREAK_OVER,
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
    VACATION_ALERT = "VACATION_ALERT"  # 휴가 신청·취소 Slack 알림 (VA-3b, V15)
    VACATION_DM = "VACATION_DM"  # 휴가 처리 결과 수강생 DM (VA-3b, V15)


class SlackAlertKind(StrEnum):
    """운영진 Slack 알림 종류 (재설계 문서 15~19·21번, T87 ①·T89 ①). 기수 설정에서 끈다."""

    BREAK_OVER_LIMIT = "BREAK_OVER_LIMIT"  # 1회 휴식 제한 초과
    DAILY_BREAK_OVER = "DAILY_BREAK_OVER"  # 1일 휴식 제한 초과
    NON_PARTICIPATION = "NON_PARTICIPATION"  # 1일 제한 초과로 인한 훈련 불참 발생 (휴식 종료)
    ABSENCE_TARGET = "ABSENCE_TARGET"  # 훈련 불참 누적으로 인한 결석 처리 대상
    END_SUMMARY = "END_SUMMARY"  # 출결 특이사항 정리 (정규 일정 종료 1분 뒤, R-4)
    NO_CHECKOUT_SHARE = "NO_CHECKOUT_SHARE"  # 미퇴실자 공유 (다음 감시일 09:00, R-4)
    VACATION_REQUESTED = "VACATION_REQUESTED"  # 새 휴가 신청 (처리되면 결과 줄로 고침, V15)
    VACATION_CANCELED = "VACATION_CANCELED"  # 수강생 휴가 취소 (V15)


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
    VACATION_APPROVED = "VACATION_APPROVED"  # 휴가 승인 (V15)
    VACATION_REJECTED = "VACATION_REJECTED"  # 휴가 반려 (V15)
    VACATION_STAFF_CANCELED = "VACATION_STAFF_CANCELED"  # 운영진 직권 휴가 취소 (V15)
    VACATION_REFUNDED = "VACATION_REFUNDED"  # 휴가 취소 처리 완료(반납) (V15)


VACATION_SLACK_KINDS = frozenset(
    {SlackAlertKind.VACATION_REQUESTED, SlackAlertKind.VACATION_CANCELED}
)
VACATION_DM_KINDS = frozenset(
    {
        DmKind.VACATION_APPROVED,
        DmKind.VACATION_REJECTED,
        DmKind.VACATION_STAFF_CANCELED,
        DmKind.VACATION_REFUNDED,
    }
)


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

# 출결 알림 종류 (휴가 알림 빼고, 미리보기·시험 발송의 출결 묶음. 휴가 묶음은 VA-3b-2)
ATTENDANCE_SLACK_KINDS = tuple(k for k in SlackAlertKind if k not in VACATION_SLACK_KINDS)
ATTENDANCE_DM_KINDS = tuple(k for k in DmKind if k not in VACATION_DM_KINDS)
