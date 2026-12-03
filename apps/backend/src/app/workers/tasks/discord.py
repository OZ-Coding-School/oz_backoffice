"""디스코드 봇 작업 실행 (decisions G3·G15, 얇은 래퍼).

- `discord.run_execution(execution_id)`: 수동 실행·즉시 발송·정기 실행이 만든 실행을 처리한다.
  실행기(예약 메시지 DB-7b, 역할부여 DB-11)가 붙기 전에는 실행하지 않고 FAILED
  `UNSUPPORTED_TASK_TYPE`로 끝낸다(수동 실행 요청은 실행기가 있는 작업만 받으므로
  여기까지 오지 않는다).

이 모듈은 composition root라 discord 컨텍스트의 infrastructure를 직접 조립한다.
"""

import logging
import uuid

from app.contexts.discord.domain.enums import ExecutionFailureReason, ExecutionStatus
from app.contexts.discord.infrastructure.executions import TortoiseExecutionRepository
from app.core.clock import SystemClock
from app.workers.broker import broker

logger = logging.getLogger(__name__)


@broker.task(task_name="discord.run_execution")
async def run_execution(execution_id: str) -> None:
    now = SystemClock().now()
    failed = await TortoiseExecutionRepository().transition(
        uuid.UUID(execution_id),
        from_status=ExecutionStatus.PENDING,
        status=ExecutionStatus.FAILED,
        failure_reason=ExecutionFailureReason.UNSUPPORTED_TASK_TYPE,
        error_message="아직 실행기가 없는 작업입니다.",
        finished_at=now,
        updated_at=now,
    )
    logger.info("디스코드 실행 %s: 실행기 없음 (실패 처리=%s)", execution_id, failed)


class TaskiqExecutionDispatcher:
    """실행을 워커로 보낸다 (API → taskiq). app.main이 app.state에 연결한다."""

    async def dispatch(self, execution_id: uuid.UUID) -> None:
        await run_execution.kiq(str(execution_id))
