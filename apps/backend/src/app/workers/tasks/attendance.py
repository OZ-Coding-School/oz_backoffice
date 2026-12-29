"""출결 관리 작업 (decisions T49).

- `attendance.hrd.poll`: 5분마다 진행 중 기수의 감시일 HRD 출결을 일자 행에 반영. 오늘 HRD 입실이
  새로 오거나 바뀐 수강생은 1분 작업이 휴식 계산을 다시 하게 깨운다(T84 ②).
- `attendance.hrd.recheck`: 매일 06:00 KST 전날을 다시 받고 이어서 하루 마감 히스토리를 만든다
  (AT-11, T55). 출결 정정 비교·30일 미반영은 출결 재설계에서 없앴다(T82 ①, R-1).
- `attendance.tick`: 매분 감시 제외 정리, 정상 입실 마감 뒤 휴식 계산 시작, 다음 확인 시각 처리
  (AT-11, T53 ⑥·T84), 이어서 입실 점검 두 번(QR·ZEP, R-3a), 자정 자동 제재 없음(R-3b),
  종료 요약 넣기(R-4). 끝나면 발송을 깨운다.
- 5분 조회가 0시 ~ 0시 10분에 전날을 마감하면 미퇴실 공유·DM을 다음 감시일 09:00으로 넣는다(R-4).
- `attendance.deliveries.send`: 매분(그리고 ZEP 수신 직후) 수강생 Discord DM과 Slack 운영진 즉시
  알림·기수 요약 발송, 보낸 메시지 고치기(AT-13a·R-3a·R-4, T58·T86·T87·T89). Discord·Slack 설정이
  없으면 그쪽은
  건너뛴다. 08:00 아침 요약은 없앴다(T81 ⑧).
HRD 설정이 없으면 조회는 건너뛴다. 기수마다 따로 처리하고 실패한 기수는
로그만 남긴다(개인정보 없이 건수).
"""

import logging
import uuid

import httpx

from app.composition.attendance_cohorts import AttendanceCohortsComposer
from app.contexts.attendance.application.alert_sender import AlertSender
from app.contexts.attendance.application.attendance_tick import AttendanceTickService
from app.contexts.attendance.application.daily_summary import EndSummaryScheduler
from app.contexts.attendance.application.dm_sender import StudentDmSender
from app.contexts.attendance.application.entry_check import EntryCheckService
from app.contexts.attendance.application.hrd_sync import HrdAttendanceSyncService, HrdSyncResult
from app.contexts.attendance.application.vacation_notices import VacationNoticeSender
from app.contexts.attendance.application.warning_decision import WarningDecisionService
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
    TortoiseDayHistoryStore,
    TortoiseHistoryStore,
    TortoiseSummaryStore,
    TortoiseWarningStore,
    TortoiseZepRecordStore,
)
from app.contexts.attendance.infrastructure.vacation_notices import TortoiseVacationNoticeStore
from app.contexts.attendance.infrastructure.vacations import TortoiseApprovedVacationDays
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
EVERY_5_MINUTES = {"cron": "*/5 * * * *"}
EVERY_MINUTE = {"cron": "* * * * *"}


def _sync_service(
    http: httpx.AsyncClient, wake: RedisZepCoordinator | None = None
) -> HrdAttendanceSyncService:
    source = build_hrd_client(get_settings(), http)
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
        wake=wake,
        summaries=TortoiseDeliveryStore(),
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
@with_activity("출결 조회 · 출결")
async def poll_hrd_attendance() -> None:
    redis = create_redis(get_settings().redis_url)
    try:
        async with httpx.AsyncClient() as http:
            service = _sync_service(http, RedisZepCoordinator(redis))
            if not service.configured:
                return
            results = await service.poll()
    finally:
        await redis.aclose()
    _log_results("조회", results)


@broker.task(task_name="attendance.hrd.recheck", schedule=[DAILY_0600_KST])
@with_activity("출결 재조회 · 출결")
async def recheck_hrd_attendance() -> None:
    async with httpx.AsyncClient() as http:
        service = _sync_service(http)
        if not service.configured:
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
            "출결 1분 작업: 처리 %d, 시작 %d, 감시 제외 정리 %d, 실패 %d",
            result.advanced,
            result.seeded,
            result.left,
            result.failed,
        )
    await _entry_checks()
    await _expire_warnings()
    await _end_summaries()
    await send_attendance_deliveries.kiq()


async def _end_summaries() -> None:
    """정규 일정 종료 1분 뒤 종료 요약을 큐에 넣는다 (R-4, T89). 보내기는 발송 작업이."""
    clock = SystemClock()
    service = EndSummaryScheduler(
        settings=TortoiseAttendanceSettingsRepository(),
        directory=AttendanceCohortsComposer(
            AuditRecorder(TortoiseAuditLogRepository(), clock), clock
        ),
        queue=TortoiseDeliveryStore(),
        clock=clock,
        uow=UnitOfWork(),
    )
    added = await service.run()
    if added:
        logger.info("출결 종료 요약: %d개 기수를 큐에 넣음", added)


async def _expire_warnings() -> None:
    """자정이 지난 1회 초과 경고 결정 대기 → 자동 제재 없음 (T88 ②). 알림 고치기는 발송 작업이."""
    service = WarningDecisionService(
        warnings=TortoiseWarningStore(),
        histories=TortoiseHistoryStore(),
        deliveries=TortoiseDeliveryStore(),
        settings=TortoiseAttendanceSettingsRepository(),
        kicker=None,
        clock=SystemClock(),
        uow=UnitOfWork(),
    )
    expired = await service.expire_pending()
    if expired:
        logger.info("출결 경고 결정: 당일 미처리 %d건을 자동 제재 없음으로", expired)


async def _entry_checks() -> None:
    redis = create_redis(get_settings().redis_url)
    try:
        async with httpx.AsyncClient() as http:
            clock = SystemClock()
            hrd = _sync_service(http)
            service = EntryCheckService(
                settings=TortoiseAttendanceSettingsRepository(),
                directory=AttendanceCohortsComposer(
                    AuditRecorder(TortoiseAuditLogRepository(), clock), clock
                ),
                records=TortoiseAttendanceRecordStore(),
                dms=TortoiseDeliveryStore(),
                zep=TortoiseZepRecordStore(),
                hrd=hrd if hrd.configured else None,
                gate=RedisZepCoordinator(redis),
                clock=clock,
                uow=UnitOfWork(),
            )
            result = await service.run()
    finally:
        await redis.aclose()
    if result.qr_checked or result.zep_checked or result.skipped:
        logger.info(
            "출결 입실 점검: QR %d, ZEP %d, 새 DM %d, 미룸 %d",
            result.qr_checked,
            result.zep_checked,
            result.created,
            result.skipped,
        )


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
        settings=TortoiseAttendanceSettingsRepository(),
        directory=AttendanceCohortsComposer(
            AuditRecorder(TortoiseAuditLogRepository(), clock), clock
        ),
        discord=discord,
        clock=clock,
        vacations=TortoiseApprovedVacationDays(),
    )
    summary = await sender.run()
    if summary.results:
        logger.info("출결 수강생 DM: 큐 %d, 결과 %s", summary.enqueued, summary.results)


async def _send_vacation_notices(http: httpx.AsyncClient) -> None:
    """휴가 신청 알림 (VA-3b, V15). Slack이 없으면 Slack 알림은 두고 DM만 보낸다."""
    dm_ready, discord = _discord(http)
    clock = SystemClock()
    sender = VacationNoticeSender(
        store=TortoiseVacationNoticeStore(),
        settings=TortoiseAttendanceSettingsRepository(),
        directory=AttendanceCohortsComposer(
            AuditRecorder(TortoiseAuditLogRepository(), clock), clock
        ),
        poster=_slack_poster(http),
        dm_ready=dm_ready,
        discord=discord,
        clock=clock,
    )
    summary = await sender.run()
    if summary.results or summary.updated or summary.update_failed:
        logger.info(
            "휴가 알림: 결과 %s, 고침 %d, 고치기 실패 %d",
            summary.results,
            summary.updated,
            summary.update_failed,
        )


@broker.task(task_name="attendance.deliveries.send", schedule=[EVERY_MINUTE])
@with_activity("알림·DM 보내기 · 출결")
async def send_attendance_deliveries() -> None:
    async with httpx.AsyncClient() as http:
        await _send_student_dms(http)
        await _send_vacation_notices(http)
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
            summary_queue=TortoiseDeliveryStore(),
            summary_store=TortoiseSummaryStore(),
            vacations=TortoiseApprovedVacationDays(),
        )
        summary = await sender.run()
    if summary.results or summary.expired or summary.updated or summary.update_failed:
        logger.info(
            "출결 Slack 알림: 큐 %d, 결과 %s, 확인 필요 %d, 고침 %d, 고치기 실패 %d",
            summary.enqueued,
            summary.results,
            summary.expired,
            summary.updated,
            summary.update_failed,
        )


class TaskiqAlertKicker:
    """발송 작업을 바로 깨운다 (API → taskiq). app.main이 app.state에 연결한다."""

    async def kick(self) -> None:
        await send_attendance_deliveries.kiq()
