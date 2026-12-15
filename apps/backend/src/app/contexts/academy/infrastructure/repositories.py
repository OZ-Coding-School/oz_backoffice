"""academy 리포지토리 구현 (Tortoise)."""

import re
import uuid
from collections.abc import Collection
from datetime import datetime

from tortoise.exceptions import IntegrityError
from tortoise.expressions import Q

from app.contexts.academy.domain.entities import (
    Bootcamp,
    Cohort,
    HrdNetBootcamp,
    HrdNetBootcampCohort,
    RosterSyncRun,
    Student,
    StudentAttendanceLink,
)
from app.contexts.academy.domain.enums import (
    CohortStatus,
    EnrollmentStatus,
    RosterSyncScope,
    RosterSyncStatus,
    ZepNicknameSource,
)
from app.contexts.academy.domain.zep_nickname import NicknameState
from app.contexts.academy.infrastructure.models import (
    BootcampModel,
    CohortModel,
    HrdNetBootcampCohortModel,
    HrdNetBootcampModel,
    RosterSyncRunModel,
    StudentModel,
)
from app.core.persistence import TortoiseRepository
from app.shared.errors import ConflictError


class TortoiseHrdNetBootcampRepository(TortoiseRepository[HrdNetBootcamp, HrdNetBootcampModel]):
    model = HrdNetBootcampModel
    entity = HrdNetBootcamp
    fields = (
        "name",
        "hrd_net_id",
        "train_type",
        "ncs1_se",
        "ncs2_se",
        "ncs3_se",
        "weekend_se",
        "day_night_se",
        "total_train_fee",
        "train_fee_per_hour",
        "total_train_hours",
        "total_train_days",
    )

    async def get_by_hrd_net_id(self, hrd_net_id: str) -> HrdNetBootcamp | None:
        row = await HrdNetBootcampModel.get_or_none(hrd_net_id=hrd_net_id.strip())
        return self.to_entity(row) if row else None

    async def list_all(self) -> list[HrdNetBootcamp]:
        return [self.to_entity(row) for row in await HrdNetBootcampModel.all().order_by("name")]


class TortoiseHrdNetBootcampCohortRepository(
    TortoiseRepository[HrdNetBootcampCohort, HrdNetBootcampCohortModel]
):
    model = HrdNetBootcampCohortModel
    entity = HrdNetBootcampCohort
    fields = (
        "hrd_net_bootcamp_id",
        "cohort_number",
        "train_start_date",
        "train_end_date",
        "self_pay_amount",
    )

    async def get_by_number(
        self, hrd_net_bootcamp_id: uuid.UUID, cohort_number: int
    ) -> HrdNetBootcampCohort | None:
        row = await HrdNetBootcampCohortModel.get_or_none(
            hrd_net_bootcamp_id=hrd_net_bootcamp_id, cohort_number=cohort_number
        )
        return self.to_entity(row) if row else None

    async def list_by_bootcamp(self, hrd_net_bootcamp_id: uuid.UUID) -> list[HrdNetBootcampCohort]:
        rows = await HrdNetBootcampCohortModel.filter(
            hrd_net_bootcamp_id=hrd_net_bootcamp_id
        ).order_by("cohort_number")
        return [self.to_entity(row) for row in rows]


class TortoiseBootcampRepository(TortoiseRepository[Bootcamp, BootcampModel]):
    model = BootcampModel
    entity = Bootcamp
    fields = (
        "hrd_net_bootcamp_id",
        "name",
        "code",
        "is_active",
        "airtable_cohort_prefix",
        "crm_base_id",
        "attendance_slack_channel_id",
    )

    async def get_by_code(self, code: str) -> Bootcamp | None:
        row = await BootcampModel.get_or_none(code=code.strip().upper())
        return self.to_entity(row) if row else None

    async def get_by_name(self, name: str) -> Bootcamp | None:
        row = await BootcampModel.get_or_none(name=name.strip())
        return self.to_entity(row) if row else None

    async def get_by_airtable_prefix(self, prefix: str) -> Bootcamp | None:
        row = await BootcampModel.get_or_none(airtable_cohort_prefix=prefix.strip())
        return self.to_entity(row) if row else None

    async def list_active(self) -> list[Bootcamp]:
        rows = await BootcampModel.filter(is_active=True).order_by("name")
        return [self.to_entity(row) for row in rows]

    async def list_all(self) -> list[Bootcamp]:
        return [self.to_entity(row) for row in await BootcampModel.all().order_by("name")]


class TortoiseCohortRepository(TortoiseRepository[Cohort, CohortModel]):
    model = CohortModel
    entity = Cohort
    fields = (
        "hrd_net_cohort_id",
        "bootcamp_id",
        "cohort_number",
        "start_date",
        "end_date",
        "status",
        "discord_guild_id",
        "airtable_record_id",
        "recruitment_start_date",
    )

    async def get_by_airtable_record_id(self, record_id: str) -> Cohort | None:
        row = await CohortModel.get_or_none(airtable_record_id=record_id)
        return self.to_entity(row) if row else None

    async def get_by_number(self, bootcamp_id: uuid.UUID, cohort_number: int) -> Cohort | None:
        row = await CohortModel.get_or_none(bootcamp_id=bootcamp_id, cohort_number=cohort_number)
        return self.to_entity(row) if row else None

    async def list_by_bootcamp(self, bootcamp_id: uuid.UUID) -> list[Cohort]:
        rows = await CohortModel.filter(bootcamp_id=bootcamp_id).order_by("cohort_number")
        return [self.to_entity(row) for row in rows]

    async def list_by_statuses(self, statuses: Collection[CohortStatus]) -> list[Cohort]:
        rows = await CohortModel.filter(status__in=list(statuses)).order_by(
            "bootcamp_id", "cohort_number"
        )
        return [self.to_entity(row) for row in rows]

    async def list_by_ids(self, cohort_ids: Collection[uuid.UUID]) -> list[Cohort]:
        if not cohort_ids:
            return []
        rows = await CohortModel.filter(id__in=list(cohort_ids))
        return [self.to_entity(row) for row in rows]


ATTENDANCE_LINK_COLUMNS = {
    "zep_nickname": "zep_nickname",
    "zep_nickname_source": "zep_nickname_source",
    "zep_nickname_changed_at": "zep_nickname_changed_at",
    "discord_user_id": "discord_user_id",
    "paused_from": "attendance_paused_from",
    "paused_until": "attendance_paused_until",
    "pause_reason": "attendance_pause_reason",
    "hrd_trainee_id": "hrd_trainee_id",
}


class TortoiseStudentRepository(TortoiseRepository[Student, StudentModel]):
    model = StudentModel
    entity = Student
    fields = (
        "user_id",
        "cohort_id",
        "airtable_record_id",
        "name",
        "phone_number",
        "email",
        "birth_date",
        "hrd_net_status",
        "source_fields",
        "synced_at",
        "is_removed_in_source",
        "status",
        "enrolled_at",
        "ended_at",
        "end_reason",
    )

    async def get_by_user_and_cohort(
        self, user_id: uuid.UUID, cohort_id: uuid.UUID
    ) -> Student | None:
        row = await StudentModel.get_or_none(user_id=user_id, cohort_id=cohort_id)
        return self.to_entity(row) if row else None

    async def list_by_user(self, user_id: uuid.UUID) -> list[Student]:
        rows = await StudentModel.filter(user_id=user_id).order_by("enrolled_at")
        return [self.to_entity(row) for row in rows]

    async def list_by_record_ids(self, airtable_record_ids: list[str]) -> list[Student]:
        if not airtable_record_ids:
            return []
        rows = await StudentModel.filter(airtable_record_id__in=airtable_record_ids)
        return [self.to_entity(row) for row in rows]

    async def list_sourced_by_cohorts(self, cohort_ids: list[uuid.UUID]) -> list[Student]:
        if not cohort_ids:
            return []
        rows = await StudentModel.filter(cohort_id__in=cohort_ids, airtable_record_id__isnull=False)
        return [self.to_entity(row) for row in rows]

    async def list_by_ids(self, student_ids: list[uuid.UUID]) -> list[Student]:
        if not student_ids:
            return []
        return [self.to_entity(row) for row in await StudentModel.filter(id__in=student_ids)]

    async def list_by_cohort(
        self, cohort_id: uuid.UUID, *, claimed: bool | None, include_removed: bool
    ) -> list[Student]:
        query = StudentModel.filter(cohort_id=cohort_id)
        if claimed is not None:
            query = query.filter(user_id__isnull=not claimed)
        if not include_removed:
            query = query.filter(is_removed_in_source=False)
        return [self.to_entity(row) for row in await query.order_by("name", "id")]

    async def add_many(self, students: list[Student]) -> None:
        await StudentModel.bulk_create(
            [StudentModel(id=s.id, **self.to_values(s)) for s in students], batch_size=500
        )

    async def save_many(self, students: list[Student], *, now: datetime) -> None:
        if not students:
            return
        rows = [StudentModel(id=s.id, **self.to_values(s), updated_at=now) for s in students]
        await StudentModel.bulk_update(rows, fields=[*self.fields, "updated_at"], batch_size=500)

    async def get_by_record_id(self, airtable_record_id: str) -> Student | None:
        row = await StudentModel.get_or_none(airtable_record_id=airtable_record_id)
        return self.to_entity(row) if row else None

    # 출결 연결 칸 (명단 동기화의 `fields`에 넣지 않아 동기화가 덮어쓰지 않는다, T3)
    async def attendance_links(
        self, student_ids: list[uuid.UUID]
    ) -> dict[uuid.UUID, StudentAttendanceLink]:
        if not student_ids:
            return {}
        rows = await StudentModel.filter(id__in=student_ids).values(
            "id", *ATTENDANCE_LINK_COLUMNS.values()
        )
        return {
            uuid.UUID(str(row["id"])): StudentAttendanceLink(
                **{name: row[column] for name, column in ATTENDANCE_LINK_COLUMNS.items()}
            )
            for row in rows
        }

    async def save_attendance_link(
        self, student_id: uuid.UUID, link: StudentAttendanceLink
    ) -> None:
        values = {column: getattr(link, name) for name, column in ATTENDANCE_LINK_COLUMNS.items()}
        try:
            await StudentModel.filter(id=student_id).update(**values)
        except IntegrityError as exc:
            if "uid_students_cohort__59f64f" in str(exc) or "hrd_trainee_id" in str(exc):
                raise ConflictError(
                    "같은 기수의 다른 수강생에게 연결된 HRD 훈련생입니다.",
                    code="attendance_hrd_trainee_taken",
                ) from exc
            if "uid_students_cohort__27013c" in str(exc) or "zep_nickname" in str(exc):
                raise ConflictError(
                    "같은 기수에 같은 ZEP 닉네임이 있습니다.", code="attendance_nickname_taken"
                ) from exc
            raise ConflictError(
                "같은 기수에 같은 Discord 사용자 ID가 있습니다.", code="attendance_discord_taken"
            ) from exc

    async def nickname_states(
        self, cohort_ids: list[uuid.UUID]
    ) -> dict[uuid.UUID, list[NicknameState]]:
        """기수별 닉네임 상태 (원천 삭제 포함, ID순)."""
        states: dict[uuid.UUID, list[NicknameState]] = {c: [] for c in cohort_ids}
        if not cohort_ids:
            return states
        rows = (
            await StudentModel.filter(cohort_id__in=cohort_ids)
            .order_by("id")
            .values(
                "id",
                "cohort_id",
                "name",
                "is_removed_in_source",
                "zep_nickname",
                "zep_nickname_source",
            )
        )
        for row in rows:
            source = row["zep_nickname_source"]
            states[uuid.UUID(str(row["cohort_id"]))].append(
                NicknameState(
                    student_id=uuid.UUID(str(row["id"])),
                    name=row["name"],
                    is_removed=row["is_removed_in_source"],
                    nickname=row["zep_nickname"],
                    source=ZepNicknameSource(source) if source else None,
                )
            )
        return states

    async def apply_auto_nicknames(
        self, values: dict[uuid.UUID, str | None], *, changed: set[uuid.UUID], now: datetime
    ) -> None:
        """자동 닉네임 반영. 값을 서로 바꾸는 경우(A↔B)에도 유니크가 깨지지 않도록 먼저 모두
        비운 뒤 채운다. `changed`는 이전 값이 있던 수강생(자동 변경 시각을 남긴다)."""
        if not values:
            return
        await StudentModel.filter(id__in=list(values)).update(
            zep_nickname=None, zep_nickname_source=None, zep_nickname_changed_at=None
        )
        for student_id, value in values.items():
            if value is None:
                continue
            await StudentModel.filter(id=student_id).update(
                zep_nickname=value,
                zep_nickname_source=ZepNicknameSource.AUTO,
                zep_nickname_changed_at=now if student_id in changed else None,
            )

    async def search_claimable(
        self,
        *,
        cohort_ids: Collection[uuid.UUID] | None,
        name: str,
        phone_number: str | None,
        query: str | None,
        limit: int,
    ) -> list[Student]:
        rows = StudentModel.filter(user_id__isnull=True, is_removed_in_source=False)
        if cohort_ids is not None:
            if not cohort_ids:
                return []
            rows = rows.filter(cohort_id__in=list(cohort_ids))
        if query:
            cond = Q(name__icontains=query)
            digits = re.sub(r"\D", "", query)
            if len(digits) >= 3:
                cond |= Q(phone_number__contains=digits)
        else:
            cond = Q(name=name)
            if phone_number:
                cond |= Q(phone_number=phone_number)
        found = await rows.filter(cond).order_by("name", "id").limit(limit)
        return [self.to_entity(row) for row in found]

    async def find_claimable_by_name_and_phone(self, name: str, phone_number: str) -> list[Student]:
        rows = await StudentModel.filter(
            name=name,
            phone_number=phone_number,
            status=EnrollmentStatus.ENROLLED,
            is_removed_in_source=False,
            user_id__isnull=True,
        ).order_by("id")
        return [self.to_entity(row) for row in rows]


class TortoiseRosterSyncRunRepository(TortoiseRepository[RosterSyncRun, RosterSyncRunModel]):
    model = RosterSyncRunModel
    entity = RosterSyncRun
    fields = (
        "trigger",
        "scope_type",
        "bootcamp_id",
        "cohort_id",
        "status",
        "started_at",
        "finished_at",
        "fetched_count",
        "upserted_count",
        "removed_count",
        "unmapped_count",
        "unmapped_records",
        "error_message",
    )

    async def list_recent(self, *, before: uuid.UUID | None, limit: int) -> list[RosterSyncRun]:
        query = RosterSyncRunModel.all()
        if before is not None:
            query = query.filter(id__lt=before)
        rows = await query.order_by("-id").limit(limit)
        return [self.to_entity(row) for row in rows]

    async def latest_succeeded(self, scope_type: RosterSyncScope) -> RosterSyncRun | None:
        row = (
            await RosterSyncRunModel.filter(
                scope_type=scope_type, status=RosterSyncStatus.SUCCEEDED
            )
            .order_by("-id")
            .first()
        )
        return self.to_entity(row) if row else None
