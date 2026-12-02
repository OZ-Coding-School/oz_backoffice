"""출결 감시 값 종류와 기본값 (decisions T1~T14).

원본: Auto_monitor `src/settings.ts`·`src/discordBot.ts`.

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


class DiscordMode(StrEnum):
    """수강생 Discord 안내 방식."""

    OFF = "OFF"
    DM = "DM"
    CHANNEL = "CHANNEL"


class DeliveryKind(StrEnum):
    ALERT = "ALERT"  # 20·25·30분 알림과 복귀 알림
    DAILY_SUMMARY = "DAILY_SUMMARY"  # 수업 종료 집계 요약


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


# 원본 기본값 (src/settings.ts defaultScheduleSettings)
DEFAULT_CLASS_DAYS = (1, 2, 3, 4, 5)  # 월~금 (ISO 요일)
DEFAULT_CLASS_START_MINUTE = 10 * 60  # 10:00
DEFAULT_CLASS_END_MINUTE = 18 * 60 + 50  # 18:50
DEFAULT_LUNCH_START_MINUTE = 11 * 60 + 50  # 11:50
DEFAULT_LUNCH_END_MINUTE = 12 * 60 + 50  # 12:50
DEFAULT_TRACKING_DELAY_MINUTES = 0
DEFAULT_CAMERA_ON_CONFIRM_MINUTES = 3
THRESHOLD_MINUTES = 20  # 기준 시간은 원본처럼 20분 고정 (설정 칸 없음)

# 원본 기본값 (src/discordBot.ts defaultDiscordBotConfig)
DEFAULT_DISCORD_COOLDOWN_MINUTES = 60
DEFAULT_ABSENCE_MESSAGE = (
    "{이름} 님, ZEP 접속이 확인되지 않아 안내드립니다.\n"
    "지금까지 {시간} 동안 ZEP에 접속하지 않으셨습니다. 확인하시고 ZEP에 다시 접속해 주세요."
)
DEFAULT_CAMERA_OFF_MESSAGE = (
    "{이름} 님, 카메라가 꺼져 있어 안내드립니다.\n"
    "지금까지 {시간} 동안 카메라가 꺼져 있습니다. 확인하시고 카메라를 켜 주세요."
)

# 원본 제한 (src/cloud/core.ts, src/settings.ts)
MAX_CHANNELS_PER_KIND = 5
MAX_IGNORED_NICKNAMES = 300

# 알림 매니저로 보는 직위 이름 (T4: 과정 담당자 중 이 직위만 매니저)
MANAGER_POSITION_NAME = "운영 매니저"
