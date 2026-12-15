"""ZEP 로그 Slack 메시지 수신 → 수강생 상태 전이 → 기록 (T17·T18·T52, 계획 AT-10).

1. 메시지를 ZEP 이벤트로 해석하지 못하면 버린다. 시각은 Slack `ts`(T32),
   날짜는 그 시각의 KST 날짜.
2. 이 채널을 ZEP 로그 채널로 쓰는 감시 중(RUNNING) 기수 중 그날이 감시일인
   기수만 본다. 그날 0시부터 모든 이벤트를 받는다(T52 ①).
3. 그 기수들의 감시 대상 수강생(수강 중, 일시 감시 제외 아님) 닉네임으로 찾는다.
   모르거나 여러 명이면 버린다(T18·T31).
4. 수강생 잠금 안에서 Redis 상태를 읽고(없거나 날짜·감시 시작 시각이 다르면
   기록에서 다시 만듦, T52 ②③) 이벤트를 반영해 일자·구간·확인 항목을 한
   트랜잭션으로 저장한 뒤, 커밋되면 Redis 상태와 다음 확인 시각을 쓴다.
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
from app.contexts.attendance.domain.nickname import (
    Ambiguous,
    Matched,
    NicknameCandidate,
    NicknameIndex,
)
from app.contexts.attendance.domain.repositories import ZepRecordStore
from app.contexts.attendance.domain.schedule import DaySchedule, is_monitoring_day
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.attendance.domain.state import (
    SlackRef,
    StudentDayState,
    ZepEvent,
    apply_event,
)
from app.contexts.attendance.domain.zep_ingest import StoredState, initial_state
from app.contexts.attendance.domain.zep_log import parse_zep_message, slack_ts_to_datetime
from app.core.uow import UnitOfWork
from app.shared.time import business_date

logger = logging.getLogger(__name__)


class ZepStateStore(Protocol):
    async def load(self, cohort_id: uuid.UUID, student_id: uuid.UUID) -> StoredState | None: ...

    async def store(
        self,
        cohort_id: uuid.UUID,
        student_id: uuid.UUID,
        stored: StoredState,
        due: datetime | None,
    ) -> None: ...

    def lock(
        self, cohort_id: uuid.UUID, student_id: uuid.UUID
    ) -> AbstractAsyncContextManager[None]: ...


class ZepChannelSettings(Protocol):
    async def list_running_by_channel(self, channel_id: str) -> list[AttendanceSettings]: ...


class ZepIngestDirectory(Protocol):
    """`app.composition.attendance_cohorts`가 구현한다."""

    async def roster(self, cohort_id: uuid.UUID) -> list[RosterStudent]: ...

    async def public_holidays(self, start: date, end: date) -> set[date]: ...


class IngestOutcome(StrEnum):
    APPLIED = "applied"
    UNPARSED = "unparsed"  # ZEP 형식이 아님
    NOT_WATCHED = "not_watched"  # 감시 중인 기수의 ZEP 로그 채널이 아니거나 감시일이 아님
    UNKNOWN_NICKNAME = "unknown_nickname"  # 감시 대상 수강생이 아님(강사·조교 등)
    AMBIGUOUS_NICKNAME = "ambiguous_nickname"  # 여러 기수에 같은 닉네임
    OUT_OF_ORDER = "out_of_order"  # 이미 반영한 이벤트보다 이르거나 같음


@dataclass(frozen=True, slots=True)
class IngestResult:
    outcome: IngestOutcome
    cohort_id: uuid.UUID | None = None
    student_id: uuid.UUID | None = None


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
        states: ZepStateStore,
        uow: UnitOfWork,
    ) -> None:
        self._settings = settings
        self._directory = directory
        self._records = records
        self._states = states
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
        outcome = IngestOutcome.APPLIED if applied else IngestOutcome.OUT_OF_ORDER
        return IngestResult(outcome, found.cohort_id, found.student_id)

    async def _watched(self, channel_id: str, day: date) -> dict[uuid.UUID, AttendanceSettings]:
        running = await self._settings.list_running_by_channel(channel_id)
        if not running:
            return {}
        holidays = await self._directory.public_holidays(day, day)
        return {s.cohort_id: s for s in running if is_monitoring_day(s, day, holidays)}

    async def _apply(
        self,
        settings: AttendanceSettings,
        student_id: uuid.UUID,
        day: date,
        event: ZepEvent,
    ) -> bool:
        cohort_id = settings.cohort_id
        schedule = DaySchedule.of(settings, day)
        async with self._states.lock(cohort_id, student_id):
            stored = await self._states.load(cohort_id, student_id)
            async with self._uow:
                if (
                    stored is None
                    or stored.state.day != day
                    or stored.activated_at != settings.activated_at
                ):
                    state = await self._rebuild(settings, student_id, day)
                else:
                    state = stored.state
                outcome = apply_event(state, event, schedule)
                if outcome.ignored:
                    return False
                await self._records.save_zep(
                    cohort_id,
                    student_id,
                    day,
                    values=outcome.day,
                    breaks=outcome.breaks,
                    issues=outcome.issues,
                )
            await self._states.store(
                cohort_id,
                student_id,
                StoredState(outcome.state, settings.activated_at),
                outcome.due,
            )
        if outcome.issues:
            logger.info(
                "attendance zep issues cohort=%s student=%s types=%s",
                cohort_id,
                student_id,
                ",".join(i.type for i in outcome.issues),
            )
        return True

    async def _rebuild(
        self, settings: AttendanceSettings, student_id: uuid.UUID, day: date
    ) -> StudentDayState:
        """기록에서 상태를 다시 만든다 (T52 ②③)."""
        snapshot = await self._records.zep_snapshot(student_id, day)
        state = initial_state(day, settings.activated_at, snapshot)
        if not state.known and await self._records.close_open_intervals(student_id, day):
            snapshot = await self._records.zep_snapshot(student_id, day)
            state = initial_state(day, settings.activated_at, snapshot)
        return state
