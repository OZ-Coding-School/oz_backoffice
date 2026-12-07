"""서버 템플릿 적용 이력과 적용 도우미 (decisions G18, 계획 DB-9c, 원본 guild_template).

적용은 미리보기와 같은 계획(DB-9b)을 만들어 스냅샷으로 저장하고, 워커가 항목 순서대로
실행한다. 항목 하나가 실패해도 나머지는 계속하고, 실패 항목이 있으면 FAILED.
"""

import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal, Protocol

from app.contexts.discord.domain.enums import GuildTemplateApplicationStatus
from app.contexts.discord.domain.guild_template_plan import ApplyInput, Plan, PlanItem, RepeatValue
from app.contexts.discord.domain.guilds import Overwrite
from app.contexts.discord.domain.permissions import (
    KNOWN_PERMISSIONS_MASK,
    MANAGED_OVERWRITE_BITS,
    ROLE_OVERWRITE,
    SEND_MESSAGES,
    VIEW_CHANNEL,
    OverwriteState,
    apply_state,
    permission_bits,
)
from app.shared.ids import new_id

Status = GuildTemplateApplicationStatus
ACTIVE_STATUSES = (Status.PENDING, Status.IN_PROGRESS)
STALE_AFTER = timedelta(minutes=10)  # 요청·시작 뒤 이만큼 끝나지 않으면 멈춘 것으로 본다
STALE_MESSAGE = "적용이 중간에 멈췄습니다 (서버 재시작 등). 다시 적용하세요."
ItemStatus = Literal["SUCCEEDED", "FAILED", "SKIPPED"]


# ------------------------------------------------------------------ 입력 저장
def input_to_json(given: ApplyInput) -> dict[str, Any]:
    return {
        "variables": dict(given.variables),
        "repeats": {
            key: {
                "start": value.start,
                "end": value.end,
                "values": list(value.values) if value.values is not None else None,
            }
            for key, value in given.repeats.items()
        },
    }


def input_from_json(data: Mapping[str, Any]) -> ApplyInput:
    repeats = {
        # 예전 형식(count·rows)으로 남은 입력은 기본값으로 본다 (G31 이전 개발 데이터)
        key: RepeatValue(
            start=value.get("start") if "end" in value else None,
            end=value.get("end"),
            values=tuple(value["values"]) if value.get("values") is not None else None,
        )
        for key, value in (data.get("repeats") or {}).items()
    }
    return ApplyInput(variables=dict(data.get("variables") or {}), repeats=repeats)


# ------------------------------------------------------------------ 이력
@dataclass(kw_only=True, eq=False)
class TemplateApplication:
    id: uuid.UUID
    template_id: uuid.UUID | None  # 템플릿을 지우면 비고 이름만 남는다
    template_name: str
    cohort_id: uuid.UUID
    guild_id: str  # 적용 당시 기수 서버
    requested_by: uuid.UUID | None
    status: GuildTemplateApplicationStatus = Status.PENDING
    inputs: dict[str, Any]
    plan: dict[str, Any]  # {"summary": {...}, "items": [PlanItem.to_json()]}
    content: dict[str, Any] | None = None  # 이번 적용에 쓴 구성 (G33, 예전 이력은 None)
    adjusted: bool = False  # 템플릿 구성과 다른 구성으로 적용했는지
    result: dict[str, Any] | None = None  # {"done", "total", "items": {항목 id: {status, error}}}
    error_message: str | None = None
    created_at: datetime | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None

    @classmethod
    def new(
        cls,
        *,
        template_id: uuid.UUID,
        template_name: str,
        cohort_id: uuid.UUID,
        guild_id: str,
        requested_by: uuid.UUID,
        given: ApplyInput,
        plan: Plan,
        content: dict[str, Any],
        adjusted: bool,
    ) -> "TemplateApplication":
        return cls(
            id=new_id(),
            template_id=template_id,
            template_name=template_name,
            cohort_id=cohort_id,
            guild_id=guild_id,
            requested_by=requested_by,
            inputs=input_to_json(given),
            plan={"summary": plan.summary, "items": [i.to_json() for i in plan.items]},
            content=content,
            adjusted=adjusted,
            result=new_result(len(plan.items)),
        )

    @property
    def items(self) -> list[PlanItem]:
        return [PlanItem.from_json(raw) for raw in self.plan.get("items", [])]

    @property
    def outcomes(self) -> dict[str, dict[str, Any]]:
        return dict((self.result or {}).get("items", {}))

    @property
    def done(self) -> int:
        return int((self.result or {}).get("done", 0))

    @property
    def total(self) -> int:
        return int((self.result or {}).get("total", len(self.plan.get("items", []))))

    @property
    def failed_count(self) -> int:
        return sum(1 for o in self.outcomes.values() if o.get("status") == "FAILED")


def new_result(total: int) -> dict[str, Any]:
    return {"done": 0, "total": total, "items": {}}


def record_outcome(
    result: dict[str, Any], item_id: str, status: ItemStatus, error: str | None = None
) -> None:
    result["items"][item_id] = {"status": status, "error": error}
    result["done"] += 1


class TemplateApplicationRepository(Protocol):
    async def add(self, application: TemplateApplication) -> None: ...
    async def get(self, application_id: uuid.UUID) -> TemplateApplication | None: ...
    async def list_by_cohort(
        self, cohort_id: uuid.UUID, *, limit: int, offset: int
    ) -> tuple[list[TemplateApplication], int]:
        """최근 요청 먼저."""
        ...

    async def has_active_for_guild(self, guild_id: str) -> bool: ...
    async def start(self, application_id: uuid.UUID, *, now: datetime) -> bool:
        """PENDING → IN_PROGRESS. 이미 다른 상태면 False."""
        ...

    async def save_result(self, application_id: uuid.UUID, result: dict[str, Any]) -> None: ...
    async def finish(
        self,
        application_id: uuid.UUID,
        *,
        status: GuildTemplateApplicationStatus,
        now: datetime,
        result: dict[str, Any],
        error_message: str | None = None,
    ) -> bool:
        """IN_PROGRESS → 끝. 멈춘 것으로 이미 정리됐으면 False."""
        ...

    async def fail_unpublished(
        self, application_id: uuid.UUID, *, now: datetime, message: str
    ) -> None:
        """워커로 보내지 못한 PENDING → FAILED."""
        ...

    async def fail_stale(self, before: datetime, *, now: datetime) -> int:
        """before 전에 요청(PENDING)·시작(IN_PROGRESS)했는데 끝나지 않은 적용 → FAILED."""
        ...


# ------------------------------------------------------------------ 적용 도우미
def merge_role_overwrites(
    existing: Sequence[Overwrite], desired: Iterable[tuple[str, OverwriteState, OverwriteState]]
) -> list[dict[str, Any]]:
    """템플릿에 있는 역할(desired = (역할 ID, 보기, 보내기))의 보기·보내기 비트만 바꾼다(원본).

    템플릿에 있는 역할은 모두 상속이어도 권한 목록에 남긴다(Discord 화면에서 역할을 추가한 것과
    같음). 템플릿에 없는 역할·멤버 덮어쓰기와 그 밖의 비트는 그대로 둔다."""
    wanted = {role_id: (view, send) for role_id, view, send in desired}
    merged: list[Overwrite] = []
    for overwrite in existing:
        if overwrite.type != ROLE_OVERWRITE or overwrite.id not in wanted:
            merged.append(overwrite)
            continue
        view, send = wanted.pop(overwrite.id)
        allow = overwrite.allow & ~MANAGED_OVERWRITE_BITS
        deny = overwrite.deny & ~MANAGED_OVERWRITE_BITS
        allow, deny = apply_state(allow, deny, VIEW_CHANNEL, view)
        allow, deny = apply_state(allow, deny, SEND_MESSAGES, send)
        merged.append(Overwrite(overwrite.id, ROLE_OVERWRITE, allow, deny))
    for role_id, (view, send) in wanted.items():
        allow, deny = apply_state(0, 0, VIEW_CHANNEL, view)
        allow, deny = apply_state(allow, deny, SEND_MESSAGES, send)
        merged.append(Overwrite(role_id, ROLE_OVERWRITE, allow, deny))
    return [overwrite_payload(o) for o in merged]


def overwrite_payload(overwrite: Overwrite) -> dict[str, Any]:
    return {
        "id": overwrite.id,
        "type": overwrite.type,
        "allow": str(overwrite.allow),
        "deny": str(overwrite.deny),
    }


def role_bits(existing: int, names: Iterable[str]) -> int:
    """템플릿 권한으로 바꾸되 화면이 모르는 권한 비트는 그대로 둔다."""
    return (existing & ~KNOWN_PERMISSIONS_MASK) | permission_bits(names)
