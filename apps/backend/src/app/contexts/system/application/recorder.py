"""외부 호출 보고를 모아 저장하는 받는 쪽 (decisions T66).

- 클라이언트가 호출 중에 보고하면 메모리에 연결별 마지막 성공·실패만 남기고 바로 돌아간다.
  호출한 쪽의 트랜잭션과 섞이지 않도록 저장은 앱·워커가 띄운 백그라운드 작업(`run`)이 한다.
- 실패는 다음 저장 때(기본 5초 안) 바로 쓴다.
- 성공은 호출이 많으므로 연결마다 1분에 한 번만 쓴다(그 사이 성공은 마지막 것만 남긴다).
- 저장이 실패해도 다음 차례에 다시 쓴다. 프로세스가 끝날 때 `stop`이 남은 것을 쓴다.
"""

import asyncio
import contextlib
import logging
from datetime import datetime, timedelta

from app.contexts.system.domain.integrations import IntegrationStatusRepository
from app.core.clock import Clock
from app.core.integration_status import IntegrationEvent

logger = logging.getLogger(__name__)

SUCCESS_WRITE_INTERVAL = timedelta(minutes=1)
FLUSH_SECONDS = 5.0


class BufferedIntegrationRecorder:
    def __init__(
        self,
        repository: IntegrationStatusRepository,
        clock: Clock,
        *,
        flush_seconds: float = FLUSH_SECONDS,
    ) -> None:
        self._repository = repository
        self._clock = clock
        self._flush_seconds = flush_seconds
        self._successes: dict[str, IntegrationEvent] = {}
        self._failures: dict[str, IntegrationEvent] = {}
        self._success_written: dict[str, datetime] = {}
        self._task: asyncio.Task[None] | None = None

    # IntegrationSink
    def submit(self, event: IntegrationEvent) -> None:
        pending = self._failures if not event.ok else self._successes
        current = pending.get(event.kind)
        if current is None or current.at <= event.at:
            pending[event.kind] = event

    async def flush(self) -> None:
        now = self._clock.now()
        for kind, event in list(self._failures.items()):
            try:
                await self._repository.save_failure(
                    kind, event.at, event.detail, event.error or "unknown"
                )
            except Exception:
                logger.warning("외부 연결 실패 기록 저장 실패 (%s)", kind, exc_info=True)
                continue
            if self._failures.get(kind) is event:
                del self._failures[kind]
        for kind, event in list(self._successes.items()):
            written = self._success_written.get(kind)
            if written is not None and now - written < SUCCESS_WRITE_INTERVAL:
                continue
            try:
                await self._repository.save_success(kind, event.at, event.detail)
            except Exception:
                logger.warning("외부 연결 성공 기록 저장 실패 (%s)", kind, exc_info=True)
                continue
            self._success_written[kind] = now
            if self._successes.get(kind) is event:
                del self._successes[kind]

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._run(), name="integration-status-recorder")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None
        # 남은 성공은 간격과 관계없이 쓴다
        self._success_written.clear()
        await self.flush()

    async def _run(self) -> None:
        while True:
            await asyncio.sleep(self._flush_seconds)
            await self.flush()
