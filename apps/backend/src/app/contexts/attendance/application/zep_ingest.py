"""ZEP 로그 Slack 메시지 수신 → 수강생 상태 전이 → 기록 (T17·T18·T52·T53, 계획 AT-10).

1. 메시지를 ZEP 이벤트로 해석하지 못하면 버린다. 시각은 Slack `ts`(T32),
   날짜는 그 시각의 KST 날짜.
2. 이 채널을 ZEP 로그 채널로 쓰는 기수 중 지금 진행 중인 기수만 본다(감시 대상을 미리 정하지
   않고 받을 때마다 확인, T53). 감시일이 아니어도 24시간 받아 기록하고, 휴식은 감시일에만
   계산한다(T80 ⑦).
3. 그 기수들의 감시 대상 수강생(수강 중, 일시 감시 제외 아님) 닉네임으로 찾는다.
   모르거나 여러 명이면 버린다(T18·T31).
4. 수강생 잠금 안에서 DB 현재 상태와 그날 기록을 읽고 이벤트를 반영해 현재 상태·휴식·히스토리·
   일자 휴식 값을 한 트랜잭션으로 저장한 뒤(T53 ⑥), 커밋되면 Redis에 다음 확인 시각을 쓴다.
5. 수강생 DM·즉시 알림은 R-3에서 새로 붙인다(T84 ③).
"""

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
from app.contexts.attendance.domain.state import Presence, SlackRef, ZepEvent, apply_event
from app.contexts.attendance.domain.zep_log import parse_zep_message, slack_ts_to_datetime
from app.core.uow import UnitOfWork
from app.shared.time import business_date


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
    NOT_WATCHED = "not_watched"  # 진행 중 기수의 ZEP 로그 채널이 아님
    UNKNOWN_NICKNAME = "unknown_nickname"  # 감시 대상 수강생이 아님(강사·조교·하차 등)
    AMBIGUOUS_NICKNAME = "ambiguous_nickname"  # 여러 기수에 같은 닉네임
    OUT_OF_ORDER = "out_of_order"  # 이미 반영한 이벤트보다 이르거나 같음


@dataclass(frozen=True, slots=True)
class IngestResult:
    outcome: IngestOutcome
    cohort_id: uuid.UUID | None = None
    student_id: uuid.UUID | None = None
    # 발송 작업을 깨울 일이 생김 (즉시 알림 대상은 R-3, T84 ③)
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
        coordinator: ZepCoordinator,
        uow: UnitOfWork,
    ) -> None:
        self._settings = settings
        self._directory = directory
        self._records = records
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
        linked: set[uuid.UUID] = set()
        for settings, _ in watched.values():
            students = await self._directory.roster(settings.cohort_id)
            candidates += nickname_candidates(settings.cohort_id, students, day)
            linked |= {s.student_id for s in students if s.hrd_trainee_id}
        found = NicknameIndex(candidates).resolve(message.nickname)
        if not isinstance(found, Matched):
            ambiguous = isinstance(found, Ambiguous)
            return IngestResult(
                IngestOutcome.AMBIGUOUS_NICKNAME if ambiguous else IngestOutcome.UNKNOWN_NICKNAME
            )
        settings, monitoring = watched[found.cohort_id]
        event = ZepEvent(message.action, at, SlackRef(ts=ts, text=text))
        applied = await self._apply(
            settings,
            found.student_id,
            day,
            event,
            linked=found.student_id in linked,
            monitoring=monitoring,
        )
        if not applied:
            return IngestResult(IngestOutcome.OUT_OF_ORDER, found.cohort_id, found.student_id)
        return IngestResult(IngestOutcome.APPLIED, found.cohort_id, found.student_id)

    async def _watched(
        self, channel_id: str, day: date
    ) -> dict[uuid.UUID, tuple[AttendanceSettings, bool]]:
        """진행 중 기수의 (설정, 그날이 감시일인지)."""
        rows = await self._settings.list_by_channel(channel_id)
        if not rows:
            return {}
        ongoing = set(await self._directory.ongoing_cohort_ids())
        targets = [s for s in rows if s.cohort_id in ongoing]
        if not targets:
            return {}
        holidays = await self._directory.public_holidays(day, day)
        return {s.cohort_id: (s, is_monitoring_day(s, day, holidays)) for s in targets}

    async def _apply(
        self,
        settings: AttendanceSettings,
        student_id: uuid.UUID,
        day: date,
        event: ZepEvent,
        *,
        linked: bool,
        monitoring: bool,
    ) -> bool:
        """반영했으면 True, 순서가 지나 버렸으면 False."""
        cohort_id = settings.cohort_id
        schedule = DaySchedule.of(settings, day)
        async with self._coordinator.lock(cohort_id, student_id):
            async with self._uow:
                presence = await self._records.presence(student_id) or Presence()
                record = await self._records.day_record(
                    student_id, schedule, linked=linked, monitoring=monitoring
                )
                outcome = apply_event(presence, record, event, schedule)
                if outcome.ignored:
                    return False
                await self._records.save_zep(
                    cohort_id,
                    student_id,
                    day,
                    presence=outcome.presence,
                    breaks=outcome.breaks,
                    histories=outcome.histories,
                    totals=outcome.totals,
                )
            await self._coordinator.set_due(cohort_id, student_id, outcome.due)
        return True
