"""입실 점검 두 번 (재설계 문서 7·8번, decisions T81 ①·T85·T87 ②③, 계획 R-3a).

1분 작업 뒤에 돈다. 진행 중 기수의 감시일마다 점검마다 하루 한 번만 한다(Redis).

- **QR 점검**(정상 입실 마감 5분 전 ~ 마감 전): HRD-Net 오늘 출결을 바로 받은 뒤, HRD에 연결된
  감시 대상 수강생 중 입실 QR이 없는 수강생에게 'QR 미스캔' DM을 넣는다. HRD를 받지 못하면
  그 회차는 건너뛰고 다음 분에 다시 한다(마감까지).
- **ZEP 점검**(마감 1분 뒤부터 5분 안): 감시 대상 수강생 중 ZEP 미접속이면 'ZEP 미입실',
  접속했지만 카메라가 꺼져 있으면 '카메라 OFF' DM. QR 미스캔 DM을 넣었고 아직 입실 QR이 없으면
  넣지 않는다(QR DM에 ZEP 접속 안내가 있음).
- HRD-Net에 그날 휴가 등(출결 코드 없이 이름만)으로 올라온 수강생은 두 점검 모두 건너뛴다(T87 ③).
- 놓친 점검은 그날 하지 않는다(T87 ②). 히스토리는 만들지 않고 DM만 발송 큐에 넣는다(T94 ③).
  DM을 끈 기수·종류는 큐에 넣지 않는다.
"""

import logging
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal, Protocol

from app.contexts.attendance.application.roster import RosterStudent, build_entries
from app.contexts.attendance.domain.enums import DmKind
from app.contexts.attendance.domain.hrd_sync import HrdDayValues
from app.contexts.attendance.domain.repositories import (
    AttendanceRecordStore,
    AttendanceSettingsRepository,
    ZepRecordStore,
)
from app.contexts.attendance.domain.schedule import (
    ENTRY_CHECK_WINDOW,
    DaySchedule,
    is_monitoring_day,
)
from app.core.clock import Clock
from app.core.uow import UnitOfWork
from app.shared.errors import AppError
from app.shared.time import business_date

logger = logging.getLogger(__name__)

Check = Literal["qr", "zep"]


class EntryCheckGate(Protocol):
    """기수 × 날짜 × 점검마다 한 번 (Redis `RedisZepCoordinator`)."""

    async def claim_check(self, cohort_id: uuid.UUID, day: date, check: Check) -> bool: ...

    async def release_check(self, cohort_id: uuid.UUID, day: date, check: Check) -> None: ...


class TodayHrd(Protocol):
    """오늘 HRD 출결을 바로 받는다 (`HrdAttendanceSyncService.sync_today`)."""

    async def sync_today(self, cohort_id: uuid.UUID) -> object: ...


class EntryCheckDirectory(Protocol):
    """`app.composition.attendance_cohorts`가 구현한다."""

    async def roster(self, cohort_id: uuid.UUID) -> list[RosterStudent]: ...

    async def ongoing_cohort_ids(self) -> list[uuid.UUID]: ...

    async def public_holidays(self, start: date, end: date) -> set[date]: ...


class EntryDmQueue(Protocol):
    """입실 점검 DM 발송 큐 (`TortoiseDeliveryStore`)."""

    async def enqueue_entry_dms(
        self,
        cohort_id: uuid.UUID,
        day: date,
        found: Mapping[uuid.UUID, DmKind],
        *,
        at: datetime,
        now: datetime,
    ) -> int:
        """DM을 켠 기수·종류만 넣는다(이미 있으면 건너뜀). 새로 넣은 수."""
        ...

    async def entry_dm_students(
        self, cohort_id: uuid.UUID, day: date, kind: DmKind
    ) -> set[uuid.UUID]:
        """그날 그 종류 입실 점검 DM을 넣은 수강생."""
        ...


@dataclass
class EntryCheckResult:
    qr_checked: int = 0  # 점검한 기수
    zep_checked: int = 0
    created: int = 0  # 새로 넣은 DM
    skipped: int = 0  # HRD를 받지 못해 다음으로 미룬 기수


def on_leave(values: HrdDayValues | None) -> bool:
    """HRD-Net에 출결 코드 없이 이름만 있음 (휴가 등, T87 ③)."""
    return values is not None and values.status_code is None and bool(values.status_name)


def qr_missing(linked: bool, values: HrdDayValues | None) -> bool:
    return linked and not on_leave(values) and (values is None or values.entry_minute is None)


class EntryCheckService:
    def __init__(
        self,
        *,
        settings: AttendanceSettingsRepository,
        directory: EntryCheckDirectory,
        records: AttendanceRecordStore,
        dms: EntryDmQueue,
        zep: ZepRecordStore,
        hrd: TodayHrd | None,
        gate: EntryCheckGate,
        clock: Clock,
        uow: UnitOfWork,
    ) -> None:
        """`hrd`가 None이면(HRD 설정 없음) QR 점검은 하지 않는다."""
        self._settings = settings
        self._directory = directory
        self._records = records
        self._dms = dms
        self._zep = zep
        self._hrd = hrd
        self._gate = gate
        self._clock = clock
        self._uow = uow

    async def run(self) -> EntryCheckResult:
        result = EntryCheckResult()
        now = self._clock.now()
        today = business_date(now)
        holidays: set[date] | None = None
        for cohort_id in await self._directory.ongoing_cohort_ids():
            settings = await self._settings.get_by_cohort(cohort_id)
            if settings is None:
                continue
            schedule = DaySchedule.of(settings, today)
            check = _due_check(schedule, now)
            if check is None:
                continue
            if holidays is None:
                holidays = await self._directory.public_holidays(today, today)
            if not is_monitoring_day(settings, today, holidays):
                continue
            if check == "qr" and self._hrd is None:
                continue
            if not await self._gate.claim_check(cohort_id, today, check):
                continue
            try:
                created = await self._check(cohort_id, today, check, now)
            except AppError as e:
                # HRD를 받지 못함 등: 다음 분에 다시 한다
                await self._gate.release_check(cohort_id, today, check)
                result.skipped += 1
                logger.warning("출결 입실 점검 미룸 (기수 %s, %s): %s", cohort_id, check, e.code)
                continue
            result.created += created
            if check == "qr":
                result.qr_checked += 1
            else:
                result.zep_checked += 1
        return result

    async def _check(self, cohort_id: uuid.UUID, day: date, check: Check, now: datetime) -> int:
        if check == "qr" and self._hrd is not None:
            await self._hrd.sync_today(cohort_id)
        students = await self._directory.roster(cohort_id)
        found: dict[uuid.UUID, DmKind] = {}
        async with self._uow:
            hrd = await self._records.hrd_values(cohort_id, day)
            qr_sent = (
                await self._dms.entry_dm_students(cohort_id, day, DmKind.QR_MISSING)
                if check == "zep"
                else set()
            )
            for entry in build_entries(students, day):
                if not entry.monitored:
                    continue
                student = entry.student
                kind = await self._found(
                    check, student, hrd.get(student.student_id), student.student_id in qr_sent
                )
                if kind is not None:
                    found[student.student_id] = kind
            if not found:
                return 0
            return await self._dms.enqueue_entry_dms(cohort_id, day, found, at=now, now=now)

    async def _found(
        self,
        check: Check,
        student: RosterStudent,
        values: HrdDayValues | None,
        qr_sent: bool,
    ) -> DmKind | None:
        linked = bool(student.hrd_trainee_id)
        if check == "qr":
            return DmKind.QR_MISSING if qr_missing(linked, values) else None
        if on_leave(values):
            return None
        if qr_sent and qr_missing(linked, values):
            return None  # QR DM에 ZEP 접속 안내가 있다
        presence = await self._zep.presence(student.student_id)
        if presence is None or not presence.online:
            return DmKind.ZEP_ABSENT
        if not presence.camera_on:
            return DmKind.CAMERA_OFF
        return None


def _due_check(schedule: DaySchedule, now: datetime) -> Check | None:
    """지금 할 점검 (QR: 점검 시각 ~ 마감 전, ZEP: 점검 시각부터 5분 안)."""
    if schedule.qr_check_at <= now < schedule.entry_deadline:
        return "qr"
    if schedule.zep_check_at <= now < schedule.zep_check_at + ENTRY_CHECK_WINDOW:
        return "zep"
    return None
