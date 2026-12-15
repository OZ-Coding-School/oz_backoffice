"""출결 관리 작업 (decisions T47).

- `attendance.hrd_link.daily`: 매일 03:30 KST 진행 중 기수의 HRD 훈련생 ↔ 수강생 자동 연결.
  HRD 설정이 없으면 건너뛴다. 기수마다 따로 처리하고 실패한 기수는 로그만 남긴다.
"""

import logging

import httpx

from app.composition.attendance_cohorts import AttendanceCohortsComposer
from app.contexts.attendance.application.hrd_link import HrdLinkService
from app.contexts.audit.application.recorder import AuditRecorder
from app.contexts.audit.infrastructure.repositories import TortoiseAuditLogRepository
from app.core.clock import SystemClock
from app.core.config import get_settings
from app.core.hrd import build_hrd_client
from app.workers.broker import broker

logger = logging.getLogger(__name__)

DAILY_0330_KST = {"cron": "30 3 * * *", "cron_offset": "Asia/Seoul"}


@broker.task(task_name="attendance.hrd_link.daily", schedule=[DAILY_0330_KST])
async def link_hrd_trainees_daily() -> None:
    async with httpx.AsyncClient() as http:
        source = build_hrd_client(get_settings(), http)
        if source is None:
            return
        clock = SystemClock()
        service = HrdLinkService(
            directory=AttendanceCohortsComposer(
                AuditRecorder(TortoiseAuditLogRepository(), clock), clock
            ),
            source=source,
        )
        results = await service.auto_link_ongoing()
    for cohort_id, result in results.items():
        if isinstance(result, str):
            logger.warning("HRD 자동 연결 실패 (기수 %s): %s", cohort_id, result)
        else:
            logger.info(
                "HRD 자동 연결 (기수 %s): 새로 %d명, 연결 안 됨 %d명, HRD에만 %d명",
                cohort_id,
                result.linked,
                len(result.unlinked),
                len(result.hrd_only),
            )
