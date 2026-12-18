"""출결 관리 작업 (decisions T49).

- `attendance.hrd.poll`: 5분마다 진행 중 기수의 감시일 HRD 출결을 일자 행에 반영.
- `attendance.hrd.recheck`: 매일 06:00 KST 전날과 반영 대기 출결 정정이 있는 날짜를 다시 받음.
  지난 날을 받으면 이어서 하루 마감 히스토리를 만들고(AT-11, T55) 출결 정정과 비교한다.
  끝나면 처음 요청 뒤 30일이 지난 반영 대기 정정을 '미반영'으로 둔다(AT-12b, T56·T57).
- `attendance.tick`: 매분 감시 제외 정리와 다음 확인 시각 처리(AT-11, T53 ⑥). 끝나면 발송을 깨운다.
- `attendance.deliveries.send`: 매분(그리고 ZEP 수신·화면 처리 직후) Slack 운영진 즉시 알림
  발송, 아침 요약 발송(AT-13b-2), 보낸 메시지 고치기(AT-13a, T58). Slack 설정이 없으면 건너뛴다.
- `attendance.summary.enqueue`: 매일 08:00 KST 아침 요약을 큐에 넣고 발송을 깨운다(T59 ①).
HRD 설정이 없으면 조회는 건너뛴다(30일 미반영 처리는 한다). 기수마다 따로 처리하고 실패한 기수는
로그만 남긴다(개인정보 없이 건수).
"""

import logging
import uuid

import httpx

from app.composition.attendance_cohorts import AttendanceCohortsComposer
from app.contexts.attendance.application.alert_sender import AlertSender, SummaryPlanner
from app.contexts.attendance.application.attendance_tick import AttendanceTickService
from app.contexts.attendance.application.hrd_sync import HrdAttendanceSyncService, HrdSyncResult
from app.contexts.attendance.application.student_dm_sender import NoEntryPlanner, StudentDmSender
from app.contexts.attendance.domain.messaging import DiscordDirectory, SlackPoster
from app.contexts.attendance.infrastructure.deliveries import TortoiseDeliveryStore
from app.contexts.attendance.infrastructure.messaging import (
    ConsoleSlackPoster,
    DiscordGateway,
    SlackPosterGateway,
)
from app.contexts.attendance.infrastructure.repositories import (
    TortoiseAttendanceRecordStore,
    TortoiseAttendanceSettingsRepository,
    TortoiseCorrectionStore,
    TortoiseDayHistoryStore,
    TortoiseHistoryStore,
    TortoiseZepRecordStore,
)
from app.contexts.attendance.infrastructure.zep_state import RedisZepCoordinator
from app.contexts.audit.application.recorder import AuditRecorder
from app.contexts.audit.infrastructure.repositories import TortoiseAuditLogRepository
from app.core.clock import SystemClock
from app.core.config import get_settings
from app.core.hrd import build_hrd_client
from app.core.integration_status import with_activity
from app.core.messaging import build_discord, build_slack
from app.core.redis import create_redis
from app.core.uow import UnitOfWork
from app.workers.broker import broker

logger = logging.getLogger(__name__)

DAILY_0600_KST = {"cron": "0 6 * * *", "cron_offset": "Asia/Seoul"}
DAILY_0800_KST = {"cron": "0 8 * * *", "cron_offset": "Asia/Seoul"}
EVERY_5_MINUTES = {"cron": "*/5 * * * *"}
EVERY_MINUTE = {"cron": "* * * * *"}


def _sync_service(http: httpx.AsyncClient) -> HrdAttendanceSyncService:
    source = build_hrd_client(get_settings(), http)
    clock = SystemClock()
    audit = AuditRecorder(TortoiseAuditLogRepository(), clock)
    return HrdAttendanceSyncService(
        directory=AttendanceCohortsComposer(audit, clock),
        settings=TortoiseAttendanceSettingsRepository(),
        store=TortoiseAttendanceRecordStore(),
        histories=TortoiseDayHistoryStore(),
        corrections=TortoiseCorrectionStore(),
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
            if r.created or r.updated or r.unlinked or r.closed or r.reflected:
                logger.info(
                    "HRD %s (기수 %s, %s): 행 %d, 새로 %d, 바뀜 %d, 연결 안 됨 %d, 마감 %d, "
                    "정정 반영 %d",
                    label,
                    cohort_id,
                    r.day,
                    r.hrd_rows,
                    r.created,
                    r.updated,
                    r.unlinked,
                    r.closed,
                    r.reflected,
                )


@broker.task(task_name="attendance.hrd.poll", schedule=[EVERY_5_MINUTES])
@with_activity("출결 조회 · 출결")
async def poll_hrd_attendance() -> None:
    async with httpx.AsyncClient() as http:
        service = _sync_service(http)
        if not service.configured:
            return
        results = await service.poll()
    _log_results("조회", results)


@broker.task(task_name="attendance.hrd.recheck", schedule=[DAILY_0600_KST])
@with_activity("출결 재조회 · 출결")
async def recheck_hrd_attendance() -> None:
    async with httpx.AsyncClient() as http:
        service = _sync_service(http)
        results = await service.recheck_daily()
        expired = await service.expire_corrections()
    _log_results("재조회", results)
    if expired:
        logger.info("출결 정정 미반영 처리: %d건", expired)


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
            dms=TortoiseDeliveryStore(),
            coordinator=RedisZepCoordinator(redis),
            clock=clock,
            uow=UnitOfWork(),
        )
        result = await service.run()
    finally:
        await redis.aclose()
    if not result.skipped:
        planner = NoEntryPlanner(
            dms=TortoiseDeliveryStore(),
            day_histories=TortoiseDayHistoryStore(),
            settings=TortoiseAttendanceSettingsRepository(),
            directory=AttendanceCohortsComposer(
                AuditRecorder(TortoiseAuditLogRepository(), clock), clock
            ),
            clock=clock,
        )
        no_entry = await planner.enqueue()
        if no_entry:
            logger.info("출결 미입실 DM: 큐 %d", no_entry)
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
    await send_attendance_deliveries.kiq()


def _slack_poster(http: httpx.AsyncClient) -> SlackPoster | None:
    setup = build_slack(get_settings(), http)
    if setup.state == "console":
        return ConsoleSlackPoster()
    if setup.client is None:
        return None
    return SlackPosterGateway(setup.client)


def _discord(http: httpx.AsyncClient) -> tuple[bool, DiscordDirectory | None]:
    """(DM을 보낼 수 있는지, Discord). console이면 (True, None): 보내지 않고 로그만."""
    setup = build_discord(get_settings(), http)
    if setup.state == "console":
        return True, None
    if setup.client is None:
        return False, None
    return True, DiscordGateway(setup.client)


async def _send_student_dms(http: httpx.AsyncClient) -> None:
    ready, discord = _discord(http)
    if not ready:
        return
    clock = SystemClock()
    sender = StudentDmSender(
        deliveries=TortoiseDeliveryStore(),
        histories=TortoiseHistoryStore(),
        day_histories=TortoiseDayHistoryStore(),
        corrections=TortoiseCorrectionStore(),
        settings=TortoiseAttendanceSettingsRepository(),
        directory=AttendanceCohortsComposer(
            AuditRecorder(TortoiseAuditLogRepository(), clock), clock
        ),
        discord=discord,
        clock=clock,
    )
    summary = await sender.run()
    if summary.results or summary.expired:
        logger.info("출결 수강생 DM: 결과 %s, 전달 불명 %d", summary.results, summary.expired)


@broker.task(task_name="attendance.deliveries.send", schedule=[EVERY_MINUTE])
@with_activity("알림·DM 보내기 · 출결")
async def send_attendance_deliveries() -> None:
    async with httpx.AsyncClient() as http:
        await _send_student_dms(http)
        poster = _slack_poster(http)
        if poster is None:
            return
        clock = SystemClock()
        settings = get_settings()
        sender = AlertSender(
            deliveries=TortoiseDeliveryStore(),
            histories=TortoiseHistoryStore(),
            settings=TortoiseAttendanceSettingsRepository(),
            directory=AttendanceCohortsComposer(
                AuditRecorder(TortoiseAuditLogRepository(), clock), clock
            ),
            poster=poster,
            clock=clock,
            frontend_base_url=settings.frontend_base_url,
        )
        summary = await sender.run()
    if (
        summary.results
        or summary.summaries
        or summary.expired
        or summary.updated
        or summary.update_failed
    ):
        logger.info(
            "출결 Slack 알림: 큐 %d, 결과 %s, 아침 요약 %s, 전달 불명 %d, 고침 %d, 고치기 실패 %d",
            summary.enqueued,
            summary.results,
            summary.summaries,
            summary.expired,
            summary.updated,
            summary.update_failed,
        )


@broker.task(task_name="attendance.summary.enqueue", schedule=[DAILY_0800_KST])
async def enqueue_attendance_summaries() -> None:
    clock = SystemClock()
    planner = SummaryPlanner(
        deliveries=TortoiseDeliveryStore(),
        settings=TortoiseAttendanceSettingsRepository(),
        directory=AttendanceCohortsComposer(
            AuditRecorder(TortoiseAuditLogRepository(), clock), clock
        ),
        clock=clock,
    )
    enqueued = await planner.enqueue_daily()
    logger.info("출결 아침 요약: 큐 %d", enqueued)
    if enqueued:
        await send_attendance_deliveries.kiq()


class TaskiqAlertKicker:
    """발송 작업을 바로 깨운다 (API → taskiq). app.main이 app.state에 연결한다."""

    async def kick(self) -> None:
        await send_attendance_deliveries.kiq()
