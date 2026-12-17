"""ZEP 로그 Slack 메시지 수신 → 수강생 상태 전이 → 기록 (T17·T18·T52·T53, 계획 AT-10).

1. 메시지를 ZEP 이벤트로 해석하지 못하면 버린다. 시각은 Slack `ts`(T32),
   날짜는 그 시각의 KST 날짜.
2. 이 채널을 ZEP 로그 채널로 쓰는 기수 중 지금 진행 중이고 그날이 감시일인 기수만 본다
   (감시 대상을 미리 정하지 않고 받을 때마다 확인, T53). 그날 0시부터 모든 이벤트를 받는다(T52 ①).
3. 그 기수들의 감시 대상 수강생(수강 중, 일시 감시 제외 아님) 닉네임으로 찾는다.
   모르거나 여러 명이면 버린다(T18·T31).
4. 수강생 잠금 안에서 DB 현재 상태와 그날 기록을 읽고 이벤트를 반영해 현재 상태·구간·히스토리를
   한 트랜잭션으로 저장한 뒤(T53 ⑥·T54), 커밋되면 Redis에 다음 확인 시각을 쓴다.
5. 수강생 DM을 켠 기수면 새 히스토리·돌아온 휴식의 DM을 같은 트랜잭션에서 발송 큐에 넣는다(T62).
"""

import logging
import uuid
from collections.abc import Iterable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from typing import Protocol

from app.contexts.attendance.application.roster import RosterStudent, build_entries
from app.contexts.attendance.domain.enums import BreakKind
from app.contexts.attendance.domain.nickname import (
    Ambiguous,
    Matched,
    NicknameCandidate,
    NicknameIndex,
)
from app.contexts.attendance.domain.repositories import DmQueue, ZepRecordStore
from app.contexts.attendance.domain.schedule import DaySchedule, is_monitoring_day
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.attendance.domain.state import (
    Presence,
    SlackRef,
    ZepEvent,
    apply_event,
    open_since,
)
from app.contexts.attendance.domain.student_dm import history_triggers
from app.contexts.attendance.domain.zep_log import parse_zep_message, slack_ts_to_datetime
from app.core.uow import UnitOfWork
from app.shared.time import business_date

logger = logging.getLogger(__name__)


class ZepCoordinator(Protocol):
    """수강생 잠금과 다음 확인 시각 (Redis)."""

    async def set_due(
        self, cohort_id: uuid.UUID, student_id: uuid.UUID, due: datetime | None
    ) -> None: ...

    def lock(
        self, cohort_id: uuid.UUID, student_id: uuid.UUID
    ) -> AbstractAsyncContextManager[None]: ...


class ZepChannelSettings(Protocol):
    async def list_by_channel(self, channel_id: str) -> list[AttendanceSettings]: ...


class ZepIngestDirectory(Protocol):
    """`app.composition.attendance_cohorts`가 구현한다."""

    async def roster(self, cohort_id: uuid.UUID) -> list[RosterStudent]: ...

    async def ongoing_cohort_ids(self) -> list[uuid.UUID]: ...

    async def public_holidays(self, start: date, end: date) -> set[date]: ...


class IngestOutcome(StrEnum):
    APPLIED = "applied"
    UNPARSED = "unparsed"  # ZEP 형식이 아님
    NOT_WATCHED = "not_watched"  # 진행 중 기수의 ZEP 로그 채널이 아니거나 감시일이 아님
    UNKNOWN_NICKNAME = "unknown_nickname"  # 감시 대상 수강생이 아님(강사·조교·하차 등)
    AMBIGUOUS_NICKNAME = "ambiguous_nickname"  # 여러 기수에 같은 닉네임
    OUT_OF_ORDER = "out_of_order"  # 이미 반영한 이벤트보다 이르거나 같음


@dataclass(frozen=True, slots=True)
class IngestResult:
    outcome: IngestOutcome
    cohort_id: uuid.UUID | None = None
    student_id: uuid.UUID | None = None
    # 발송 작업을 깨울 일이 생김: Slack 운영진 알림을 켠 기수의 확인 필요 히스토리(T58)·수강생 DM
    alert: bool = False


def nickname_candidates(
    cohort_id: uuid.UUID, students: Iterable[RosterStudent], day: date
) -> list[NicknameCandidate]:
    return [
        NicknameCandidate(
            student_id=e.student.student_id,
            cohort_id=cohort_id,
            nickname=e.student.link.zep_nickname,
        )
        for e in build_entries(list(students), day)
        if e.monitored and e.student.link.zep_nickname
    ]


class ZepIngestService:
    def __init__(
        self,
        *,
        settings: ZepChannelSettings,
        directory: ZepIngestDirectory,
        records: ZepRecordStore,
        dms: DmQueue,
        coordinator: ZepCoordinator,
        uow: UnitOfWork,
    ) -> None:
        self._settings = settings
        self._directory = directory
        self._records = records
        self._dms = dms
        self._coordinator = coordinator
        self._uow = uow

    async def receive(self, *, channel_id: str, ts: str, text: str) -> IngestResult:
        message = parse_zep_message(text)
        at = slack_ts_to_datetime(ts)
        if message is None or at is None:
            return IngestResult(IngestOutcome.UNPARSED)
        day = business_date(at)
        watched = await self._watched(channel_id, day)
        if not watched:
            return IngestResult(IngestOutcome.NOT_WATCHED)
        candidates: list[NicknameCandidate] = []
        for settings in watched.values():
            students = await self._directory.roster(settings.cohort_id)
            candidates += nickname_candidates(settings.cohort_id, students, day)
        found = NicknameIndex(candidates).resolve(message.nickname)
        if not isinstance(found, Matched):
            ambiguous = isinstance(found, Ambiguous)
            return IngestResult(
                IngestOutcome.AMBIGUOUS_NICKNAME if ambiguous else IngestOutcome.UNKNOWN_NICKNAME
            )
        settings = watched[found.cohort_id]
        event = ZepEvent(message.action, at, SlackRef(ts=ts, text=text))
        applied = await self._apply(settings, found.student_id, day, event)
        if applied is None:
            return IngestResult(IngestOutcome.OUT_OF_ORDER, found.cohort_id, found.student_id)
        checks, dms = applied
        return IngestResult(
            IngestOutcome.APPLIED,
            found.cohort_id,
            found.student_id,
            alert=(bool(checks) and settings.slack_alerts_enabled) or dms > 0,
        )

    async def _watched(self, channel_id: str, day: date) -> dict[uuid.UUID, AttendanceSettings]:
        rows = await self._settings.list_by_channel(channel_id)
        if not rows:
            return {}
        ongoing = set(await self._directory.ongoing_cohort_ids())
        targets = [s for s in rows if s.cohort_id in ongoing]
        if not targets:
            return {}
        holidays = await self._directory.public_holidays(day, day)
        return {s.cohort_id: s for s in targets if is_monitoring_day(s, day, holidays)}

    async def _apply(
        self,
        settings: AttendanceSettings,
        student_id: uuid.UUID,
        day: date,
        event: ZepEvent,
    ) -> tuple[list[str], int] | None:
        """반영했으면 (새 확인 필요 히스토리 유형, 큐에 넣은 DM 수), 반영하지 않았으면 None."""
        cohort_id = settings.cohort_id
        schedule = DaySchedule.of(settings, day)
        async with self._coordinator.lock(cohort_id, student_id):
            async with self._uow:
                presence = await self._records.presence(student_id) or Presence()
                record = await self._records.day_record(
                    student_id,
                    day,
                    break_since=open_since(presence, BreakKind.CAMERA_OFF, schedule),
                    exit_since=open_since(presence, BreakKind.ZEP_EXIT, schedule),
                )
                outcome = apply_event(presence, record, event, schedule)
                if outcome.ignored:
                    return None
                inserted = await self._records.save_zep(
                    cohort_id,
                    student_id,
                    day,
                    presence=outcome.presence,
                    breaks=outcome.breaks,
                    histories=outcome.histories,
                    followed_exit=outcome.followed_exit,
                )
                dms = 0
                if settings.student_dm_enabled:
                    triggers = history_triggers(
                        outcome.histories, inserted, outcome.returned, event.at
                    )
                    dms = await self._dms.enqueue_dms(
                        cohort_id,
                        student_id,
                        triggers,
                        revision=settings.delivery_revision,
                        now=event.at,
                    )
            await self._coordinator.set_due(cohort_id, student_id, outcome.due)
        checks = [h.type.value for h in outcome.histories if h.needs_check]
        if checks:
            logger.info(
                "attendance zep histories need check cohort=%s student=%s types=%s",
                cohort_id,
                student_id,
                ",".join(checks),
            )
        return checks, dms
