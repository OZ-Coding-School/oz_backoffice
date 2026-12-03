"""메시지 템플릿 (decisions G12, 원본 08 문서): 전체·과정·기수 범위, 만든 뒤 범위를 바꾸지 않는다.

메시지 작업은 등록할 때 본문·변수 선언·범위를 복사해 쓰므로
템플릿을 고치거나 지워도 작업은 그대로다.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any, Protocol

from app.contexts.discord.domain.enums import MessageTemplateCategory
from app.contexts.discord.domain.message_variables import (
    UserVariable,
    VariableInput,
    VariableType,
)
from app.shared.ids import new_id


class TemplateScope(StrEnum):
    ALL = "ALL"  # 전체
    BOOTCAMP = "BOOTCAMP"  # 과정
    COHORT = "COHORT"  # 기수


@dataclass(kw_only=True, eq=False)
class MessageTemplate:
    id: uuid.UUID = field(default_factory=new_id)
    bootcamp_id: uuid.UUID | None = None
    cohort_id: uuid.UUID | None = None
    name: str
    description: str | None = None
    category: MessageTemplateCategory = MessageTemplateCategory.ETC
    body: str
    variables: list[UserVariable] = field(default_factory=list)
    created_at: datetime | None = None
    updated_at: datetime | None = None

    @property
    def scope(self) -> TemplateScope:
        if self.cohort_id is not None:
            return TemplateScope.COHORT
        return TemplateScope.BOOTCAMP if self.bootcamp_id is not None else TemplateScope.ALL


def variables_to_json(variables: Sequence[UserVariable]) -> list[dict[str, Any]]:
    return [
        {
            "name": v.name,
            "type": v.type.value,
            "input": v.input.value,
            "default": v.default,
            "options": list(v.options),
            "description": v.description,
        }
        for v in variables
    ]


def variables_from_json(rows: Sequence[dict[str, Any]] | None) -> list[UserVariable]:
    return [
        UserVariable(
            name=str(row["name"]),
            type=VariableType(row.get("type", VariableType.TEXT)),
            input=VariableInput(row.get("input", VariableInput.TASK)),
            default=row.get("default"),
            options=tuple(row.get("options") or ()),
            description=row.get("description"),
        )
        for row in rows or []
    ]


@dataclass(frozen=True, slots=True)
class TemplateVisibility:
    """볼 수 있는 템플릿: 전체 + 과정 템플릿(bootcamp_ids) + 기수 템플릿(cohort_ids 또는
    cohort_bootcamp_ids 과정의 기수). None이면 제한 없음."""

    bootcamp_ids: frozenset[uuid.UUID]
    cohort_ids: frozenset[uuid.UUID]
    cohort_bootcamp_ids: frozenset[uuid.UUID]


@dataclass(frozen=True, slots=True)
class TemplateFilter:
    visible: TemplateVisibility | None = None
    scope: TemplateScope | None = None
    bootcamp_id: uuid.UUID | None = None
    cohort_id: uuid.UUID | None = None
    category: MessageTemplateCategory | None = None
    usable_for: tuple[uuid.UUID, uuid.UUID] | None = None  # (기수, 그 과정): 전체 + 과정 + 기수
    query: str | None = None  # 이름 부분 일치 (G26)


class MessageTemplateRepository(Protocol):
    async def get(self, template_id: uuid.UUID) -> MessageTemplate | None: ...
    async def add(self, template: MessageTemplate) -> None: ...
    async def save(self, template: MessageTemplate) -> None: ...
    async def delete(self, template: MessageTemplate) -> None: ...
    async def search(
        self, where: TemplateFilter, *, limit: int, offset: int
    ) -> tuple[list[MessageTemplate], int]:
        """전체 → 과정 → 기수 템플릿, 각각 이름순."""
        ...

    async def count_by_scope(self, where: TemplateFilter) -> dict[TemplateScope, int]:
        """범위 필터만 빼고 같은 조건의 범위별 건수 (G26)."""
        ...

    async def name_taken(
        self,
        *,
        bootcamp_id: uuid.UUID | None,
        cohort_id: uuid.UUID | None,
        name: str,
        exclude: uuid.UUID | None = None,
    ) -> bool: ...
