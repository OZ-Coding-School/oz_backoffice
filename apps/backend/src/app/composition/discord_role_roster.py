"""역할부여 명단 (decisions G21·G22, 계획 DB-11).

- 베이스캠프: 과정 CRM 모집 Base '최종선발' 테이블 (원본 규칙 그대로, 토큰은 `AIRTABLE_TOKEN`).
- 과정-기수: 우리 수강생 명단(`students`). 원본 KDT 시트의 제외 상태에 대응하는 수강·HRD 상태,
  다른 기수로 옮긴 등록, Airtable에서 지워진 행은 뺀다.
- 수료생 서버: 수료 계열 등록(수강 상태 수료 또는 HRD 수료·80% 수료·수료 후 취업),
  조기취업(어느 상태든)과 지워진 행 제외 (G22).
"""

import uuid
from collections.abc import Callable
from typing import Any

from tortoise.expressions import Q

from app.contexts.academy.domain.enums import EnrollmentStatus, StudentStatus
from app.contexts.academy.infrastructure.models import StudentModel
from app.contexts.discord.domain.alumni_roles import GraduateRow
from app.contexts.discord.domain.role_automation import RosterUnavailableError
from app.integrations.airtable.client import (
    AirtableClient,
    AirtableError,
    field_ref,
    quote_formula_value,
)

SELECTION_TABLE = "최종선발"
SELECTION_NAME_FIELD = "이름"
SELECTION_COHORT_FIELD = "기수"
SELECTION_STATUS_FIELD = "현재상태"
SELECTION_DISCORD_FIELD = "디코"
SELECTION_INVALID_STATUSES = ("미달", "부적합", "중복 or 더미", "특이사항", "합격통보전")

EXCLUDED_ENROLLMENT = (EnrollmentStatus.DROPPED, EnrollmentStatus.TRANSFERRED)
EXCLUDED_HRD = (
    StudentStatus.WITHDRAWAL,
    StudentStatus.DROPPED_OUT,
    StudentStatus.LEAVE,
    StudentStatus.EXPELLED,
)

COMPLETED_HRD = (
    StudentStatus.COMPLETED,
    StudentStatus.COMPLETED_80_PERCENT,
    StudentStatus.COMPLETED_AND_EMPLOYED,
)


def _first(value: Any) -> Any:
    """lookup·formula 필드는 목록으로 오므로 첫 값을 꺼낸다."""
    if isinstance(value, list):
        return value[0] if value else None
    return value


def selection_formula(cohort_number: int) -> str:
    excluded = ", ".join(
        f"{field_ref(SELECTION_STATUS_FIELD)}={quote_formula_value(v)}"
        for v in SELECTION_INVALID_STATUSES
    )
    return f"AND({field_ref(SELECTION_COHORT_FIELD)}={cohort_number}, NOT(OR({excluded})))"


class DiscordRoleRoster:
    def __init__(
        self, *, token: str, client: Callable[[str], AirtableClient] | None = None
    ) -> None:
        """client: Base ID → Airtable 클라이언트 (테스트가 바꾼다)."""
        self._client = client or (lambda base_id: AirtableClient(token=token, base_id=base_id))

    async def basecamp_students(self, crm_base_id: str, cohort_number: int) -> dict[str, list[str]]:
        try:
            records = await self._client(crm_base_id).list_records(
                SELECTION_TABLE,
                formula=selection_formula(cohort_number),
                fields=[SELECTION_NAME_FIELD, SELECTION_COHORT_FIELD, SELECTION_DISCORD_FIELD],
            )
        except AirtableError as e:
            raise RosterUnavailableError(e.message) from e
        students: dict[str, list[str]] = {}
        for record in records:
            name = _first(record.fields.get(SELECTION_NAME_FIELD))
            if not name:
                continue
            ids = students.setdefault(str(name).strip(), [])
            if not record.fields.get(SELECTION_DISCORD_FIELD):  # 이미 체크된 레코드는 그대로
                ids.append(record.id)
        return students

    async def mark_discord_joined(self, crm_base_id: str, record_ids: list[str]) -> None:
        await self._client(crm_base_id).update_records(
            SELECTION_TABLE, [(rid, {SELECTION_DISCORD_FIELD: True}) for rid in record_ids]
        )

    async def course_students(self, cohort_id: uuid.UUID) -> dict[str, list[str]]:
        names = (
            await StudentModel.filter(cohort_id=cohort_id, is_removed_in_source=False)
            .exclude(status__in=EXCLUDED_ENROLLMENT)
            .exclude(hrd_net_status__in=EXCLUDED_HRD)
            .values_list("name", flat=True)
        )
        return {str(name).strip(): [] for name in names if name}


class DiscordGraduateRoster:
    async def graduates(self) -> list[GraduateRow]:
        rows = (
            await StudentModel.filter(
                Q(status=EnrollmentStatus.COMPLETED) | Q(hrd_net_status__in=COMPLETED_HRD),
                is_removed_in_source=False,
            )
            .exclude(status=EnrollmentStatus.EARLY_EMPLOYED)
            .exclude(hrd_net_status=StudentStatus.EARLY_EMPLOYED)
            .values("name", "cohort__cohort_number", "cohort__end_date", "cohort__bootcamp__code")
        )
        return [
            GraduateRow(
                course_code=str(row["cohort__bootcamp__code"] or ""),
                cohort_number=int(row["cohort__cohort_number"]),
                name=str(row["name"] or ""),
                cohort_end=row["cohort__end_date"],
            )
            for row in rows
        ]
