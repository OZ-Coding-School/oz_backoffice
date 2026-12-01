"""mentoring 리포지토리 구현 (Tortoise)."""

import uuid
from datetime import UTC, date, datetime
from typing import Any, cast

from tortoise.exceptions import IntegrityError
from tortoise.expressions import Q, Subquery
from tortoise.functions import Count, Min, Sum

from app.contexts.mentoring.domain.artifact import MentoringArtifact
from app.contexts.mentoring.domain.assignment import CohortMentor
from app.contexts.mentoring.domain.availability import Interval
from app.contexts.mentoring.domain.balance import BalanceAccount, BalanceTransaction
from app.contexts.mentoring.domain.enums import (
    MentoringArtifactStatus,
    MentoringBalanceTransactionType,
    MentoringRequestStatus,
    MentoringSessionStatus,
    MentoringSettlementStatus,
)
from app.contexts.mentoring.domain.note import MentoringSessionNote
from app.contexts.mentoring.domain.request import (
    MentoringRequest,
    RequestQuery,
    ReservationView,
)
from app.contexts.mentoring.domain.schedule import (
    MentorUnavailablePeriod,
    mask_to_weekdays,
    weekdays_to_mask,
)
from app.contexts.mentoring.domain.session import (
    CLOSED_STATUSES,
    OPEN_STATUSES,
    MentoringSession,
    SessionQuery,
    SessionView,
)
from app.contexts.mentoring.domain.settings import (
    CohortMentoringSettings,
    MentoringBlockTime,
    MentoringHoliday,
    OperatingHours,
    PublicHoliday,
    PublicHolidaySync,
)
from app.contexts.mentoring.domain.settlement import (
    MentoringSettlement,
    SettlementItem,
    SettlementTotals,
)
from app.contexts.mentoring.domain.team import MentoringTeam, TeamActivity
from app.contexts.mentoring.domain.transcript import TranscriptEntry
from app.contexts.mentoring.infrastructure.models import (
    CohortMentoringBlockTimeModel,
    CohortMentoringSettingsModel,
    CohortMentorModel,
    MentoringArtifactModel,
    MentoringBalanceAccountModel,
    MentoringBalanceTransactionModel,
    MentoringHolidayModel,
    MentoringRequestModel,
    MentoringSessionModel,
    MentoringSessionNoteModel,
    MentoringSettlementItemModel,
    MentoringSettlementModel,
    MentoringTeamMemberModel,
    MentoringTeamModel,
    MentoringTranscriptEntryModel,
    MentorUnavailablePeriodModel,
    PublicHolidayModel,
    PublicHolidaySyncModel,
)
from app.core.persistence import TortoiseRepository
from app.shared.errors import ConflictError
from app.shared.ids import new_id

ACTIVE_ASSIGNMENT_INDEX = "uid_cohort_mentors_active"


class TortoiseCohortMentoringSettingsRepository(
    TortoiseRepository[CohortMentoringSettings, CohortMentoringSettingsModel]
):
    model = CohortMentoringSettingsModel
    entity = CohortMentoringSettings
    fields = (
        "cohort_id",
        "allow_team_mentoring",
        "allow_1_on_1",
        "default_1on1_minutes",
        "default_team_minutes",
        "min_lead_hours",
        "allowed_duration",
        "max_pending_requests",
    )

    def to_entity(self, row: CohortMentoringSettingsModel) -> CohortMentoringSettings:
        entity = super().to_entity(row)
        entity.weekday_hours = _hours(row.weekday_open_minute, row.weekday_close_minute)
        entity.weekend_hours = _hours(row.weekend_open_minute, row.weekend_close_minute)
        entity.created_at = row.created_at
        entity.updated_at = row.updated_at
        return entity

    def to_values(self, entity: CohortMentoringSettings) -> dict[str, Any]:
        values = super().to_values(entity)
        for prefix, hours in (("weekday", entity.weekday_hours), ("weekend", entity.weekend_hours)):
            values[f"{prefix}_open_minute"] = hours.start_minute if hours else None
            values[f"{prefix}_close_minute"] = hours.end_minute if hours else None
        return values

    async def get_by_cohort(self, cohort_id: uuid.UUID) -> CohortMentoringSettings | None:
        row = await CohortMentoringSettingsModel.get_or_none(cohort_id=cohort_id)
        return self.to_entity(row) if row else None

    async def lock_by_cohort(self, cohort_id: uuid.UUID) -> CohortMentoringSettings | None:
        row = await CohortMentoringSettingsModel.select_for_update().get_or_none(
            cohort_id=cohort_id
        )
        return self.to_entity(row) if row else None


def _hours(open_minute: int | None, close_minute: int | None) -> OperatingHours | None:
    if open_minute is None or close_minute is None:
        return None
    return OperatingHours(start_minute=open_minute, end_minute=close_minute)


class TortoiseMentoringBlockTimeRepository(
    TortoiseRepository[MentoringBlockTime, CohortMentoringBlockTimeModel]
):
    model = CohortMentoringBlockTimeModel
    entity = MentoringBlockTime
    fields = ("cohort_id", "period_start", "period_end", "start_time", "end_time", "reason")

    def to_entity(self, row: CohortMentoringBlockTimeModel) -> MentoringBlockTime:
        # 컬럼은 시간대 없는 TIME(한국 시각 "시:분")이다. Tortoise(use_tz)가 붙이는 UTC를 뗀다
        entity = super().to_entity(row)
        entity.start_time = entity.start_time.replace(tzinfo=None)
        entity.end_time = entity.end_time.replace(tzinfo=None)
        return entity

    def to_values(self, entity: MentoringBlockTime) -> dict[str, Any]:
        # Tortoise(use_tz)가 시간대 없는 시각에 경고를 내므로 표시만 붙여 넘긴다
        # (TIME 컬럼에는 시:분만 저장된다)
        values = super().to_values(entity)
        values["start_time"] = entity.start_time.replace(tzinfo=UTC)
        values["end_time"] = entity.end_time.replace(tzinfo=UTC)
        return values

    async def list_by_cohort(self, cohort_id: uuid.UUID) -> list[MentoringBlockTime]:
        rows = await CohortMentoringBlockTimeModel.filter(cohort_id=cohort_id).order_by(
            "period_start", "start_time", "id"
        )
        return [self.to_entity(row) for row in rows]


class TortoiseMentoringHolidayRepository(
    TortoiseRepository[MentoringHoliday, MentoringHolidayModel]
):
    model = MentoringHolidayModel
    entity = MentoringHoliday
    fields = ("holiday_date", "name")

    async def get_by_date(self, day: date) -> MentoringHoliday | None:
        row = await MentoringHolidayModel.get_or_none(holiday_date=day)
        return self.to_entity(row) if row else None

    async def list_between(self, start: date, end: date) -> list[MentoringHoliday]:
        rows = await MentoringHolidayModel.filter(
            holiday_date__gte=start, holiday_date__lte=end
        ).order_by("holiday_date")
        return [self.to_entity(row) for row in rows]


class TortoisePublicHolidayRepository:
    async def list_between(self, start: date, end: date) -> list[PublicHoliday]:
        rows = await PublicHolidayModel.filter(
            holiday_date__gte=start, holiday_date__lte=end
        ).order_by("holiday_date", "name")
        return [PublicHoliday(holiday_date=row.holiday_date, name=row.name) for row in rows]

    async def replace_year(
        self, year: int, holidays: list[PublicHoliday], synced_at: datetime
    ) -> None:
        await PublicHolidayModel.filter(
            holiday_date__gte=date(year, 1, 1), holiday_date__lte=date(year, 12, 31)
        ).delete()
        if holidays:
            await PublicHolidayModel.bulk_create(
                [PublicHolidayModel(holiday_date=h.holiday_date, name=h.name) for h in holidays]
            )
        await PublicHolidaySyncModel.update_or_create(
            defaults={"synced_at": synced_at, "holiday_count": len(holidays)}, year=year
        )

    async def get_sync(self, year: int) -> PublicHolidaySync | None:
        row = await PublicHolidaySyncModel.get_or_none(year=year)
        if row is None:
            return None
        return PublicHolidaySync(
            year=row.year, synced_at=row.synced_at, holiday_count=row.holiday_count
        )


class TortoiseCohortMentorRepository(TortoiseRepository[CohortMentor, CohortMentorModel]):
    model = CohortMentorModel
    entity = CohortMentor
    fields = (
        "cohort_id",
        "mentor_id",
        "start_date",
        "contract_id",
        "end_date",
        "is_active",
        "deactivated_at",
        "deactivation_reason",
    )

    def to_entity(self, row: CohortMentorModel) -> CohortMentor:
        entity = super().to_entity(row)
        entity.created_at = row.created_at
        entity.updated_at = row.updated_at
        return entity

    async def add(self, entity: CohortMentor) -> None:
        await self._guard(super().add(entity))

    async def save(self, entity: CohortMentor) -> None:
        await self._guard(super().save(entity))

    @staticmethod
    async def _guard(operation: Any) -> None:
        """동시 요청이 서비스 검사를 지나도 부분 유니크가 막는다 → 409."""
        try:
            await operation
        except IntegrityError as exc:
            if ACTIVE_ASSIGNMENT_INDEX not in str(exc):
                raise
            raise ConflictError(
                "이 기수에 이미 활성 배정된 멘토입니다.", code="assignment_already_exists"
            ) from exc

    async def list_by_ids(self, assignment_ids: list[uuid.UUID]) -> list[CohortMentor]:
        if not assignment_ids:
            return []
        rows = await CohortMentorModel.filter(id__in=assignment_ids)
        return [self.to_entity(row) for row in rows]

    async def find_active(self, mentor_id: uuid.UUID, cohort_id: uuid.UUID) -> CohortMentor | None:
        row = await CohortMentorModel.get_or_none(
            mentor_id=mentor_id, cohort_id=cohort_id, is_active=True
        )
        return self.to_entity(row) if row else None

    async def list_by_cohort(
        self, cohort_id: uuid.UUID, *, include_inactive: bool
    ) -> list[CohortMentor]:
        query = CohortMentorModel.filter(cohort_id=cohort_id)
        if not include_inactive:
            query = query.filter(is_active=True)
        rows = await query.order_by("-is_active", "start_date", "id")
        return [self.to_entity(row) for row in rows]

    async def list_by_mentor(
        self, mentor_id: uuid.UUID, *, include_inactive: bool
    ) -> list[CohortMentor]:
        query = CohortMentorModel.filter(mentor_id=mentor_id)
        if not include_inactive:
            query = query.filter(is_active=True)
        rows = await query.order_by("-is_active", "-start_date", "id")
        return [self.to_entity(row) for row in rows]

    async def list_active_by_mentors(self, mentor_ids: list[uuid.UUID]) -> list[CohortMentor]:
        if not mentor_ids:
            return []
        rows = await CohortMentorModel.filter(mentor_id__in=mentor_ids, is_active=True).order_by(
            "-start_date", "id"
        )
        return [self.to_entity(row) for row in rows]

    async def list_active_by_contract(self, contract_id: uuid.UUID) -> list[CohortMentor]:
        rows = await CohortMentorModel.filter(contract_id=contract_id, is_active=True).order_by(
            "start_date", "id"
        )
        return [self.to_entity(row) for row in rows]

    async def list_expired(self, today: date) -> list[CohortMentor]:
        rows = await CohortMentorModel.filter(is_active=True, end_date__lt=today).order_by("id")
        return [self.to_entity(row) for row in rows]


class TortoiseMentorUnavailablePeriodRepository(
    TortoiseRepository[MentorUnavailablePeriod, MentorUnavailablePeriodModel]
):
    model = MentorUnavailablePeriodModel
    entity = MentorUnavailablePeriod
    fields = ("mentor_id", "repeat", "starts_at", "ends_at", "repeat_until", "category", "reason")

    def to_entity(self, row: MentorUnavailablePeriodModel) -> MentorUnavailablePeriod:
        entity = MentorUnavailablePeriod(
            id=row.id,
            weekdays=mask_to_weekdays(row.weekdays_mask),
            **{name: getattr(row, name) for name in self.fields},
        )
        entity.created_at = row.created_at
        entity.updated_at = row.updated_at
        return entity

    def to_values(self, entity: MentorUnavailablePeriod) -> dict[str, Any]:
        values = super().to_values(entity)
        values["weekdays_mask"] = weekdays_to_mask(entity.weekdays)
        return values

    async def list_by_mentor(self, mentor_id: uuid.UUID) -> list[MentorUnavailablePeriod]:
        rows = await MentorUnavailablePeriodModel.filter(mentor_id=mentor_id).order_by(
            "starts_at", "id"
        )
        return [self.to_entity(row) for row in rows]


class TortoiseMentoringTeamRepository:
    """팀과 팀원을 함께 다룬다 (팀원은 루트와 함께 저장)."""

    async def add(self, team: MentoringTeam) -> None:
        await MentoringTeamModel.create(
            id=team.id,
            cohort_id=team.cohort_id,
            mentor_id=team.mentor_id,
            team_number=team.team_number,
            name=team.name,
        )
        await self._insert_members(team, team.member_ids)

    async def save(self, team: MentoringTeam) -> None:
        await MentoringTeamModel.filter(id=team.id).update(mentor_id=team.mentor_id, name=team.name)
        row = await MentoringTeamModel.get(id=team.id)
        await row.save(update_fields=["updated_at"])  # auto_now 갱신
        current = set(
            await MentoringTeamMemberModel.filter(team_id=team.id).values_list(
                "student_id", flat=True
            )
        )
        wanted = set(team.member_ids)
        if removed := current - wanted:
            await MentoringTeamMemberModel.filter(
                team_id=team.id, student_id__in=list(removed)
            ).delete()
        await self._insert_members(team, [s for s in team.member_ids if s not in current])

    async def get(self, team_id: uuid.UUID) -> MentoringTeam | None:
        row = await MentoringTeamModel.get_or_none(id=team_id)
        if row is None:
            return None
        return (await self._with_members([row]))[0]

    async def delete(self, team_id: uuid.UUID) -> None:
        try:
            await MentoringTeamModel.filter(id=team_id).delete()
        except IntegrityError as exc:
            raise ConflictError(
                "시간 계좌나 신청이 있는 팀은 삭제할 수 없습니다.", code="team_in_use"
            ) from exc

    async def list_by_cohort(self, cohort_id: uuid.UUID) -> list[MentoringTeam]:
        rows = await MentoringTeamModel.filter(cohort_id=cohort_id).order_by("team_number")
        return await self._with_members(rows)

    async def next_number(self, cohort_id: uuid.UUID) -> int:
        top = await MentoringTeamModel.filter(cohort_id=cohort_id).order_by("-team_number").first()
        return top.team_number + 1 if top else 1

    async def team_of_students(self, student_ids: list[uuid.UUID]) -> dict[uuid.UUID, uuid.UUID]:
        if not student_ids:
            return {}
        rows = await MentoringTeamMemberModel.filter(student_id__in=student_ids).values_list(
            "student_id", "team_id"
        )
        return {student_id: team_id for student_id, team_id in rows}

    async def list_by_students(self, student_ids: list[uuid.UUID]) -> list[MentoringTeam]:
        if not student_ids:
            return []
        team_ids = await MentoringTeamMemberModel.filter(student_id__in=student_ids).values_list(
            "team_id", flat=True
        )
        rows = await MentoringTeamModel.filter(id__in=list(set(team_ids))).order_by(
            "cohort_id", "team_number"
        )
        return await self._with_members(rows)

    async def list_memberships(self) -> list[tuple[uuid.UUID, uuid.UUID]]:
        rows = await MentoringTeamMemberModel.all().values_list("team_id", "student_id")
        return [(team_id, student_id) for team_id, student_id in rows]

    async def remove_memberships(self, pairs: list[tuple[uuid.UUID, uuid.UUID]]) -> None:
        if not pairs:
            return
        condition = Q()
        for team_id, student_id in pairs:
            condition |= Q(team_id=team_id, student_id=student_id)
        await MentoringTeamMemberModel.filter(condition).delete()

    async def list_by_ids(self, team_ids: list[uuid.UUID]) -> list[MentoringTeam]:
        if not team_ids:
            return []
        return await self._with_members(await MentoringTeamModel.filter(id__in=team_ids))

    async def list_by_mentor(self, mentor_id: uuid.UUID) -> list[MentoringTeam]:
        rows = await MentoringTeamModel.filter(mentor_id=mentor_id).order_by(
            "cohort_id", "team_number"
        )
        return await self._with_members(rows)

    @staticmethod
    async def _insert_members(team: MentoringTeam, student_ids: list[uuid.UUID]) -> None:
        if not student_ids:
            return
        try:
            await MentoringTeamMemberModel.bulk_create(
                [
                    MentoringTeamMemberModel(
                        id=new_id(),
                        team_id=team.id,
                        student_id=student_id,
                    )
                    for student_id in student_ids
                ]
            )
        except IntegrityError as exc:
            raise ConflictError(
                "이미 다른 팀에 속한 수강생이 있습니다.", code="student_in_other_team"
            ) from exc

    @staticmethod
    async def _with_members(rows: list[MentoringTeamModel]) -> list[MentoringTeam]:
        members: dict[uuid.UUID, list[uuid.UUID]] = {row.id: [] for row in rows}
        if rows:
            for team_id, student_id in (
                await MentoringTeamMemberModel.filter(team_id__in=list(members))
                .order_by("created_at", "id")
                .values_list("team_id", "student_id")
            ):
                members[team_id].append(student_id)
        return [
            MentoringTeam(
                id=row.id,
                cohort_id=row.cohort_id,  # type: ignore[attr-defined]  # FK 컬럼 속성
                mentor_id=row.mentor_id,  # type: ignore[attr-defined]
                team_number=row.team_number,
                name=row.name,
                member_ids=members[row.id],
                created_at=row.created_at,
                updated_at=row.updated_at,
            )
            for row in rows
        ]


class TortoiseBalanceAccountRepository(
    TortoiseRepository[BalanceAccount, MentoringBalanceAccountModel]
):
    model = MentoringBalanceAccountModel
    entity = BalanceAccount
    fields = (
        "student_id",
        "team_id",
        "valid_from",
        "valid_until",
        "total_minutes",
        "held_minutes",
        "used_minutes",
    )

    def to_entity(self, row: MentoringBalanceAccountModel) -> BalanceAccount:
        entity = super().to_entity(row)
        entity.created_at = row.created_at
        entity.updated_at = row.updated_at
        return entity

    def to_values(self, entity: BalanceAccount) -> dict[str, Any]:
        values = super().to_values(entity)
        values["remaining_minutes"] = entity.remaining_minutes
        return values

    async def add(self, entity: BalanceAccount) -> None:
        try:
            await super().add(entity)
        except IntegrityError as exc:
            raise ConflictError(
                "이미 계좌가 있습니다. 다시 시도하세요.", code="balance_account_exists"
            ) from exc

    async def lock_many(self, account_ids: list[uuid.UUID]) -> list[BalanceAccount]:
        if not account_ids:
            return []
        rows = (
            await MentoringBalanceAccountModel.filter(id__in=account_ids)
            .order_by("id")
            .select_for_update()
        )
        return [self.to_entity(row) for row in rows]

    async def find_by_owners(
        self,
        *,
        student_ids: list[uuid.UUID],
        team_ids: list[uuid.UUID],
    ) -> list[BalanceAccount]:
        if not student_ids and not team_ids:
            return []
        rows = await MentoringBalanceAccountModel.filter(
            Q(student_id__in=student_ids) | Q(team_id__in=team_ids)
        ).order_by("id")
        return [self.to_entity(row) for row in rows]

    async def list_student_accounts_with_remaining(self) -> list[BalanceAccount]:
        rows = await MentoringBalanceAccountModel.filter(
            student_id__isnull=False, remaining_minutes__gt=0
        ).order_by("id")
        return [self.to_entity(row) for row in rows]

    async def list_page(
        self,
        cohort_id: uuid.UUID,
        *,
        owner: str | None,
        limit: int,
        offset: int,
    ) -> tuple[list[BalanceAccount], int]:
        condition = Q(student__cohort_id=cohort_id) | Q(team__cohort_id=cohort_id)
        if owner == "STUDENT":
            condition = Q(student__cohort_id=cohort_id)
        elif owner == "TEAM":
            condition = Q(team__cohort_id=cohort_id)
        query = MentoringBalanceAccountModel.filter(condition)
        total = await query.count()
        rows = await query.order_by("id").offset(offset).limit(limit)
        return [self.to_entity(row) for row in rows], total

    async def list_by_cohort(self, cohort_id: uuid.UUID) -> list[BalanceAccount]:
        rows = await MentoringBalanceAccountModel.filter(
            Q(student__cohort_id=cohort_id) | Q(team__cohort_id=cohort_id)
        ).order_by("id")
        return [self.to_entity(row) for row in rows]


class TortoiseBalanceTransactionRepository:
    async def add_many(self, entries: list[BalanceTransaction]) -> None:
        if not entries:
            return
        await MentoringBalanceTransactionModel.bulk_create(
            [
                MentoringBalanceTransactionModel(
                    id=e.id,
                    account_id=e.account_id,
                    request_id=e.request_id,
                    type=e.type,
                    amount=e.amount,
                    after_remaining=e.after_remaining,
                    after_held=e.after_held,
                    reason=e.reason,
                )
                for e in entries
            ]
        )

    async def list_by_account(
        self, account_id: uuid.UUID, *, before: uuid.UUID | None, limit: int
    ) -> list[BalanceTransaction]:
        query = MentoringBalanceTransactionModel.filter(account_id=account_id)
        if before is not None:
            query = query.filter(id__lt=before)
        rows = await query.order_by("-id").limit(limit)
        return [
            BalanceTransaction(
                id=row.id,
                account_id=row.account_id,  # type: ignore[attr-defined]  # FK 컬럼 속성
                request_id=row.request_id,
                type=row.type,
                amount=row.amount,
                after_remaining=row.after_remaining,
                after_held=row.after_held,
                reason=row.reason,
                created_at=row.created_at,
            )
            for row in rows
        ]

    async def amounts_by_requests(
        self, request_ids: list[uuid.UUID]
    ) -> dict[uuid.UUID, list[tuple[MentoringBalanceTransactionType, int]]]:
        """신청 id → 그 신청의 원장 (유형, 분) 목록 (A66 차감 상태)."""
        result: dict[uuid.UUID, list[tuple[MentoringBalanceTransactionType, int]]] = {}
        if not request_ids:
            return result
        rows = await MentoringBalanceTransactionModel.filter(
            request_id__in=request_ids
        ).values_list("request_id", "type", "amount")
        for request_id, type_, amount in rows:
            result.setdefault(request_id, []).append(
                (MentoringBalanceTransactionType(type_), amount)
            )
        return result


class TortoiseMentoringRequestRepository:
    """희망 일시 1~3은 컬럼 desired_at_1~3으로 저장한다."""

    @staticmethod
    def _values(r: MentoringRequest) -> dict[str, Any]:
        desired = [*r.desired_times, None, None][:3]
        return {
            "replaced_request_id": r.replaced_request_id,
            "team_id": r.team_id,
            "requester_id": r.requester_id,
            "mentor_id": r.mentor_id,
            "topic": r.topic,
            "detail": r.detail,
            "desired_at_1": desired[0],
            "desired_at_2": desired[1],
            "desired_at_3": desired[2],
            "duration": r.duration,
            "status": r.status,
            "rejected_at": r.rejected_at,
            "reject_reason": r.reject_reason,
            "canceled_at": r.canceled_at,
            "cancel_reason": r.cancel_reason,
            "canceled_by": r.canceled_by,
        }

    @staticmethod
    def _entity(row: MentoringRequestModel) -> MentoringRequest:
        desired = [t for t in (row.desired_at_1, row.desired_at_2, row.desired_at_3) if t]
        return MentoringRequest(
            id=row.id,
            replaced_request_id=row.replaced_request_id,
            team_id=row.team_id,  # type: ignore[attr-defined]  # FK 컬럼 속성
            requester_id=row.requester_id,  # type: ignore[attr-defined]
            mentor_id=row.mentor_id,  # type: ignore[attr-defined]
            topic=row.topic,
            detail=row.detail,
            desired_times=desired,
            duration=row.duration,
            status=row.status,
            rejected_at=row.rejected_at,
            reject_reason=row.reject_reason,
            canceled_at=row.canceled_at,
            cancel_reason=row.cancel_reason,
            canceled_by=row.canceled_by,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    async def add(self, request: MentoringRequest) -> None:
        await MentoringRequestModel.create(id=request.id, **self._values(request))

    async def save(self, request: MentoringRequest) -> None:
        row = await MentoringRequestModel.get(id=request.id)
        for name, value in self._values(request).items():
            setattr(row, name, value)
        await row.save()

    async def get(self, request_id: uuid.UUID) -> MentoringRequest | None:
        row = await MentoringRequestModel.get_or_none(id=request_id)
        return self._entity(row) if row else None

    async def lock(self, request_id: uuid.UUID) -> MentoringRequest | None:
        row = await MentoringRequestModel.select_for_update().get_or_none(id=request_id)
        return self._entity(row) if row else None

    async def get_many(self, request_ids: list[uuid.UUID]) -> dict[uuid.UUID, MentoringRequest]:
        if not request_ids:
            return {}
        rows = await MentoringRequestModel.filter(id__in=request_ids)
        return {row.id: self._entity(row) for row in rows}

    async def count_pending(
        self, *, requester_id: uuid.UUID | None = None, team_id: uuid.UUID | None = None
    ) -> int:
        query = MentoringRequestModel.filter(status=MentoringRequestStatus.PENDING)
        if team_id is not None:
            return await query.filter(team_id=team_id).count()
        return await query.filter(requester_id=requester_id, team_id__isnull=True).count()

    async def chat_pairs(
        self, *, student_ids: list[uuid.UUID], team_ids: list[uuid.UUID]
    ) -> set[tuple[uuid.UUID, uuid.UUID]]:
        """채팅 자격이 되는 신청 이력 (A74): (멘토, 1:1 수강 등록 또는 팀), 상태 무관."""
        if not student_ids and not team_ids:
            return set()
        rows = (
            await self._participants(student_ids, team_ids)
            .distinct()
            .values("mentor_id", "requester_id", "team_id")
        )
        return {(r["mentor_id"], r["team_id"] or r["requester_id"]) for r in rows}

    async def pending_by_teams(
        self, team_ids: list[uuid.UUID]
    ) -> dict[uuid.UUID, tuple[int, uuid.UUID]]:
        """팀별 승인 대기 신청 수와 가장 먼저 낸 신청의 신청자 (A73)."""
        if not team_ids:
            return {}
        rows = (
            await MentoringRequestModel.filter(
                team_id__in=team_ids, status=MentoringRequestStatus.PENDING
            )
            .order_by("created_at", "id")
            .values("team_id", "requester_id")
        )
        result: dict[uuid.UUID, tuple[int, uuid.UUID]] = {}
        for row in rows:
            count, first = result.get(row["team_id"], (0, row["requester_id"]))
            result[row["team_id"]] = (count + 1, first)
        return result

    async def count_pending_by_requesters(
        self, requester_ids: list[uuid.UUID]
    ) -> dict[uuid.UUID, int]:
        if not requester_ids:
            return {}
        rows = (
            await MentoringRequestModel.filter(
                requester_id__in=requester_ids,
                team_id__isnull=True,
                status=MentoringRequestStatus.PENDING,
            )
            .annotate(n=Count("id"))
            .group_by("requester_id")
            .values("requester_id", "n")
        )
        return {row["requester_id"]: row["n"] for row in rows}

    async def count_pending_by_teams(self, team_ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
        if not team_ids:
            return {}
        rows = (
            await MentoringRequestModel.filter(
                team_id__in=team_ids, status=MentoringRequestStatus.PENDING
            )
            .annotate(n=Count("id"))
            .group_by("team_id")
            .values("team_id", "n")
        )
        return {row["team_id"]: row["n"] for row in rows}

    async def _page(
        self, query: Any, limit: int, offset: int
    ) -> tuple[list[MentoringRequest], int]:
        total = await query.count()
        rows = await query.order_by("-created_at", "-id").offset(offset).limit(limit)
        return [self._entity(row) for row in rows], total

    async def list_for_participants(
        self,
        *,
        student_ids: list[uuid.UUID],
        team_ids: list[uuid.UUID],
        statuses: list[MentoringRequestStatus] | None,
        limit: int,
        offset: int,
    ) -> tuple[list[MentoringRequest], int]:
        if not student_ids and not team_ids:
            return [], 0
        query = self._participants(student_ids, team_ids)
        if statuses:
            query = query.filter(status__in=statuses)
        return await self._page(query, limit, offset)

    @staticmethod
    def _participants(student_ids: list[uuid.UUID], team_ids: list[uuid.UUID]) -> Any:
        return MentoringRequestModel.filter(
            Q(requester_id__in=student_ids, team_id__isnull=True) | Q(team_id__in=team_ids)
        )

    _UPCOMING = (MentoringSessionStatus.SCHEDULED, MentoringSessionStatus.IN_PROGRESS)
    _PAST = (MentoringSessionStatus.COMPLETED, MentoringSessionStatus.NO_SHOW)
    _CLOSED = (MentoringRequestStatus.REJECTED, MentoringRequestStatus.CANCELED)

    def _reservation_sessions(self, participants: Any, statuses: tuple[Any, ...]) -> Any:
        return MentoringSessionModel.filter(
            request_id__in=Subquery(participants.values("id")), status__in=statuses
        )

    async def list_reservations(
        self,
        *,
        student_ids: list[uuid.UUID],
        team_ids: list[uuid.UUID],
        view: ReservationView,
        limit: int,
        offset: int,
    ) -> tuple[list[MentoringRequest], int]:
        if not student_ids and not team_ids:
            return [], 0
        participants = self._participants(student_ids, team_ids)
        if view == "pending":
            return await self._page(
                participants.filter(status=MentoringRequestStatus.PENDING), limit, offset
            )
        if view == "closed":
            return await self._page(participants.filter(status__in=self._CLOSED), limit, offset)
        # 확정된 예약은 세션으로 정렬·자른다 (세션 → 신청 한 방향 관계)
        upcoming = view == "upcoming"
        sessions = self._reservation_sessions(
            participants, self._UPCOMING if upcoming else self._PAST
        )
        total = await sessions.count()
        order = ("starts_at", "id") if upcoming else ("-starts_at", "-id")
        ids = (
            await sessions.order_by(*order)
            .offset(offset)
            .limit(limit)
            .values_list("request_id", flat=True)
        )
        rows = {row.id: row for row in await MentoringRequestModel.filter(id__in=list(ids))}
        return [self._entity(rows[i]) for i in ids if i in rows], total

    async def count_reservations(
        self, *, student_ids: list[uuid.UUID], team_ids: list[uuid.UUID]
    ) -> dict[ReservationView, int]:
        if not student_ids and not team_ids:
            return {"upcoming": 0, "pending": 0, "past": 0, "closed": 0}
        participants = self._participants(student_ids, team_ids)
        return {
            "upcoming": await self._reservation_sessions(participants, self._UPCOMING).count(),
            "pending": await participants.filter(status=MentoringRequestStatus.PENDING).count(),
            "past": await self._reservation_sessions(participants, self._PAST).count(),
            "closed": await participants.filter(status__in=self._CLOSED).count(),
        }

    @staticmethod
    async def _status_counts(query: Any) -> dict[MentoringRequestStatus, int]:
        counts = dict.fromkeys(MentoringRequestStatus, 0)
        rows = await query.annotate(n=Count("id")).group_by("status").values("status", "n")
        for row in rows:
            counts[MentoringRequestStatus(row["status"])] = row["n"]
        return counts

    async def count_statuses_for_participants(
        self, *, student_ids: list[uuid.UUID], team_ids: list[uuid.UUID]
    ) -> dict[MentoringRequestStatus, int]:
        if not student_ids and not team_ids:
            return dict.fromkeys(MentoringRequestStatus, 0)
        return await self._status_counts(self._participants(student_ids, team_ids))

    @staticmethod
    def _mentor_requests(mentor_id: uuid.UUID, cohort_id: uuid.UUID | None) -> Any:
        query = MentoringRequestModel.filter(mentor_id=mentor_id)
        if cohort_id is not None:
            query = query.filter(requester__cohort_id=cohort_id)
        return query

    async def count_statuses_for_mentor(
        self, mentor_id: uuid.UUID, *, cohort_id: uuid.UUID | None = None
    ) -> dict[MentoringRequestStatus, int]:
        return await self._status_counts(self._mentor_requests(mentor_id, cohort_id))

    async def list_for_mentor(
        self,
        mentor_id: uuid.UUID,
        *,
        statuses: list[MentoringRequestStatus] | None,
        limit: int,
        offset: int,
        cohort_id: uuid.UUID | None = None,
    ) -> tuple[list[MentoringRequest], int]:
        query = self._mentor_requests(mentor_id, cohort_id)
        if statuses:
            query = query.filter(status__in=statuses)
        return await self._page(query, limit, offset)

    @staticmethod
    def _cohort_requests(cohort_id: uuid.UUID, query: RequestQuery) -> Any:
        """상태·기록 미제출을 뺀 조건 (건수도 같은 조건을 따른다, A118)."""
        found = MentoringRequestModel.filter(requester__cohort_id=cohort_id)
        if query.mentor_id is not None:
            found = found.filter(mentor_id=query.mentor_id)
        if query.student_id is not None:
            found = found.filter(requester_id=query.student_id, team_id__isnull=True)
        if query.team_id is not None:
            found = found.filter(team_id=query.team_id)
        if query.kind is not None:
            found = found.filter(team_id__isnull=query.kind == "one")
        keyword = (query.q or "").strip()
        if keyword:
            found = found.filter(
                Q(requester__name__icontains=keyword) | Q(topic__icontains=keyword)
            )
        return found

    @staticmethod
    def _unrecorded(found: Any, before: datetime) -> Any:
        """예정 시작이 지났고 기록이 없는(예정·진행 중) 세션의 예약."""
        return found.filter(
            id__in=Subquery(
                MentoringSessionModel.filter(
                    status__in=[
                        MentoringSessionStatus.SCHEDULED,
                        MentoringSessionStatus.IN_PROGRESS,
                    ],
                    starts_at__lt=before,
                ).values("request_id")
            )
        )

    async def list_by_cohort(
        self, cohort_id: uuid.UUID, query: RequestQuery
    ) -> tuple[list[MentoringRequest], int]:
        found = self._cohort_requests(cohort_id, query)
        if query.statuses:
            found = found.filter(status__in=query.statuses)
        if query.unrecorded_before is not None:
            found = self._unrecorded(found, query.unrecorded_before)
        return await self._page(found, query.limit, query.offset)

    async def count_by_cohort(
        self, cohort_id: uuid.UUID, query: RequestQuery, *, unrecorded_before: datetime
    ) -> tuple[dict[MentoringRequestStatus, int], int]:
        found = self._cohort_requests(cohort_id, query)
        counts = await self._status_counts(found)
        unrecorded = await self._unrecorded(found, unrecorded_before).count()
        return counts, unrecorded

    async def list_pending(
        self,
        *,
        mentor_id: uuid.UUID | None = None,
        cohort_id: uuid.UUID | None = None,
        team_ids: list[uuid.UUID] | None = None,
        requester_ids: list[uuid.UUID] | None = None,
        solo: bool | None = None,
    ) -> list[MentoringRequest]:
        query = MentoringRequestModel.filter(status=MentoringRequestStatus.PENDING)
        if mentor_id is not None:
            query = query.filter(mentor_id=mentor_id)
        if cohort_id is not None:
            query = query.filter(requester__cohort_id=cohort_id)
        if team_ids is not None:
            query = query.filter(team_id__in=team_ids)
        if requester_ids is not None:
            query = query.filter(requester_id__in=requester_ids)
        if solo is not None:
            query = query.filter(team_id__isnull=solo)
        return [self._entity(row) for row in await query.order_by("id")]

    async def list_stale(self, now: datetime) -> list[MentoringRequest]:
        rows = await MentoringRequestModel.filter(
            Q(status=MentoringRequestStatus.PENDING, desired_at_1__lte=now)
            & (Q(desired_at_2__isnull=True) | Q(desired_at_2__lte=now))
            & (Q(desired_at_3__isnull=True) | Q(desired_at_3__lte=now))
        ).order_by("id")
        return [self._entity(row) for row in rows]


SESSION_EXCLUDE = "excl_session_mentor_overlap"
_SESSION_FIELDS = (
    "status",
    "starts_at",
    "ends_at",
    "title",
    "topic",
    "body",
    "record_duration_minutes",
    "uncharged_overtime_minutes",
    "recorded_at",
    "google_space_name",
    "google_meet_url",
    "google_conference_record_name",
    "actual_started_at",
    "actual_ended_at",
    "recording_status",
    "recording_started_at",
    "recording_ended_at",
)


def _participants(student_ids: list[uuid.UUID], team_ids: list[uuid.UUID]) -> Q:
    """1:1은 신청 수강생, 팀은 신청의 팀으로 고른다 (팀 신청의 신청자는 팀원 한 명뿐이다)."""
    return Q(request__requester_id__in=student_ids, request__team_id__isnull=True) | Q(
        request__team_id__in=team_ids
    )


class TortoiseMentoringSessionRepository:
    @staticmethod
    def _entity(row: MentoringSessionModel) -> MentoringSession:
        values = {name: getattr(row, name) for name in _SESSION_FIELDS}
        return MentoringSession(
            id=row.id,
            mentor_id=row.mentor_id,  # type: ignore[attr-defined]  # FK 컬럼 속성
            request_id=row.request_id,  # type: ignore[attr-defined]
            created_at=row.created_at,
            updated_at=row.updated_at,
            **values,
        )

    async def add(self, session: MentoringSession) -> None:
        values = {name: getattr(session, name) for name in _SESSION_FIELDS}
        try:
            await MentoringSessionModel.create(
                id=session.id,
                mentor_id=session.mentor_id,
                request_id=session.request_id,
                **values,
            )
        except IntegrityError as exc:
            if SESSION_EXCLUDE not in str(exc):
                raise
            raise ConflictError(
                "멘토의 다른 멘토링 일정과 겹칩니다.", code="mentor_schedule_conflict"
            ) from exc

    async def get(self, session_id: uuid.UUID) -> MentoringSession | None:
        row = await MentoringSessionModel.get_or_none(id=session_id)
        return self._entity(row) if row else None

    async def get_many(self, session_ids: list[uuid.UUID]) -> dict[uuid.UUID, MentoringSession]:
        if not session_ids:
            return {}
        rows = await MentoringSessionModel.filter(id__in=session_ids)
        return {row.id: self._entity(row) for row in rows}

    async def save(self, session: MentoringSession) -> None:
        values = {name: getattr(session, name) for name in _SESSION_FIELDS}
        await MentoringSessionModel.filter(id=session.id).update(**values)

    async def lock(self, session_id: uuid.UUID) -> MentoringSession | None:
        row = await MentoringSessionModel.select_for_update().get_or_none(id=session_id)
        return self._entity(row) if row else None

    async def get_by_space(self, space_name: str) -> MentoringSession | None:
        row = await MentoringSessionModel.get_or_none(google_space_name=space_name)
        return self._entity(row) if row else None

    async def list_needing_space(self, after: datetime) -> list[MentoringSession]:
        rows = await MentoringSessionModel.filter(
            status=MentoringSessionStatus.SCHEDULED,
            starts_at__gt=after,
            google_space_name__isnull=True,
        ).order_by("starts_at", "id")
        return [self._entity(row) for row in rows]

    async def list_recent_with_space(
        self, since: datetime, until: datetime
    ) -> list[MentoringSession]:
        rows = (
            await self._active()
            .filter(google_space_name__isnull=False, ends_at__gte=since, ends_at__lte=until)
            .order_by("ends_at", "id")
        )
        return [self._entity(row) for row in rows]

    async def list_needing_close(self) -> list[MentoringSession]:
        rows = await MentoringSessionModel.filter(
            status=MentoringSessionStatus.CANCELED, google_meet_url__isnull=False
        ).order_by("id")
        return [self._entity(row) for row in rows]

    async def get_by_request(self, request_id: uuid.UUID) -> MentoringSession | None:
        row = await MentoringSessionModel.get_or_none(request_id=request_id)
        return self._entity(row) if row else None

    async def map_by_requests(
        self, request_ids: list[uuid.UUID]
    ) -> dict[uuid.UUID, MentoringSession]:
        """신청 id → 세션 (A66 확정 세션)."""
        if not request_ids:
            return {}
        rows = await MentoringSessionModel.filter(request_id__in=request_ids)
        return {s.request_id: s for s in (self._entity(r) for r in rows)}

    async def lock_by_request(self, request_id: uuid.UUID) -> MentoringSession | None:
        row = await MentoringSessionModel.select_for_update().get_or_none(request_id=request_id)
        return self._entity(row) if row else None

    async def busy(
        self,
        mentor_id: uuid.UUID,
        start: datetime,
        end: datetime,
        *,
        exclude_request_id: uuid.UUID | None = None,
    ) -> list[Interval]:
        query = self._active().filter(mentor_id=mentor_id, starts_at__lt=end, ends_at__gt=start)
        if exclude_request_id is not None:
            query = query.exclude(request_id=exclude_request_id)
        rows = await query.order_by("starts_at").values_list("starts_at", "ends_at")
        return [Interval(s.astimezone(UTC), e.astimezone(UTC)) for s, e in rows]

    @staticmethod
    def _active() -> Any:
        return MentoringSessionModel.exclude(status=MentoringSessionStatus.CANCELED)

    async def list_upcoming(
        self,
        after: datetime,
        *,
        mentor_id: uuid.UUID | None = None,
        solo: bool | None = None,
    ) -> list[MentoringSession]:
        query = MentoringSessionModel.filter(
            status=MentoringSessionStatus.SCHEDULED, starts_at__gt=after
        )
        if mentor_id is not None:
            query = query.filter(mentor_id=mentor_id)
        if solo is not None:
            query = query.filter(request__team_id__isnull=solo)
        return [self._entity(row) for row in await query.order_by("starts_at", "id")]

    async def count_for_pair(
        self, mentor_id: uuid.UUID, *, requester_id: uuid.UUID | None, team_id: uuid.UUID | None
    ) -> int:
        query = self._active().filter(mentor_id=mentor_id)
        if team_id is not None:
            return int(await query.filter(request__team_id=team_id).count())
        return int(
            await query.filter(
                request__requester_id=requester_id, request__team_id__isnull=True
            ).count()
        )

    async def has_participant_overlap(
        self,
        *,
        student_ids: list[uuid.UUID],
        team_ids: list[uuid.UUID],
        starts_at: datetime,
        ends_at: datetime,
    ) -> bool:
        if not student_ids and not team_ids:
            return False
        return bool(
            await self._active()
            .filter(
                _participants(student_ids, team_ids), starts_at__lt=ends_at, ends_at__gt=starts_at
            )
            .exists()
        )

    @staticmethod
    def _view(query: Any, view: SessionView, now: datetime | None) -> Any:
        """탭 조건 (A77)."""
        if view is SessionView.PAST:
            return query.filter(status__in=list(CLOSED_STATUSES))
        if now is None:
            raise ValueError("view에는 now가 필요합니다.")
        query = query.filter(status__in=list(OPEN_STATUSES))
        if view is SessionView.UPCOMING:
            return query.filter(ends_at__gt=now)
        return query.filter(starts_at__lte=now)

    async def _page(self, query: Any, q: SessionQuery) -> tuple[list[MentoringSession], int]:
        if q.view is not None:
            query = self._view(query, q.view, q.now)
        if q.cohort_id is not None:
            query = query.filter(request__requester__cohort_id=q.cohort_id)
        if q.status is not None:
            query = query.filter(status=q.status)
        if q.statuses:
            query = query.filter(status__in=list(q.statuses))
        if q.starts_from is not None:
            query = query.filter(starts_at__gte=q.starts_from)
        if q.starts_before is not None:
            query = query.filter(starts_at__lt=q.starts_before)
        total = await query.count()
        order = ("starts_at", "id") if q.ascending else ("-starts_at", "-id")
        rows = await query.order_by(*order).offset(q.offset).limit(q.limit)
        return [self._entity(row) for row in rows], total

    async def list_for_participants(
        self, *, student_ids: list[uuid.UUID], team_ids: list[uuid.UUID], query: SessionQuery
    ) -> tuple[list[MentoringSession], int]:
        if not student_ids and not team_ids:
            return [], 0
        return await self._page(
            MentoringSessionModel.filter(_participants(student_ids, team_ids)), query
        )

    async def list_for_mentor(
        self, mentor_id: uuid.UUID, query: SessionQuery
    ) -> tuple[list[MentoringSession], int]:
        return await self._page(MentoringSessionModel.filter(mentor_id=mentor_id), query)

    @staticmethod
    async def _status_counts(query: Any) -> dict[MentoringSessionStatus, int]:
        counts = dict.fromkeys(MentoringSessionStatus, 0)
        rows = await query.annotate(n=Count("id")).group_by("status").values("status", "n")
        for row in rows:
            counts[MentoringSessionStatus(row["status"])] = row["n"]
        return counts

    async def team_activity(self, team_ids: list[uuid.UUID]) -> dict[uuid.UUID, TeamActivity]:
        """팀별 완료 세션 수·기록 시간 합과 예정(진행 중 포함) 세션 수·가장 이른 시작 (A73)."""
        if not team_ids:
            return {}
        done = (
            await MentoringSessionModel.filter(
                request__team_id__in=team_ids, status=MentoringSessionStatus.COMPLETED
            )
            .annotate(n=Count("id"), minutes=Sum("record_duration_minutes"))
            .group_by("request__team_id")
            .values("request__team_id", "n", "minutes")
        )
        upcoming = (
            await MentoringSessionModel.filter(
                request__team_id__in=team_ids,
                status__in=[MentoringSessionStatus.SCHEDULED, MentoringSessionStatus.IN_PROGRESS],
            )
            .annotate(n=Count("id"), first=Min("starts_at"))
            .group_by("request__team_id")
            .values("request__team_id", "n", "first")
        )
        result: dict[uuid.UUID, TeamActivity] = {}
        for row in done:
            result[row["request__team_id"]] = TeamActivity(
                completed_sessions=row["n"], completed_minutes=int(row["minutes"] or 0)
            )
        for row in upcoming:
            base = result.get(row["request__team_id"], TeamActivity())
            result[row["request__team_id"]] = TeamActivity(
                completed_sessions=base.completed_sessions,
                completed_minutes=base.completed_minutes,
                upcoming_sessions=row["n"],
                next_session_at=row["first"],
            )
        return result

    async def count_statuses_for_participants(
        self, *, student_ids: list[uuid.UUID], team_ids: list[uuid.UUID]
    ) -> dict[MentoringSessionStatus, int]:
        if not student_ids and not team_ids:
            return dict.fromkeys(MentoringSessionStatus, 0)
        return await self._status_counts(
            MentoringSessionModel.filter(_participants(student_ids, team_ids))
        )

    @staticmethod
    def _mentor_sessions(mentor_id: uuid.UUID, cohort_id: uuid.UUID | None) -> Any:
        query = MentoringSessionModel.filter(mentor_id=mentor_id)
        if cohort_id is not None:
            query = query.filter(request__requester__cohort_id=cohort_id)
        return query

    async def count_statuses_for_mentor(
        self, mentor_id: uuid.UUID, *, cohort_id: uuid.UUID | None = None
    ) -> dict[MentoringSessionStatus, int]:
        return await self._status_counts(self._mentor_sessions(mentor_id, cohort_id))

    async def count_views_for_mentor(
        self, mentor_id: uuid.UUID, *, now: datetime, cohort_id: uuid.UUID | None = None
    ) -> dict[str, int]:
        result = {"all": await self._mentor_sessions(mentor_id, cohort_id).count()}
        for view in SessionView:
            base = self._mentor_sessions(mentor_id, cohort_id)
            result[view.value] = await self._view(base, view, now).count()
        return result

    async def count_by_requesters(
        self, requester_ids: list[uuid.UUID]
    ) -> dict[uuid.UUID, dict[MentoringSessionStatus, int]]:
        if not requester_ids:
            return {}
        rows = (
            await MentoringSessionModel.filter(
                request__requester_id__in=requester_ids, request__team_id__isnull=True
            )
            .annotate(n=Count("id"))
            .group_by("request__requester_id", "status")
            .values("request__requester_id", "status", "n")
        )
        result: dict[uuid.UUID, dict[MentoringSessionStatus, int]] = {}
        for row in rows:
            by_status = result.setdefault(row["request__requester_id"], {})
            by_status[MentoringSessionStatus(row["status"])] = row["n"]
        return result

    async def count_by_teams(
        self, team_ids: list[uuid.UUID]
    ) -> dict[uuid.UUID, dict[MentoringSessionStatus, int]]:
        if not team_ids:
            return {}
        rows = (
            await MentoringSessionModel.filter(request__team_id__in=team_ids)
            .annotate(n=Count("id"))
            .group_by("request__team_id", "status")
            .values("request__team_id", "status", "n")
        )
        result: dict[uuid.UUID, dict[MentoringSessionStatus, int]] = {}
        for row in rows:
            by_status = result.setdefault(row["request__team_id"], {})
            by_status[MentoringSessionStatus(row["status"])] = row["n"]
        return result

    async def list_by_cohort(
        self,
        cohort_id: uuid.UUID,
        *,
        mentor_id: uuid.UUID | None,
        query: SessionQuery,
        student_id: uuid.UUID | None = None,
        team_id: uuid.UUID | None = None,
    ) -> tuple[list[MentoringSession], int]:
        base = MentoringSessionModel.filter(request__requester__cohort_id=cohort_id)
        if mentor_id is not None:
            base = base.filter(mentor_id=mentor_id)
        if student_id is not None:
            base = base.filter(request__requester_id=student_id, request__team_id__isnull=True)
        if team_id is not None:
            base = base.filter(request__team_id=team_id)
        return await self._page(base, query)

    async def list_started_between(
        self, cohort_id: uuid.UUID, *, since: datetime, before: datetime
    ) -> list[MentoringSession]:
        rows = await MentoringSessionModel.filter(
            request__requester__cohort_id=cohort_id, starts_at__gte=since, starts_at__lt=before
        ).order_by("starts_at", "id")
        return [self._entity(row) for row in rows]

    async def count_active_by_mentor(self, cohort_id: uuid.UUID) -> dict[uuid.UUID, int]:
        rows = (
            await MentoringSessionModel.filter(request__requester__cohort_id=cohort_id)
            .exclude(status=MentoringSessionStatus.CANCELED)
            .annotate(count=Count("id"))
            .group_by("mentor_id")
            .values("mentor_id", "count")
        )
        return {cast("uuid.UUID", r["mentor_id"]): int(r["count"]) for r in rows}

    async def list_with_failed_artifacts(
        self, cohort_id: uuid.UUID, *, limit: int
    ) -> tuple[list[MentoringSession], int]:
        failed = MentoringArtifactModel.filter(status=MentoringArtifactStatus.FAILED).values(
            "session_id"
        )
        query = MentoringSessionModel.filter(
            request__requester__cohort_id=cohort_id, id__in=Subquery(failed)
        )
        total = await query.count()
        rows = await query.order_by("-starts_at", "id").limit(limit)
        return [self._entity(row) for row in rows], total

    async def list_settleable(
        self, cohort_id: uuid.UUID, *, since: datetime, before: datetime
    ) -> list[MentoringSession]:
        rows = await MentoringSessionModel.filter(
            request__requester__cohort_id=cohort_id,
            status__in=[MentoringSessionStatus.COMPLETED, MentoringSessionStatus.NO_SHOW],
            recorded_at__isnull=False,
            starts_at__gte=since,
            starts_at__lt=before,
        ).order_by("starts_at", "id")
        return [self._entity(row) for row in rows]

    async def unsettled_starts(
        self, cohort_ids: list[uuid.UUID], *, before: datetime
    ) -> list[tuple[uuid.UUID, datetime]]:
        if not cohort_ids:
            return []
        rows = (
            await MentoringSessionModel.filter(
                request__requester__cohort_id__in=cohort_ids,
                status__in=[MentoringSessionStatus.COMPLETED, MentoringSessionStatus.NO_SHOW],
                recorded_at__isnull=False,
                starts_at__lt=before,
            )
            .exclude(id__in=Subquery(MentoringSettlementItemModel.all().values("session_id")))
            .values_list("request__requester__cohort_id", "starts_at")
        )
        return [(cast("uuid.UUID", c), cast("datetime", at)) for c, at in rows]

    async def list_unrecorded(
        self,
        cohort_id: uuid.UUID,
        *,
        before: datetime,
        limit: int,
        offset: int,
        mentor_id: uuid.UUID | None = None,
        since: datetime | None = None,
    ) -> tuple[list[MentoringSession], int]:
        query = MentoringSessionModel.filter(
            request__requester__cohort_id=cohort_id,
            status__in=[MentoringSessionStatus.SCHEDULED, MentoringSessionStatus.IN_PROGRESS],
            starts_at__lt=before,
        )
        if since is not None:
            query = query.filter(starts_at__gte=since)
        if mentor_id is not None:
            query = query.filter(mentor_id=mentor_id)
        total = await query.count()
        rows = await query.order_by("starts_at", "id").offset(offset).limit(limit)
        return [self._entity(row) for row in rows], total


class TortoiseMentoringSessionNoteRepository:
    @staticmethod
    def _entity(row: MentoringSessionNoteModel) -> MentoringSessionNote:
        return MentoringSessionNote(
            id=row.id,
            session_id=row.session_id,  # type: ignore[attr-defined]  # FK 컬럼 속성
            body=row.body,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    async def get_by_session(self, session_id: uuid.UUID) -> MentoringSessionNote | None:
        row = await MentoringSessionNoteModel.get_or_none(session_id=session_id)
        return self._entity(row) if row else None

    async def add(self, note: MentoringSessionNote) -> None:
        await MentoringSessionNoteModel.create(
            id=note.id, session_id=note.session_id, body=note.body
        )

    async def save(self, note: MentoringSessionNote) -> None:
        row = await MentoringSessionNoteModel.get(id=note.id)
        row.body = note.body
        await row.save()


_ARTIFACT_FIELDS = (
    "drive_file_id",
    "artifact_type",
    "file_name",
    "mime_type",
    "file_size",
    "status",
    "conference_record",
    "started_at",
    "ended_at",
)


class TortoiseMentoringArtifactRepository:
    @staticmethod
    def _entity(row: MentoringArtifactModel) -> MentoringArtifact:
        return MentoringArtifact(
            id=row.id,
            session_id=row.session_id,  # type: ignore[attr-defined]  # FK 컬럼 속성
            created_at=row.created_at,
            updated_at=row.updated_at,
            **{name: getattr(row, name) for name in _ARTIFACT_FIELDS},
        )

    async def add_if_absent(self, artifact: MentoringArtifact) -> bool:
        exists = await MentoringArtifactModel.filter(
            session_id=artifact.session_id, drive_file_id=artifact.drive_file_id
        ).exists()
        if exists:
            return False
        try:
            await MentoringArtifactModel.create(
                id=artifact.id,
                session_id=artifact.session_id,
                **{name: getattr(artifact, name) for name in _ARTIFACT_FIELDS},
            )
        except IntegrityError:  # 동시에 같은 파일을 넣었다
            return False
        return True

    async def get(self, artifact_id: uuid.UUID) -> MentoringArtifact | None:
        row = await MentoringArtifactModel.get_or_none(id=artifact_id)
        return self._entity(row) if row else None

    async def save(self, artifact: MentoringArtifact) -> None:
        await MentoringArtifactModel.filter(id=artifact.id).update(
            **{name: getattr(artifact, name) for name in _ARTIFACT_FIELDS}
        )

    async def list_by_session(self, session_id: uuid.UUID) -> list[MentoringArtifact]:
        rows = await MentoringArtifactModel.filter(session_id=session_id).order_by(
            "created_at", "id"
        )
        return [self._entity(row) for row in rows]

    async def list_pending(self) -> list[MentoringArtifact]:
        rows = await MentoringArtifactModel.filter(status=MentoringArtifactStatus.PENDING).order_by(
            "id"
        )
        return [self._entity(row) for row in rows]


class TortoiseTranscriptEntryRepository:
    async def add_many(self, entries: list[TranscriptEntry]) -> None:
        if not entries:
            return
        await MentoringTranscriptEntryModel.bulk_create(
            [
                MentoringTranscriptEntryModel(
                    id=e.id,
                    artifact_id=e.artifact_id,
                    sequence=e.sequence,
                    speaker_name=e.speaker_name,
                    meet_name=e.meet_name,
                    text=e.text,
                    started_at=e.started_at,
                    ended_at=e.ended_at,
                )
                for e in entries
            ]
        )

    async def artifacts_with_entries(self, artifact_ids: list[uuid.UUID]) -> set[uuid.UUID]:
        if not artifact_ids:
            return set()
        rows = (
            await MentoringTranscriptEntryModel.filter(artifact_id__in=artifact_ids)
            .distinct()
            .values_list("artifact_id", flat=True)
        )
        return {uuid.UUID(str(r)) for r in rows}

    async def list_by_artifact(self, artifact_id: uuid.UUID) -> list[TranscriptEntry]:
        rows = await MentoringTranscriptEntryModel.filter(artifact_id=artifact_id).order_by(
            "sequence"
        )
        return [
            TranscriptEntry(
                id=row.id,
                artifact_id=artifact_id,
                sequence=row.sequence,
                speaker_name=row.speaker_name,
                meet_name=row.meet_name,
                text=row.text,
                started_at=row.started_at,
                ended_at=row.ended_at,
            )
            for row in rows
        ]


_ITEM_FIELDS = (
    "item_type",
    "settlement_policy",
    "billable_minutes",
    "pay_unit",
    "pay_rate",
    "amount",
)


class TortoiseMentoringSettlementRepository:
    @staticmethod
    def _entity(
        row: MentoringSettlementModel, items: list[MentoringSettlementItemModel] | None = None
    ) -> MentoringSettlement:
        return MentoringSettlement(
            id=row.id,
            mentor_id=row.mentor_id,  # type: ignore[attr-defined]  # FK 컬럼 속성
            cohort_id=row.cohort_id,  # type: ignore[attr-defined]
            settlement_month=row.settlement_month,
            status=row.status,
            closed_at=row.closed_at,
            created_at=row.created_at,
            updated_at=row.updated_at,
            # 목록은 명세를 불러오지 않으므로 저장된 합계를 쓴다 (마감 정산은 스냅샷)
            stored_totals=SettlementTotals(
                session_count=row.session_count,
                total_minutes=row.total_minutes,
                total_amount=row.total_amount,
            ),
            items=[
                SettlementItem(
                    id=i.id,
                    session_id=i.session_id,  # type: ignore[attr-defined]
                    cohort_id=i.cohort_id,  # type: ignore[attr-defined]
                    created_at=i.created_at,
                    **{name: getattr(i, name) for name in _ITEM_FIELDS},
                )
                for i in (items or [])
            ],
        )

    async def _with_items(self, row: MentoringSettlementModel) -> MentoringSettlement:
        items = await MentoringSettlementItemModel.filter(settlement_id=row.id).order_by(
            "created_at", "id"
        )
        return self._entity(row, items)

    async def get(self, settlement_id: uuid.UUID) -> MentoringSettlement | None:
        row = await MentoringSettlementModel.get_or_none(id=settlement_id)
        return await self._with_items(row) if row else None

    async def get_by_key(
        self, mentor_id: uuid.UUID, cohort_id: uuid.UUID, month: date
    ) -> MentoringSettlement | None:
        row = await MentoringSettlementModel.get_or_none(
            mentor_id=mentor_id, cohort_id=cohort_id, settlement_month=month
        )
        return await self._with_items(row) if row else None

    async def save(self, settlement: MentoringSettlement) -> None:
        values: dict[str, Any] = {
            "status": settlement.status,
            "session_count": settlement.session_count,
            "total_minutes": settlement.total_minutes,
            "total_amount": settlement.total_amount,
            "closed_at": settlement.closed_at,
        }
        exists = await MentoringSettlementModel.filter(id=settlement.id).exists()
        if exists:
            await MentoringSettlementModel.filter(id=settlement.id).update(**values)
        else:
            await MentoringSettlementModel.create(
                id=settlement.id,
                mentor_id=settlement.mentor_id,
                cohort_id=settlement.cohort_id,
                settlement_month=settlement.settlement_month,
                **values,
            )
        await MentoringSettlementItemModel.filter(settlement_id=settlement.id).delete()
        if settlement.items:
            await MentoringSettlementItemModel.bulk_create(
                [
                    MentoringSettlementItemModel(
                        id=item.id,
                        settlement_id=settlement.id,
                        session_id=item.session_id,
                        cohort_id=item.cohort_id,
                        **{name: getattr(item, name) for name in _ITEM_FIELDS},
                    )
                    for item in settlement.items
                ]
            )

    async def list_by_cohort(
        self, cohort_id: uuid.UUID, *, month: date | None, with_items: bool = False
    ) -> list[MentoringSettlement]:
        query = MentoringSettlementModel.filter(cohort_id=cohort_id)
        if month is not None:
            query = query.filter(settlement_month=month)
        rows = await query.order_by("-settlement_month", "id")
        if not with_items or not rows:
            return [self._entity(row) for row in rows]
        items: dict[uuid.UUID, list[MentoringSettlementItemModel]] = {row.id: [] for row in rows}
        for item in await MentoringSettlementItemModel.filter(
            settlement_id__in=list(items)
        ).order_by("created_at", "id"):
            items[item.settlement_id].append(item)  # type: ignore[attr-defined]  # FK 컬럼 속성
        return [self._entity(row, items[row.id]) for row in rows]

    async def list_closed_by_mentor(self, mentor_id: uuid.UUID) -> list[MentoringSettlement]:
        rows = await MentoringSettlementModel.filter(
            mentor_id=mentor_id, status=MentoringSettlementStatus.CLOSED
        ).order_by("-settlement_month", "id")
        return [self._entity(row) for row in rows]

    async def settled_session_ids(
        self, session_ids: list[uuid.UUID], *, exclude_settlement_id: uuid.UUID | None
    ) -> set[uuid.UUID]:
        if not session_ids:
            return set()
        query = MentoringSettlementItemModel.filter(session_id__in=session_ids)
        if exclude_settlement_id is not None:
            query = query.exclude(settlement_id=exclude_settlement_id)
        rows = await query.values_list("session_id", flat=True)
        return {cast("uuid.UUID", value) for value in rows}

    async def count_open_by_month(
        self, cohort_ids: list[uuid.UUID], *, before: date
    ) -> dict[tuple[uuid.UUID, date], int]:
        if not cohort_ids:
            return {}
        rows = (
            await MentoringSettlementModel.filter(
                cohort_id__in=cohort_ids,
                status=MentoringSettlementStatus.DRAFT,
                settlement_month__lt=before,
            )
            .annotate(n=Count("id"))
            .group_by("cohort_id", "settlement_month")
            .values_list("cohort_id", "settlement_month", "n")
        )
        return {(cast("uuid.UUID", c), cast("date", m)): int(n) for c, m, n in rows}
