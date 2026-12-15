"""Airtable 수강생 명단 동기화 (plan P5, decisions A9·A10·A18·A19).

흐름: 실행 이력 생성(RUNNING) → [워커]
1. 과정-기수 테이블 조회 → 한 트랜잭션에서 HRD 과정·회차, 운영과정, 기수를 맞춤 (A20)
2. 수강생 테이블 조회(트랜잭션 밖) → 한 트랜잭션에서 신규 생성·변경 반영·원천 삭제 표시,
   실행 결과 저장.
과정-기수 레코드의 실패도 같은 실행의 실패 목록에 남긴다.

- 범위: 전체(별칭이 설정된 과정 전부) / 과정 / 기수. Airtable 수식으로 범위만 읽는다.
- upsert 키는 airtable_record_id. 새 레코드는 미가입 수강생(user_id 없음, 등록일 = 기수 시작일).
- 기존 레코드는 원천 필드(이름·휴대폰·이메일·HRD상태)와 수강 상태(A19)를 맞춘다.
- 원천 삭제 판정은 실행한 범위의 기수 안에서만 한다 (삭제하지 않고 표시만).
- 운영진이 처리할 레코드는 실행 이력의 unmapped_records에 남긴다:
  DB에 없는 기수(cohort_not_found), 기수가 바뀐 레코드(cohort_changed), 이름 오류(invalid_name).
  기수가 비었거나 별칭이 설정되지 않은 과정의 레코드는 대상이 아니라 건너뛴다.
"""

import logging
import uuid
from dataclasses import dataclass
from typing import Any, Protocol

from app.contexts.academy.application.cohort_master_sync import CohortMasterSync
from app.contexts.academy.application.zep_nicknames import ZepNicknameRefresher
from app.contexts.academy.domain.cohort_source import CohortFieldMap, code_formula
from app.contexts.academy.domain.entities import Bootcamp, Cohort, RosterSyncRun, Student
from app.contexts.academy.domain.enums import RosterSyncScope, RosterSyncStatus, RosterSyncTrigger
from app.contexts.academy.domain.repositories import (
    BootcampRepository,
    CohortRepository,
    RosterSyncLock,
    RosterSyncRunRepository,
    StudentRepository,
)
from app.contexts.academy.domain.roster import (
    CohortLabel,
    RosterFieldMap,
    RosterRecord,
    UnmappedRecord,
    cohort_formula,
    duplicate_hrd_trainee_ids,
    interpret,
    prefixes_formula,
)
from app.contexts.audit.application.recorder import AuditRecorder
from app.core.clock import Clock
from app.core.uow import UnitOfWork
from app.shared.errors import AppError, BusinessRuleViolation, ConflictError, NotFoundError

logger = logging.getLogger(__name__)


class RosterSyncDispatcher(Protocol):
    """실행을 백그라운드 작업으로 보낸다 (taskiq 작업이 구현, app.main이 연결)."""

    async def dispatch(self, run_id: uuid.UUID) -> None: ...


class RosterSource(Protocol):
    """명단 원천 (Airtable 어댑터가 구현). (레코드 ID, 필드) 목록을 돌려준다."""

    async def fetch(
        self, formula: str | None, fields: list[str]
    ) -> list[tuple[str, dict[str, Any]]]:
        """formula가 None이면 테이블 전체."""
        ...


@dataclass(frozen=True, slots=True)
class _Scope:
    bootcamps: list[Bootcamp]
    cohorts: list[Cohort]  # 원천 삭제 판정 범위
    formula: str | None  # None이면 테이블 전체 (전체 동기화)
    is_all: bool = False


def _changes(student: Student) -> tuple[Any, ...]:
    return (
        student.name,
        student.phone_number,
        student.email,
        student.birth_date,
        student.hrd_trainee_id,
        student.hrd_net_status,
        student.status,
        student.ended_at,
        student.end_reason,
        student.is_removed_in_source,
        student.source_fields,
    )


class RosterSyncService:
    def __init__(
        self,
        *,
        source: RosterSource,
        field_map: RosterFieldMap,
        cohort_source: RosterSource,
        master: CohortMasterSync,
        cohort_field_map: CohortFieldMap,
        bootcamps: BootcampRepository,
        cohorts: CohortRepository,
        students: StudentRepository,
        nicknames: ZepNicknameRefresher,
        runs: RosterSyncRunRepository,
        lock: RosterSyncLock,
        audit: AuditRecorder,
        uow: UnitOfWork,
        clock: Clock,
    ) -> None:
        self._source = source
        self._fields = field_map
        self._cohort_source = cohort_source
        self._master = master
        self._cohort_fields = cohort_field_map
        self._bootcamps = bootcamps
        self._cohorts = cohorts
        self._students = students
        self._nicknames = nicknames
        self._runs = runs
        self._lock = lock
        self._audit = audit
        self._uow = uow
        self._clock = clock

    async def request(
        self,
        trigger: RosterSyncTrigger,
        scope_type: RosterSyncScope,
        *,
        bootcamp_id: uuid.UUID | None = None,
        cohort_id: uuid.UUID | None = None,
        actor_id: uuid.UUID | None = None,
    ) -> RosterSyncRun:
        """락을 잡고 실행 이력(RUNNING)을 만든다. 실행(`execute`)이 끝나면 락을 놓는다.

        같은 범위가 이미 실행 중이면 409 `roster_sync_in_progress`.
        """
        if scope_type is RosterSyncScope.COHORT and cohort_id is not None:
            bootcamp_id = (await self._get_cohort(cohort_id)).bootcamp_id
        if not await self._lock.acquire(scope_type, bootcamp_id):
            raise ConflictError(
                "이미 진행 중인 명단 동기화가 있습니다. 끝난 뒤 다시 실행하세요.",
                code="roster_sync_in_progress",
            )
        try:
            async with self._uow:
                run = await self.create_run(
                    trigger, scope_type, bootcamp_id=bootcamp_id, cohort_id=cohort_id
                )
                if actor_id is not None:
                    await self._audit.record(
                        actor_user_id=actor_id,
                        action="academy.roster_sync.request",
                        target_type="roster_sync_run",
                        target_id=run.id,
                        after={"scope_type": scope_type.value},
                    )
        except BaseException:
            await self._lock.release(scope_type, bootcamp_id)
            raise
        return run

    async def abort(self, run_id: uuid.UUID, *, reason: str) -> None:
        """작업을 워커에 보내지 못했을 때 실행을 실패로 끝내고 락을 놓는다."""
        run = await self._runs.get(run_id)
        if run is None or run.status is not RosterSyncStatus.RUNNING:
            return
        try:
            run.fail(now=self._clock.now(), error_message=reason)
            await self._runs.save(run)
        finally:
            await self._lock.release(run.scope_type, run.bootcamp_id)

    async def run_scheduled(self) -> RosterSyncRun | None:
        """주기 동기화(전체). 다른 동기화가 실행 중이면 이번 주기는 건너뛴다."""
        try:
            run = await self.request(RosterSyncTrigger.SCHEDULED, RosterSyncScope.ALL)
        except ConflictError:
            logger.info("명단 동기화가 실행 중이라 이번 주기를 건너뜁니다.")
            return None
        return await self.execute(run.id)

    async def create_run(
        self,
        trigger: RosterSyncTrigger,
        scope_type: RosterSyncScope,
        *,
        bootcamp_id: uuid.UUID | None = None,
        cohort_id: uuid.UUID | None = None,
    ) -> RosterSyncRun:
        """실행 이력을 RUNNING으로 만든다. 대상 과정·기수가 동기화할 수 있는지 먼저 확인한다."""
        if scope_type is RosterSyncScope.COHORT and cohort_id is not None:
            cohort = await self._get_cohort(cohort_id)
            bootcamp_id = cohort.bootcamp_id
        if bootcamp_id is not None and await self._bootcamps.get(bootcamp_id) is None:
            raise NotFoundError("운영과정을 찾을 수 없습니다.", code="bootcamp_not_found")
        run = RosterSyncRun(
            trigger=trigger,
            scope_type=scope_type,
            bootcamp_id=bootcamp_id,
            cohort_id=cohort_id,
            started_at=self._clock.now(),
        )
        await self._runs.add(run)
        return run

    async def execute(self, run_id: uuid.UUID) -> RosterSyncRun:
        """실행한다. 실패하면 실행 이력에 오류를 남기고 예외를 올리지 않는다(워커용)."""
        run = await self._runs.get(run_id)
        if run is None:
            raise NotFoundError("동기화 실행을 찾을 수 없습니다.", code="roster_sync_run_not_found")
        if run.status is not RosterSyncStatus.RUNNING:
            # 이미 끝난 실행(작업 중복 전달).
            # 같은 범위의 새 실행이 잡은 락을 놓지 않도록 그대로 끝낸다
            return run
        try:
            return await self._execute(run)
        finally:
            await self._lock.release(run.scope_type, run.bootcamp_id)

    async def _execute(self, run: RosterSyncRun) -> RosterSyncRun:
        try:
            # 1) 과정-기수 테이블로 HRD·운영과정·기수를 맞춘다 (A20). 과정·기수 범위면 그 과정코드만
            master_formula = None
            if run.bootcamp_id is not None:
                bootcamp = await self._bootcamps.get(run.bootcamp_id)
                if bootcamp is None:
                    raise NotFoundError("운영과정을 찾을 수 없습니다.", code="bootcamp_not_found")
                master_formula = code_formula(self._cohort_fields.code, bootcamp.code)
            master_records = await self._cohort_source.fetch(
                master_formula, self._cohort_fields.fetch_fields()
            )
            async with self._uow:
                master = await self._master.apply(master_records)
            logger.info(
                "기수 마스터 동기화 (run=%s): 조회 %d, 운영과정 생성 %d, 기수 생성 %d·변경 %d, "
                "실패 %d",
                run.id,
                master.fetched,
                master.created_bootcamps,
                master.created_cohorts,
                master.updated_cohorts,
                len(master.unmapped),
            )
            # 2) 수강생 명단
            scope = await self._scope(run)
            fetched = await self._source.fetch(scope.formula, self._fields.fetch_fields())
            async with self._uow:
                await self._apply(run, scope, fetched, master.unmapped)
        except Exception as exc:
            message = exc.message if isinstance(exc, AppError) else f"{type(exc).__name__}: {exc}"
            logger.exception("명단 동기화 실패 (run=%s)", run.id)
            run.fail(now=self._clock.now(), error_message=message)
            await self._runs.save(run)
        return run

    # ------------------------------------------------------------------ 내부
    async def _scope(self, run: RosterSyncRun) -> _Scope:
        field = self._fields.cohort
        if run.scope_type is RosterSyncScope.COHORT:
            if run.cohort_id is None or run.bootcamp_id is None:  # RosterSyncRun이 보장한다
                raise ValueError("기수 동기화에 과정·기수가 없습니다.")
            cohort = await self._get_cohort(run.cohort_id)
            bootcamp = await self._get_syncable_bootcamp(run.bootcamp_id)
            prefix = bootcamp.airtable_cohort_prefix or ""
            label = CohortLabel(prefix=prefix, number=cohort.cohort_number)
            return _Scope([bootcamp], [cohort], cohort_formula(field, label))
        if run.scope_type is RosterSyncScope.BOOTCAMP:
            if run.bootcamp_id is None:  # RosterSyncRun이 보장한다
                raise ValueError("과정 동기화에 과정이 없습니다.")
            bootcamp = await self._get_syncable_bootcamp(run.bootcamp_id)
            cohorts = await self._cohorts.list_by_bootcamp(bootcamp.id)
            prefix = bootcamp.airtable_cohort_prefix or ""
            return _Scope([bootcamp], cohorts, prefixes_formula(field, [prefix]))
        # 전체: 과정-기수 동기화로 모든 운영과정이 맞춰졌으므로 수강생 테이블 전체를 읽는다
        bootcamps = await self._bootcamps.list_all()
        cohorts = [c for b in bootcamps for c in await self._cohorts.list_by_bootcamp(b.id)]
        return _Scope(bootcamps, cohorts, None, is_all=True)

    async def _apply(
        self,
        run: RosterSyncRun,
        scope: _Scope,
        fetched: list[tuple[str, dict[str, Any]]],
        master_unmapped: list[UnmappedRecord],
    ) -> None:
        now = self._clock.now()
        bootcamp_by_prefix = {
            b.airtable_cohort_prefix: b for b in scope.bootcamps if b.airtable_cohort_prefix
        }
        cohort_by_record = {c.airtable_record_id: c for c in scope.cohorts if c.airtable_record_id}
        all_cohorts = {
            (c.bootcamp_id, c.cohort_number): c
            for b in scope.bootcamps
            for c in await self._cohorts.list_by_bootcamp(b.id)
        }
        existing = {
            s.airtable_record_id: s
            for s in await self._students.list_by_record_ids(
                [record_id for record_id, _ in fetched]
            )
        }

        created: list[Student] = []
        changed: list[Student] = []
        unmapped: list[UnmappedRecord] = list(master_unmapped)
        seen: set[str] = set()
        synced: dict[uuid.UUID, tuple[Student, RosterRecord]] = {}
        before_values: dict[uuid.UUID, tuple[Any, ...]] = {}
        for record_id, fields in fetched:
            seen.add(record_id)
            interpreted = interpret(record_id, fields, self._fields)
            if interpreted is None:
                continue
            if isinstance(interpreted, UnmappedRecord):
                unmapped.append(interpreted)
                continue
            student = existing.get(record_id)
            cohort: Cohort | None
            if interpreted.cohort_record_id is not None:
                # 과정-기수 레코드 링크로 찾는다 (A20)
                cohort = cohort_by_record.get(interpreted.cohort_record_id)
                if cohort is None and not scope.is_all:
                    continue  # 다른 과정·기수의 레코드 (범위 밖)
            else:
                label = interpreted.cohort
                bootcamp = bootcamp_by_prefix.get(label.prefix) if label else None
                if label is None or bootcamp is None:
                    continue  # 별칭이 설정되지 않은 과정 (범위 밖)
                cohort = all_cohorts.get((bootcamp.id, label.number))
            if cohort is None:
                unmapped.append(_unmapped(interpreted, "cohort_not_found", student))
                continue
            if student is not None and student.cohort_id != cohort.id:
                unmapped.append(_unmapped(interpreted, "cohort_changed", student))
                continue
            if interpreted.hrd_trainee_id_invalid:
                unmapped.append(_unmapped(interpreted, "invalid_hrd_trainee_id", student))
            if student is None:
                new_student = self._new_student(interpreted, cohort, now)
                created.append(new_student)
                synced[new_student.id] = (new_student, interpreted)
                continue
            synced[student.id] = (student, interpreted)
            before_values[student.id] = _changes(student)
            before = _changes(student)
            identity_before = (student.name, student.phone_number)
            student.apply_source(
                name=interpreted.name,
                phone_number=interpreted.phone_number,
                email=interpreted.email,
                birth_date=interpreted.birth_date,
                hrd_trainee_id=interpreted.hrd_trainee_id,
                hrd_net_status=interpreted.hrd_status,
                source_fields=interpreted.source_fields,
                synced_at=now,
            )
            student.sync_enrollment(
                interpreted.enrollment_status,
                ended_on=interpreted.ended_on,
                reason=interpreted.status_text,
            )
            if _changes(student) != before:
                changed.append(student)
                if student.is_claimed and (student.name, student.phone_number) != identity_before:
                    await self._audit.record(
                        actor_user_id=None,
                        action="academy.student.source_identity_changed",
                        target_type="student",
                        target_id=student.id,
                        before={"name": identity_before[0], "phone_number": identity_before[1]},
                        after={"name": student.name, "phone_number": student.phone_number},
                    )

        removed = [
            s
            for s in await self._students.list_sourced_by_cohorts([c.id for c in scope.cohorts])
            if s.airtable_record_id not in seen and not s.is_removed_in_source
        ]
        for student in removed:
            student.mark_removed_in_source()

        # 같은 기수에서 HRD 훈련생 ID가 겹치면 모두 비운다 (T50). 이번에 받지 않은 수강생
        # (원천 삭제 등)의 예전 값도 함께 본다.
        touched = {s.cohort_id for s, _ in synced.values()}
        removed_by_id = {s.id: s for s in removed}
        others = [
            removed_by_id.get(s.id, s)  # 원천 삭제로 저장할 객체를 그대로 고친다
            for s in await self._students.list_sourced_by_cohorts(list(touched))
            if s.id not in synced
        ]
        pool = [s for s, _ in synced.values()] + others
        duplicates = duplicate_hrd_trainee_ids((s.id, s.cohort_id, s.hrd_trainee_id) for s in pool)
        changed_ids = {s.id for s in [*changed, *removed]}
        created_ids = {s.id for s in created}
        for student in pool:
            if student.id not in duplicates:
                continue
            student.clear_hrd_trainee_id()
            if student.id in synced:
                unmapped.append(
                    _unmapped(synced[student.id][1], "duplicate_hrd_trainee_id", student)
                )
            if student.id in created_ids or student.id in changed_ids:
                continue
            if student.id in before_values and _changes(student) == before_values[student.id]:
                continue  # 이미 비어 있었다
            changed.append(student)
            changed_ids.add(student.id)

        # 바뀐 행을 먼저 저장해야 새 수강생이 옮겨 간 HRD 훈련생 ID와 겹치지 않는다
        await self._students.save_many([*changed, *removed], now=now)
        await self._students.add_many(created)
        # ZEP 닉네임 자동 계산 (T33): 범위의 기수 + 새 수강생이 들어간 기수
        await self._nicknames.refresh(
            {c.id for c in scope.cohorts} | {s.cohort_id for s in created}
        )
        run.succeed(
            now=now,
            fetched=len(fetched),
            upserted=len(created) + len(changed),
            removed=len(removed),
            unmapped_records=[u.as_json() for u in unmapped],
        )
        await self._runs.save(run)

    def _new_student(self, record: RosterRecord, cohort: Cohort, now: Any) -> Student:
        student = Student(
            cohort_id=cohort.id,
            airtable_record_id=record.record_id,
            name=record.name,
            phone_number=record.phone_number,
            email=record.email,
            birth_date=record.birth_date,
            hrd_trainee_id=record.hrd_trainee_id,
            hrd_net_status=record.hrd_status,
            source_fields=record.source_fields,
            synced_at=now,
            enrolled_at=cohort.start_date,
        )
        student.sync_enrollment(
            record.enrollment_status, ended_on=record.ended_on, reason=record.status_text
        )
        return student

    async def _get_cohort(self, cohort_id: uuid.UUID) -> Cohort:
        cohort = await self._cohorts.get(cohort_id)
        if cohort is None:
            raise NotFoundError("기수를 찾을 수 없습니다.", code="cohort_not_found")
        return cohort

    async def _get_syncable_bootcamp(self, bootcamp_id: uuid.UUID) -> Bootcamp:
        bootcamp = await self._bootcamps.get(bootcamp_id)
        if bootcamp is None:
            raise NotFoundError("운영과정을 찾을 수 없습니다.", code="bootcamp_not_found")
        if not bootcamp.airtable_cohort_prefix:
            raise BusinessRuleViolation(
                "Airtable 기수 별칭이 설정되지 않은 과정입니다.", code="airtable_prefix_missing"
            )
        return bootcamp


def _unmapped(record: RosterRecord, reason: str, student: Student | None) -> UnmappedRecord:
    return UnmappedRecord(
        record_id=record.record_id,
        name=record.name,
        cohort_label=str(record.cohort) if record.cohort else record.cohort_record_id,
        reason=reason,
        existing_student_id=student.id if student else None,
    )
