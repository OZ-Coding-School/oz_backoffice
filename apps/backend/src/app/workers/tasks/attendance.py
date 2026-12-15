"""출결 관리 작업 (decisions T47·T49).

- `attendance.hrd_link.daily`: 매일 03:30 KST 진행 중 기수의 HRD 훈련생 ↔ 수강생 자동 연결.
- `attendance.hrd.poll`: 5분마다 진행 중 기수의 감시일 HRD 출결을 일자 행에 반영.
- `attendance.hrd.recheck`: 매일 06:00 KST 전날과 'HRD 반영' 체크한 날짜를 다시 받아 덮어씀.
HRD 설정이 없으면 건너뛴다. 기수마다 따로 처리하고 실패한 기수는 로그만 남긴다(개인정보 없이 건수).
"""

import logging
import uuid

import httpx

from app.composition.attendance_cohorts import AttendanceCohortsComposer
from app.contexts.attendance.application.hrd_link import HrdLinkService
from app.contexts.attendance.application.hrd_sync import HrdAttendanceSyncService, HrdSyncResult
from app.contexts.attendance.infrastructure.repositories import (
    TortoiseAttendanceRecordStore,
    TortoiseAttendanceSettingsRepository,
)
from app.contexts.audit.application.recorder import AuditRecorder
from app.contexts.audit.infrastructure.repositories import TortoiseAuditLogRepository
from app.core.clock import SystemClock
from app.core.config import get_settings
from app.core.hrd import build_hrd_client
from app.core.uow import UnitOfWork
from app.workers.broker import broker

logger = logging.getLogger(__name__)

DAILY_0330_KST = {"cron": "30 3 * * *", "cron_offset": "Asia/Seoul"}
DAILY_0600_KST = {"cron": "0 6 * * *", "cron_offset": "Asia/Seoul"}
EVERY_5_MINUTES = {"cron": "*/5 * * * *"}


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
            if r.created or r.updated or r.unlinked or r.recheck_match or r.recheck_mismatch:
                logger.info(
                    "HRD %s (기수 %s, %s): 행 %d, 새로 %d, 바뀜 %d, 연결 안 됨 %d, "
                    "반영 일치 %d·불일치 %d",
                    label,
                    cohort_id,
                    r.day,
                    r.hrd_rows,
                    r.created,
                    r.updated,
                    r.unlinked,
                    r.recheck_match,
                    r.recheck_mismatch,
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
