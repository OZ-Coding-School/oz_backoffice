"""봇 작업 실행 이력 (decisions G3·G15, 원본 실행 이력·실패 사유 분류).

상태: PENDING → IN_PROGRESS → COMPLETED·FAILED, 대기(PENDING)만 운영진이 취소(CANCELED).
상태 바꾸기는 조건부 UPDATE(지금 상태가 맞을 때만)라 취소와 시작이 겹쳐도 하나만 된다.
기수 대상 실행은 대상·기수가 있고, 서버 대상 실행은 둘 다 없다.
"""

import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any, Protocol

from app.contexts.discord.domain.alumni_dashboard import GuildRun
from app.contexts.discord.domain.dashboard import CohortRun, RoleRun
from app.contexts.discord.domain.enums import (
    BotTaskExecutionBy,
    BotTaskType,
    DiscordGuildType,
    ExecutionFailureReason,
    ExecutionStatus,
)
from app.shared.ids import new_id

EXPIRE_AFTER = timedelta(minutes=30)  # 정기 실행은 예정 시각 30분이 지나면 실행하지 않는다
MEMBER_RESULT_KEYS = ("members", "members_truncated")  # 역할부여 실패 멤버 (상세에만)


class FailureCategory(StrEnum):
    """실패 사유 분류 — 코드에서 계산한다(저장하지 않음). 대시보드 집계·목록 필터."""

    EXPIRED = "EXPIRED"
    TIMEOUT = "TIMEOUT"
    BOT_RESTARTED = "BOT_RESTARTED"
    GUILD = "GUILD"
    PERMISSION = "PERMISSION"
    SETTING = "SETTING"
    EXTERNAL = "EXTERNAL"
    UNSUPPORTED = "UNSUPPORTED"
    UNKNOWN = "UNKNOWN"


_R, _C = ExecutionFailureReason, FailureCategory
FAILURE_CATEGORIES: dict[ExecutionFailureReason, FailureCategory] = {
    _R.EXPIRED_LATE_PICKUP: _C.EXPIRED,
    _R.EXPIRED_UNCLAIMED: _C.EXPIRED,
    _R.TIMEOUT_NO_REPORT: _C.TIMEOUT,
    _R.BOT_RESTARTED: _C.BOT_RESTARTED,
    _R.GUILD_NOT_LINKED: _C.GUILD,
    _R.BOT_NOT_IN_GUILD: _C.GUILD,
    _R.CHANNEL_CREATE_FORBIDDEN: _C.PERMISSION,
    _R.MESSAGE_SEND_FORBIDDEN: _C.PERMISSION,
    _R.DISCORD_FORBIDDEN: _C.PERMISSION,
    _R.CRM_BASE_ID_MISSING: _C.SETTING,
    _R.KDT_ALIAS_MISSING: _C.SETTING,
    _R.EMPLOYMENT_SHEET_ALIAS_MISSING: _C.SETTING,
    _R.MESSAGE_VALUE_REQUIRED: _C.SETTING,
    _R.MESSAGE_TOO_LONG: _C.SETTING,
    _R.MESSAGE_MISSING: _C.SETTING,
    _R.CHANNEL_NOT_FOUND: _C.SETTING,
    _R.CHANNEL_NAME_DUPLICATED: _C.SETTING,
    _R.DISCORD_MESSAGE_REJECTED: _C.EXTERNAL,
    _R.DISCORD_API_ERROR: _C.EXTERNAL,
    _R.CHANNEL_HISTORY_UNAVAILABLE: _C.EXTERNAL,
    _R.AIRTABLE_API_ERROR: _C.EXTERNAL,
    _R.GOOGLE_SHEETS_API_ERROR: _C.EXTERNAL,
    _R.QUEUE_PUBLISH_FAILED: _C.EXTERNAL,
    _R.UNSUPPORTED_TASK_TYPE: _C.UNSUPPORTED,
    _R.UNSUPPORTED_GUILD_TYPE: _C.UNSUPPORTED,
    _R.GUILD_TASK_NOT_SUPPORTED: _C.UNSUPPORTED,
    _R.UNEXPECTED_ERROR: _C.UNKNOWN,
    _R.UNKNOWN: _C.UNKNOWN,
}


def failure_category(reason: ExecutionFailureReason | None) -> FailureCategory | None:
    return None if reason is None else FAILURE_CATEGORIES[reason]


def reasons_of(category: FailureCategory) -> list[ExecutionFailureReason]:
    return [reason for reason, value in FAILURE_CATEGORIES.items() if value is category]


def without_members(result: dict[str, Any] | None) -> dict[str, Any] | None:
    """목록 응답에서는 역할부여 실패 멤버 목록을 뺀다 (원본 규칙)."""
    if result is None:
        return None
    return {k: v for k, v in result.items() if k not in MEMBER_RESULT_KEYS}


@dataclass(kw_only=True, eq=False)
class Execution:
    id: uuid.UUID
    bot_task_id: int
    target_id: int | None = None  # 기수 대상 실행이면 대상 ID
    cohort_id: uuid.UUID | None = None
    execution_by: BotTaskExecutionBy = BotTaskExecutionBy.AUTO
    executed_by: uuid.UUID | None = None  # 수동 실행 요청자
    status: ExecutionStatus = ExecutionStatus.PENDING
    scheduled_at: datetime | None = None
    dry_run: bool = False
    notify_nickname: bool = False
    message_body: str | None = None  # 변수를 채운 본문 (예약 메시지)
    result: dict[str, Any] | None = None
    error_message: str | None = None
    failure_reason: ExecutionFailureReason | None = None
    attempt: int = 1
    progress: dict[str, Any] | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None

    @classmethod
    def new(cls, **fields: Any) -> "Execution":
        return cls(id=new_id(), **fields)


@dataclass(frozen=True, slots=True)
class ExecutionFilter:
    task_type: BotTaskType | None = None
    target_type: DiscordGuildType | None = None
    bot_task_id: int | None = None
    cohort_id: uuid.UUID | None = None
    bootcamp_id: uuid.UUID | None = None  # 이 과정 기수의 실행
    status: ExecutionStatus | None = None
    failure_reasons: tuple[ExecutionFailureReason, ...] | None = None
    execution_by: BotTaskExecutionBy | None = None
    created_from: datetime | None = None
    created_before: datetime | None = None
    # 보이는 범위: None이면 제한 없음. 아니면 이 기수(또는 이 과정의 기수)의 기수 대상 실행만
    visible_cohort_ids: frozenset[uuid.UUID] | None = None
    visible_bootcamp_ids: frozenset[uuid.UUID] = frozenset()


class ExecutionRepository(Protocol):
    async def add(self, execution: Execution) -> None: ...
    async def get(self, execution_id: uuid.UUID) -> Execution | None: ...
    async def search(
        self, where: ExecutionFilter, *, limit: int, offset: int
    ) -> tuple[list[Execution], int]:
        """최근 생성 순."""
        ...

    async def count_by_status(self, where: ExecutionFilter) -> dict[ExecutionStatus, int]: ...
    async def transition(
        self, execution_id: uuid.UUID, *, from_status: ExecutionStatus, **changes: Any
    ) -> bool:
        """지금 상태가 from_status일 때만 바꾼다. 바꿨으면 True."""
        ...

    async def add_new(self, execution: Execution) -> bool:
        """같은 (대상, 예정 시각) 실행이 이미 있으면 만들지 않고 False (정기 실행 중복 방지)."""
        ...

    async def list_in_progress(self) -> list[Execution]: ...
    async def fail_pending_before(
        self,
        created_before: datetime,
        *,
        reason: ExecutionFailureReason,
        message: str,
        now: datetime,
    ) -> int: ...
    async def delete_finished_before(self, created_before: datetime) -> int: ...

    async def has_running(self, bot_task_id: int, target_id: int | None) -> bool:
        """대기·진행 중 실행이 있는지 (target_id None이면 서버 대상 실행)."""
        ...

    async def role_runs(self, where: ExecutionFilter) -> list[RoleRun]:
        """대시보드: 끝난(완료·실패) 기수 대상 역할부여 실행, dry run 제외, 오래된 순.

        where의 기수·과정·생성 시각·보이는 범위만 쓴다."""
        ...

    async def cohort_runs(self, where: ExecutionFilter) -> list[CohortRun]:
        """과정 대시보드: 기수 대상 실행(상태 무관), dry run 제외, 오래된 순 (G42).

        where의 기수·과정·생성 시각·보이는 범위만 쓴다."""
        ...

    async def latest_role_runs(self, cohort_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, RoleRun]:
        """기수별 마지막 완료 역할부여 실행 (dry run 제외, 과정 대시보드 G42)."""
        ...

    async def guild_role_runs(
        self, target_type: DiscordGuildType, *, created_from: datetime
    ) -> list[GuildRun]:
        """대시보드: 이 서버 종류의 끝난(완료·실패) 역할부여 실행, dry run 제외, 오래된 순."""
        ...

    async def latest_role_count_runs(self, target_type: DiscordGuildType) -> list[GuildRun]:
        """서버별로 역할별 인원(`result.role_counts`)을 보고한 마지막 완료 실행 (dry run 제외)."""
        ...
