"""디스코드 관리 값 종류 (decisions G1~G10, 원본 oz_discord_admin `docs/backend_db_schema.dbml`).

봇 연동(G3)에 쓰는 값(작업 종류·상태·실패 사유 코드)은 원본 문자열과 같게 둔다.
"""

from enum import StrEnum


class DiscordGuildType(StrEnum):
    """서버 종류. 기수 서버는 `cohorts.discord_guild_id`(G4), 나머지만 `discord_guilds`."""

    COHORT = "COHORT"  # 과정-기수 서버
    ALUMNI = "ALUMNI"  # 수료생 서버 (OZ.NEXT)
    INTERNSHIP = "INTERNSHIP"  # 취업지원 서버 (NEXT. X)


class BotTaskType(StrEnum):
    ROLE_AUTOMATION = "ROLE_AUTOMATION"  # 역할부여 자동화
    RESERVATION_MESSAGE = "RESERVATION_MESSAGE"  # 예약 메시지


class BotTaskScheduleType(StrEnum):
    CRON = "CRON"  # 반복 (Asia/Seoul)
    ONCE = "ONCE"  # 1회


class BotTaskExecutionBy(StrEnum):
    AUTO = "AUTO"  # 스케줄러
    USER = "USER"  # 운영진 수동 실행


class ExecutionStatus(StrEnum):
    """실행 상태. 만료·타임아웃은 FAILED + 실패 사유, CANCELED는 운영진 취소만."""

    PENDING = "PENDING"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELED = "CANCELED"


class CohortStage(StrEnum):
    """기수 단계 (G5: 모집 시작일만 있어 모집과 베이스캠프를 하나로 본다)."""

    PREPARING = "PREPARING"  # 모집 시작 전
    RECRUITING = "RECRUITING"  # 모집 시작일 ~ 개강 전날 (모집·베이스캠프)
    IN_PROGRESS = "IN_PROGRESS"  # 개강일 ~ 종강일
    FINISHED = "FINISHED"  # 종강 다음날부터


class MessageTemplateCategory(StrEnum):
    WEEKLY_SATISFACTION = "WEEKLY_SATISFACTION"  # 주간 운영만족도
    LEARNING_SATISFACTION = "LEARNING_SATISFACTION"  # 학습 만족도
    SCHEDULE_NOTICE = "SCHEDULE_NOTICE"  # 일정 공지
    ASSIGNMENT_NOTICE = "ASSIGNMENT_NOTICE"  # 과제 공지
    ETC = "ETC"  # 기타


class GuildTemplateApplicationStatus(StrEnum):
    PENDING = "PENDING"
    IN_PROGRESS = "IN_PROGRESS"
    SUCCEEDED = "SUCCEEDED"  # 실패 항목 없음
    FAILED = "FAILED"  # 실패 항목이 하나라도 있음 또는 중간에 멈춤


class ExecutionFailureReason(StrEnum):
    """실패 사유 코드 (원본 그대로, 봇 계약 G3). 분류는 코드에서 계산하고 저장하지 않는다."""

    EXPIRED_LATE_PICKUP = "EXPIRED_LATE_PICKUP"
    EXPIRED_UNCLAIMED = "EXPIRED_UNCLAIMED"
    TIMEOUT_NO_REPORT = "TIMEOUT_NO_REPORT"
    BOT_RESTARTED = "BOT_RESTARTED"
    GUILD_NOT_LINKED = "GUILD_NOT_LINKED"
    BOT_NOT_IN_GUILD = "BOT_NOT_IN_GUILD"
    CHANNEL_CREATE_FORBIDDEN = "CHANNEL_CREATE_FORBIDDEN"
    MESSAGE_SEND_FORBIDDEN = "MESSAGE_SEND_FORBIDDEN"
    DISCORD_FORBIDDEN = "DISCORD_FORBIDDEN"
    CRM_BASE_ID_MISSING = "CRM_BASE_ID_MISSING"
    KDT_ALIAS_MISSING = "KDT_ALIAS_MISSING"
    EMPLOYMENT_SHEET_ALIAS_MISSING = "EMPLOYMENT_SHEET_ALIAS_MISSING"
    MESSAGE_VALUE_REQUIRED = "MESSAGE_VALUE_REQUIRED"
    MESSAGE_TOO_LONG = "MESSAGE_TOO_LONG"
    MESSAGE_MISSING = "MESSAGE_MISSING"
    CHANNEL_NOT_FOUND = "CHANNEL_NOT_FOUND"
    CHANNEL_NAME_DUPLICATED = "CHANNEL_NAME_DUPLICATED"
    DISCORD_MESSAGE_REJECTED = "DISCORD_MESSAGE_REJECTED"
    DISCORD_API_ERROR = "DISCORD_API_ERROR"
    CHANNEL_HISTORY_UNAVAILABLE = "CHANNEL_HISTORY_UNAVAILABLE"
    AIRTABLE_API_ERROR = "AIRTABLE_API_ERROR"
    GOOGLE_SHEETS_API_ERROR = "GOOGLE_SHEETS_API_ERROR"
    QUEUE_PUBLISH_FAILED = "QUEUE_PUBLISH_FAILED"
    UNSUPPORTED_TASK_TYPE = "UNSUPPORTED_TASK_TYPE"
    UNSUPPORTED_GUILD_TYPE = "UNSUPPORTED_GUILD_TYPE"
    GUILD_TASK_NOT_SUPPORTED = "GUILD_TASK_NOT_SUPPORTED"
    UNEXPECTED_ERROR = "UNEXPECTED_ERROR"
    UNKNOWN = "UNKNOWN"


MESSAGE_BODY_MAX_LENGTH = 2000  # 디스코드 메시지 길이 한도
MAX_EXECUTION_ATTEMPTS = 2  # 봇 재시작 후 재처리까지
