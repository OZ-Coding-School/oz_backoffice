"""출결 값 종류와 기본값 (decisions T15·T19·T37·T39·T53·T54).

시각은 멘토링과 같이 한국 시각의 '자정부터 지난 분'(0~1440)으로 다룬다.
"""

from enum import StrEnum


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
    """확인 완료 결과 (T70: 조치 없음 · 휴식으로 처리 · 경고 취소 · 출결 정정 완료)."""

    NO_CORRECTION = "NO_CORRECTION"  # 조치 없음 (예전 '정정 불필요')
    BREAK_TREATED = "BREAK_TREATED"  # 휴식으로 처리 (ZEP 퇴실 구간, 경고 1회는 구간 순번으로)
    WARNING_CANCELED = "WARNING_CANCELED"  # 경고 취소 (1회 휴식 초과)
    CORRECTION_REQUESTED = "CORRECTION_REQUESTED"  # 출결 정정 완료 (정정 기록의 근거)
    EARLY_EXIT_FOLLOWED = "EARLY_EXIT_FOLLOWED"  # 조기 퇴실로 이어짐 (자동, T61 ⑥)


class CheckAction(StrEnum):
    """운영진이 고르는 처리 (T70 ②). 출결 정정 완료는 정정 기록 만들기로 한다."""

    NO_ACTION = "NO_ACTION"  # 조치 없음
    BREAK = "BREAK"  # 휴식으로 처리 (ZEP 퇴실 제한 초과·재입실, '경고 1회' 함께 고름)
    CANCEL_WARNING = "CANCEL_WARNING"  # 경고 취소 (1회 휴식 초과)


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
    STUDENT_DM = "STUDENT_DM"  # 수강생 Discord DM (AT-13c-2, T58 ⑦·T62)


class DmKind(StrEnum):
    """수강생 즉시 DM을 만든 일 (발송 큐에 저장, T60·T62). 문구는 보낼 때 고른다."""

    NO_ENTRY = "NO_ENTRY"  # 미입실 (지각 경계 분에 준비 전)
    LATE_ENTRY = "LATE_ENTRY"  # 'ZEP 입실 지연'
    BREAK_RETURN = "BREAK_RETURN"  # 휴식 복귀 (카메라 ON으로 끝난 휴식·자동 휴식 퇴실 구간)
    BREAK_OVER = "BREAK_OVER"  # '1회 휴식 초과' (첫 번째 / 두 번째부터는 보낼 때 순번으로)
    DAILY_BREAK_OVER = "DAILY_BREAK_OVER"  # '하루 휴식 초과'
    LOW_PARTICIPATION = "LOW_PARTICIPATION"  # '훈련 참여 시간 절반 미만'
    EARLY_EXIT = "EARLY_EXIT"  # '조기 퇴실' (조퇴 / 결석 예정은 보낼 때 참여 시간으로)
    MID_EXIT = "MID_EXIT"  # '중도 퇴실'
    # 운영진 처리 결과 (AT-13c-2b-1, T63): 확인할 때마다, 처리한 그날 안
    BREAK_TREATED = "BREAK_TREATED"  # ZEP 퇴실 제한 초과 → 휴식 처리
    BREAK_WARNED = "BREAK_WARNED"  # ZEP 퇴실 제한 초과 → 휴식 처리 + 경고 1회
    WARNING_CANCELED = "WARNING_CANCELED"  # 경고가 빠짐 (1회 휴식 초과 경고 취소 등)
    NO_CORRECTION = "NO_CORRECTION"  # '예정' DM을 받은 히스토리를 처음 정정 불필요로 확인
    # 출결 정정 (AT-13c-2b-2, T63): 만들 때·요청 출결 코드가 바뀐 수정·취소, 처리한 그날 안
    CORRECTION_CREATED = "CORRECTION_CREATED"
    CORRECTION_CHANGED = "CORRECTION_CHANGED"
    CORRECTION_CANCELED = "CORRECTION_CANCELED"


# 운영진 처리 결과 DM (근거 히스토리가 확인됐어도 보낸다)
CHECK_DM_KINDS = frozenset(
    {DmKind.BREAK_TREATED, DmKind.BREAK_WARNED, DmKind.WARNING_CANCELED, DmKind.NO_CORRECTION}
)
# 출결 정정 DM (근거는 정정 기록)
CORRECTION_DM_KINDS = frozenset(
    {DmKind.CORRECTION_CREATED, DmKind.CORRECTION_CHANGED, DmKind.CORRECTION_CANCELED}
)


class DmTemplate(StrEnum):
    """수강생 DM 고정 문구 (사용자 확정 `docs/attendance_student_dm_templates.md`, T58 ⑧)."""

    NO_ENTRY = "NO_ENTRY"  # 1. 미입실
    LATE_ENTRY = "LATE_ENTRY"  # 2. 지각
    BREAK_RETURN = "BREAK_RETURN"  # 3. 휴식 복귀
    BREAK_OVER_FIRST = "BREAK_OVER_FIRST"  # 4. 1회 휴식 초과 (그달 첫 번째, 경고)
    BREAK_OVER_REPEAT = "BREAK_OVER_REPEAT"  # 5. 1회 휴식 초과 (두 번째부터, 외출 예정)
    DAILY_BREAK_OVER = "DAILY_BREAK_OVER"  # 6. 하루 휴식 초과 (외출 예정)
    LOW_PARTICIPATION = "LOW_PARTICIPATION"  # 7. 참여 시간 절반 미만 (결석 예정)
    EARLY_LEAVE = "EARLY_LEAVE"  # 8. 조기 퇴실, 참여 시간 절반 이상 (조퇴 예정)
    EARLY_ABSENT = "EARLY_ABSENT"  # 9. 조기 퇴실, 참여 시간 절반 미만 (결석 예정)
    MID_EXIT = "MID_EXIT"  # A-1. 중도 퇴실
    BREAK_TREATED = "BREAK_TREATED"  # 10. ZEP 퇴실 ~ 재입실을 휴식 처리
    BREAK_WARNED = "BREAK_WARNED"  # A-4. 휴식 처리 + 경고 1회
    WARNING_CANCELED = "WARNING_CANCELED"  # A-3. 경고 취소
    NO_CORRECTION = "NO_CORRECTION"  # A-5. 정정 불필요 ('예정' DM을 받은 건)
    CORRECTION_CREATED = "CORRECTION_CREATED"  # A-6~A-14. 출결 정정 처리 (근거 유형별 줄)
    CORRECTION_CHANGED = "CORRECTION_CHANGED"  # A-15. 정정 수정 (요청 출결이 바뀜)
    CORRECTION_CANCELED = "CORRECTION_CANCELED"  # A-16. 정정 취소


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

MAX_CLOSED_DAYS = 366

# 알림 매니저로 보는 직위 이름 (T4: 과정 담당자 중 이 직위만 매니저)
MANAGER_POSITION_NAME = "운영 매니저"
