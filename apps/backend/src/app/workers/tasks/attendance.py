"""출결 관리 작업 (decisions T49).

- `attendance.hrd.poll`: 5분마다 진행 중 기수의 감시일 HRD 출결을 일자 행에 반영.
- `attendance.hrd.recheck`: 매일 06:00 KST 전날을 다시 받아 덮어씀.
  지난 날을 받으면 이어서 하루 마감 히스토리를 만든다(AT-11, T55).
- `attendance.tick`: 매분 감시 제외 정리와 다음 확인 시각 처리(AT-11, T53 ⑥).
HRD 설정이 없으면 건너뛴다. 기수마다 따로 처리하고 실패한 기수는 로그만 남긴다(개인정보 없이 건수).
"""

import logging
import uuid

import httpx

from app.composition.attendance_cohorts import AttendanceCohortsComposer
from app.contexts.attendance.application.attendance_tick import AttendanceTickService
from app.contexts.attendance.application.hrd_sync import HrdAttendanceSyncService, HrdSyncResult
from app.contexts.attendance.infrastructure.repositories import (
    TortoiseAttendanceRecordStore,
    TortoiseAttendanceSettingsRepository,
    TortoiseDayHistoryStore,
    TortoiseZepRecordStore,
)
from app.contexts.attendance.infrastructure.zep_state import RedisZepCoordinator
from app.contexts.audit.application.recorder import AuditRecorder
from app.contexts.audit.infrastructure.repositories import TortoiseAuditLogRepository
from app.core.clock import SystemClock
from app.core.config import get_settings
from app.core.hrd import build_hrd_client
from app.core.redis import create_redis
from app.core.uow import UnitOfWork
from app.workers.broker import broker

logger = logging.getLogger(__name__)

DAILY_0600_KST = {"cron": "0 6 * * *", "cron_offset": "Asia/Seoul"}
EVERY_5_MINUTES = {"cron": "*/5 * * * *"}
EVERY_MINUTE = {"cron": "* * * * *"}


def _sync_service(http: httpx.AsyncClient) -> HrdAttendanceSyncService | None:
    source = build_hrd_client(get_settings(), http)
    if source is None:
        return None
    clock = SystemClock()
    audit = AuditRecorder(TortoiseAuditLogRepository(), clock)
    return HrdAttendanceSyncService(
        directory=AttendanceCohortsComposer(audit, clock),
        settings=TortoiseAttendanceSettingsRepository(),
        store=TortoiseAttendanceRecordStore(),
        histories=TortoiseDayHistoryStore(),
        source=source,
        audit=audit,
        clock=clock,
        uow=UnitOfWork(),
    )


def _log_results(label: str, results: dict[uuid.UUID, list[HrdSyncResult] | str]) -> None:
    for cohort_id, result in results.items():
        if isinstance(result, str):
            logger.warning("HRD %s 실패 (기수 %s): %s", label, cohort_id, result)
            continue
        for r in result:
            if r.created or r.updated or r.unlinked or r.closed:
                logger.info(
                    "HRD %s (기수 %s, %s): 행 %d, 새로 %d, 바뀜 %d, 연결 안 됨 %d, 마감 %d",
                    label,
                    cohort_id,
                    r.day,
                    r.hrd_rows,
                    r.created,
                    r.updated,
                    r.unlinked,
                    r.closed,
                )


@broker.task(task_name="attendance.hrd.poll", schedule=[EVERY_5_MINUTES])
async def poll_hrd_attendance() -> None:
    async with httpx.AsyncClient() as http:
        service = _sync_service(http)
        if service is None:
            return
        results = await service.poll()
    _log_results("조회", results)


@broker.task(task_name="attendance.hrd.recheck", schedule=[DAILY_0600_KST])
async def recheck_hrd_attendance() -> None:
    async with httpx.AsyncClient() as http:
        service = _sync_service(http)
        if service is None:
            return
        results = await service.recheck_daily()
    _log_results("재조회", results)


@broker.task(task_name="attendance.tick", schedule=[EVERY_MINUTE])
async def attendance_tick() -> None:
    redis = create_redis(get_settings().redis_url)
    try:
        clock = SystemClock()
        service = AttendanceTickService(
            settings=TortoiseAttendanceSettingsRepository(),
            directory=AttendanceCohortsComposer(
                AuditRecorder(TortoiseAuditLogRepository(), clock), clock
            ),
            records=TortoiseZepRecordStore(),
            coordinator=RedisZepCoordinator(redis),
            clock=clock,
            uow=UnitOfWork(),
        )
        result = await service.run()
    finally:
        await redis.aclose()
    if result.skipped:
        logger.info("출결 1분 작업: 이전 실행이 끝나지 않아 건너뜀")
    elif result.advanced or result.left or result.failed:
        logger.info(
            "출결 1분 작업: 처리 %d, 미룸 %d, 감시 제외 정리 %d, 실패 %d, 확인 필요 %s",
            result.advanced,
            result.deferred,
            result.left,
            result.failed,
            ",".join(result.needs_check) or "-",
        )
