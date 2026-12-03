"""실행기 공통: 실패 사유·체크포인트·진행 보고 (decisions G3, 원본 봇 runners/base·checkpoint).

- 체크포인트: 실행기가 끝낸 단계의 값(예: 보낸 메시지 ID)을 남겨, 멈춘 실행을 다시 실행할 때
  끝난 단계를 건너뛴다. 저장소는 Redis(infrastructure), 테스트는 메모리.
- 진행 보고: 단계가 바뀔 때와 처리 건수가 일정 수만큼 늘었을 때만 실행 이력 `progress`에 남긴다.
  보고 실패는 실행을 멈추지 않는다.
"""

import logging
from collections.abc import Awaitable, Callable
from typing import Protocol

from app.contexts.discord.domain.enums import ExecutionFailureReason
from app.contexts.discord.domain.guilds import DiscordCallError

logger = logging.getLogger(__name__)

PROGRESS_EVERY = 20  # 역할 변경·DM을 이 건수마다 보고한다


class RunnerError(Exception):
    """예상된 실행 실패. 메시지는 error_message, reason은 failure_reason으로 남긴다."""

    def __init__(
        self,
        message: str,
        *,
        reason: ExecutionFailureReason = ExecutionFailureReason.UNEXPECTED_ERROR,
    ) -> None:
        super().__init__(message)
        self.reason = reason


def failure_reason_of(error: BaseException) -> ExecutionFailureReason:
    """실행 중 예외 → 실패 사유 코드 (실행기 코드 · Discord 권한 · Discord API · 그 밖)."""
    if isinstance(error, RunnerError):
        return error.reason
    if isinstance(error, DiscordCallError):
        if error.status == 403:
            return ExecutionFailureReason.DISCORD_FORBIDDEN
        return ExecutionFailureReason.DISCORD_API_ERROR
    return ExecutionFailureReason.UNEXPECTED_ERROR


ProgressSend = Callable[[str, int | None, int | None], Awaitable[None]]


class ProgressReporter:
    def __init__(self, send: ProgressSend | None = None, *, every: int = PROGRESS_EVERY) -> None:
        self._send = send
        self._every = every
        self._stage: str | None = None
        self._reported_done = 0

    @property
    def stage_name(self) -> str | None:
        return self._stage

    async def stage(self, stage: str, *, total: int | None = None) -> None:
        if stage == self._stage:
            return
        self._stage = stage
        self._reported_done = 0
        await self._report(stage, 0 if total is not None else None, total)

    async def advance(self, done: int, total: int | None = None) -> None:
        if self._stage is None:
            return
        if done - self._reported_done < self._every and done != total:
            return
        self._reported_done = done
        await self._report(self._stage, done, total)

    async def _report(self, stage: str, done: int | None, total: int | None) -> None:
        if self._send is None:
            return
        try:
            await self._send(stage, done, total)
        except Exception as e:  # 보고 실패는 실행을 멈추지 않는다
            logger.warning("실행 진행 보고 실패 (계속 실행) - stage=%s: %r", stage, e)


class Checkpoint(Protocol):
    attempt: int
    progress: ProgressReporter

    @property
    def resumed(self) -> bool:
        """이전 시도에서 이어서 실행하는지 (attempt 2 이상)."""
        ...

    async def get(self, name: str) -> str | None: ...
    async def set(self, name: str, value: object) -> None: ...
    async def add(self, group: str, member_id: str, value: str = "") -> None: ...
    async def members(self, group: str) -> dict[str, str]: ...
    async def delete(self) -> None: ...


class MemoryCheckpoint:
    """메모리에만 남는 체크포인트 (테스트·직접 호출)."""

    def __init__(self, *, attempt: int = 1, progress: ProgressReporter | None = None) -> None:
        self.attempt = attempt
        self.progress = progress or ProgressReporter()
        self._data: dict[str, str] = {}

    @property
    def resumed(self) -> bool:
        return self.attempt >= 2

    async def get(self, name: str) -> str | None:
        return self._data.get(name)

    async def set(self, name: str, value: object) -> None:
        self._data[name] = str(value)

    async def add(self, group: str, member_id: str, value: str = "") -> None:
        self._data[f"{group}:{member_id}"] = value

    async def members(self, group: str) -> dict[str, str]:
        prefix = f"{group}:"
        return {k[len(prefix) :]: v for k, v in self._data.items() if k.startswith(prefix)}

    async def delete(self) -> None:
        self._data.clear()
