"""서버 템플릿 적용 실행 (워커, 계획 DB-9c, 원본 _ApplicationRunner).

계획 스냅샷을 순서대로 실행한다: 역할 → @everyone → 역할 순서 → 카테고리 → 채널.
항목 하나가 실패해도 나머지는 계속하고 항목마다 결과를 남긴다(실패 항목이 있으면 FAILED).
"""

import logging
import uuid
from collections.abc import Awaitable, Callable, Sequence
from datetime import datetime
from typing import Any

from app.contexts.discord.domain.enums import GuildTemplateApplicationStatus
from app.contexts.discord.domain.guild_template_applications import (
    TemplateApplicationRepository,
    merge_role_overwrites,
    new_result,
    overwrite_payload,
    record_outcome,
    role_bits,
)
from app.contexts.discord.domain.guild_template_plan import (
    CATEGORY_TYPE,
    CHANNEL_TYPE_VALUE,
    PlanItem,
    color_value,
    role_positions,
)
from app.contexts.discord.domain.guilds import (
    DiscordCallError,
    DiscordGuildGateway,
    GuildChannel,
    GuildRole,
    Overwrite,
    ResourceCache,
)
from app.contexts.discord.domain.permissions import OverwriteState

logger = logging.getLogger(__name__)
Status = GuildTemplateApplicationStatus

NOT_CONFIGURED = "Discord 봇 토큰이 설정되지 않았습니다."
UNEXPECTED = "적용 중 오류가 발생했습니다. 적용 결과를 확인하고 다시 적용하세요."


class _ItemError(Exception):
    """항목 하나의 실패 (나머지 항목은 계속)."""


def item_error_message(exc: Exception) -> str:
    if isinstance(exc, DiscordCallError):
        if exc.status == 403:
            return "봇 권한이 없거나 대상이 봇 역할보다 위에 있습니다."
        if exc.status == 400:
            return f"Discord가 요청을 거부했습니다. ({exc.message or '형식 오류'})"
        if exc.status == 404:
            return "Discord에서 대상을 찾을 수 없습니다."
        return "Discord API 호출에 실패했습니다."
    return str(exc)


class TemplateApplicationWorker:
    """`discord.apply_guild_template` 작업 본체. 대기 중인 적용만 실행한다(멱등)."""

    def __init__(
        self,
        *,
        applications: TemplateApplicationRepository,
        discord: DiscordGuildGateway | None,
        cache: ResourceCache | None,
        now: Callable[[], datetime],
    ) -> None:
        self._applications = applications
        self._discord = discord
        self._cache = cache
        self._now = now

    async def run(self, application_id: uuid.UUID, *, reason: str) -> None:
        application = await self._applications.get(application_id)
        if application is None or application.status is not Status.PENDING:
            return
        if not await self._applications.start(application_id, now=self._now()):
            return
        items = application.items
        result = new_result(len(items))

        async def save() -> None:
            await self._applications.save_result(application_id, result)

        status, error = Status.SUCCEEDED, None
        try:
            if self._discord is None:
                raise _ItemError(NOT_CONFIGURED)
            runner = _Runner(self._discord, application.guild_id, items, result, save, reason)
            await runner.run()
            if runner.failed:
                status = Status.FAILED
        except Exception as e:
            # 워커 경계: 남기고 FAILED로 기록한다
            logger.exception("서버 템플릿 적용 실패 - application=%s", application_id)
            status = Status.FAILED
            error = str(e) if isinstance(e, _ItemError) else UNEXPECTED
        finally:
            if self._cache is not None:
                await self._cache.invalidate_roles(application.guild_id)
                await self._cache.invalidate_channels(application.guild_id)
        await self._applications.finish(
            application_id, status=status, now=self._now(), result=result, error_message=error
        )
        logger.info("서버 템플릿 적용 끝 - application=%s status=%s", application_id, status)


class _Runner:
    def __init__(
        self,
        discord: DiscordGuildGateway,
        guild_id: str,
        items: Sequence[PlanItem],
        result: dict[str, Any],
        save: Callable[[], Awaitable[None]],
        reason: str,
    ) -> None:
        self._discord = discord
        self._guild_id = guild_id
        self._items = items
        self._result = result
        self._save = save
        self._reason = reason
        self.failed = False
        self._roles: dict[str, GuildRole] = {}
        self._channels: dict[str, GuildChannel] = {}
        self._role_ids: dict[str, str] = {}  # 역할 항목 id → Discord 역할 ID
        self._categories: dict[str, GuildChannel] = {}  # 카테고리 항목 id → 적용 후 카테고리

    async def run(self) -> None:
        self._roles = {r.id: r for r in await self._discord.roles(self._guild_id)}
        self._channels = {c.id: c for c in await self._discord.channels(self._guild_id)}
        for item in self._items:
            if item.target_id is None:
                continue
            if item.kind == "ROLE":
                self._role_ids[item.id] = item.target_id
            elif item.kind == "CATEGORY" and item.target_id in self._channels:
                self._categories[item.id] = self._channels[item.target_id]

        for item in self._items:
            if item.action in ("CONFLICT", "SKIP"):
                record_outcome(self._result, item.id, "SKIPPED", item.reason)
            elif item.action == "UNCHANGED":
                record_outcome(self._result, item.id, "SUCCEEDED")
            else:
                try:
                    await self._apply(item)
                except (DiscordCallError, _ItemError) as e:
                    self.failed = True
                    record_outcome(self._result, item.id, "FAILED", item_error_message(e))
                else:
                    record_outcome(self._result, item.id, "SUCCEEDED")
            await self._save()

    async def _apply(self, item: PlanItem) -> None:
        spec = item.spec
        if item.kind == "ROLE":
            await self._apply_role(item, spec)
        elif item.kind == "EVERYONE":
            everyone = self._roles.get(self._guild_id)
            bits = role_bits(everyone.permissions if everyone else 0, spec["permissions"])
            await self._discord.modify_role(
                self._guild_id, self._guild_id, {"permissions": str(bits)}, reason=self._reason
            )
        elif item.kind == "ROLE_ORDER":
            await self._apply_role_order(spec)
        elif item.kind == "CATEGORY":
            await self._apply_category(item, spec)
        else:
            await self._apply_channel(item, spec)

    async def _apply_role(self, item: PlanItem, spec: dict[str, Any]) -> None:
        payload: dict[str, Any] = {"hoist": spec["hoist"], "mentionable": spec["mentionable"]}
        if item.action == "CREATE":
            payload |= {
                "name": spec["name"],
                "color": color_value(spec["color"]),
                "permissions": str(role_bits(0, spec["permissions"])),
            }
            role = await self._discord.create_role(self._guild_id, payload, reason=self._reason)
            self._role_ids[item.id] = role.id
            self._roles[role.id] = role
            return
        current = self._roles.get(item.target_id or "")
        if current is None:
            raise _ItemError("서버에서 역할을 찾을 수 없습니다.")
        payload["permissions"] = str(role_bits(current.permissions, spec["permissions"]))
        if spec["color"] is not None:
            payload["color"] = color_value(spec["color"])
        self._roles[current.id] = await self._discord.modify_role(
            self._guild_id, current.id, payload, reason=self._reason
        )

    async def _apply_role_order(self, spec: dict[str, Any]) -> None:
        roles = await self._discord.roles(self._guild_id)
        bot_ids = set(await self._discord.bot_role_ids(self._guild_id))
        ordered = [self._role_ids[i] for i in spec["role_items"] if i in self._role_ids]
        # 위치 값이 겹친 서버는 첫 요청 뒤 Discord가 위치를 다시 매기므로 그 결과로 한 번 더
        for _ in range(2):
            bot_top = max((r.position for r in roles if r.id in bot_ids), default=0)
            positions = role_positions(roles, self._guild_id, bot_top, ordered)
            if not positions:
                return
            roles = await self._discord.modify_role_positions(
                self._guild_id, positions, reason=self._reason
            )

    def _desired(
        self, overwrites: Sequence[dict[str, Any]]
    ) -> list[tuple[str, OverwriteState, OverwriteState]]:
        """권한 대상 역할 ID. 만들지 못한 역할의 권한은 빼고 적용한다."""
        desired: list[tuple[str, OverwriteState, OverwriteState]] = []
        for entry in overwrites:
            role_id = entry["role_id"] or self._role_ids.get(entry["role_item"] or "")
            if role_id is not None:
                desired.append((role_id, entry["view_channel"], entry["send_messages"]))
        return desired

    async def _apply_category(self, item: PlanItem, spec: dict[str, Any]) -> None:
        if item.action == "CREATE":
            payload = {
                "name": spec["name"],
                "type": CATEGORY_TYPE,
                "permission_overwrites": merge_role_overwrites(
                    [], self._desired(spec["overwrites"])
                ),
            }
            self._categories[item.id] = await self._discord.create_channel(
                self._guild_id, payload, reason=self._reason
            )
            return
        current = self._channels.get(item.target_id or "")
        if current is None:
            raise _ItemError("서버에서 카테고리를 찾을 수 없습니다.")
        overwrites = merge_role_overwrites(current.overwrites, self._desired(spec["overwrites"]))
        self._categories[item.id] = await self._discord.modify_channel(
            current.id, {"permission_overwrites": overwrites}, reason=self._reason
        )

    async def _apply_channel(self, item: PlanItem, spec: dict[str, Any]) -> None:
        category = None
        if spec["category_item"] is not None:
            category = self._categories.get(spec["category_item"])
            if category is None:
                raise _ItemError("카테고리를 만들지 못해 이 채널도 적용하지 않았습니다.")
        if item.action == "CREATE":
            payload: dict[str, Any] = {
                "name": spec["name"],
                "type": CHANNEL_TYPE_VALUE[spec["type"]],
            }
            if category is not None:
                payload["parent_id"] = category.id
            if spec["topic"] is not None:
                payload["topic"] = spec["topic"]
            # Discord 화면처럼 카테고리 권한에서 시작해 채널 권한을 더한다
            # (비공개 카테고리 안 채널도 비공개)
            base = category.overwrites if category is not None else ()
            payload["permission_overwrites"] = self._channel_overwrites(base, spec, category)
            await self._discord.create_channel(self._guild_id, payload, reason=self._reason)
            return
        current = self._channels.get(item.target_id or "")
        if current is None:
            raise _ItemError("서버에서 채널을 찾을 수 없습니다.")
        payload = {
            "permission_overwrites": self._channel_overwrites(current.overwrites, spec, category)
        }
        if spec["topic"] is not None and spec["topic"] != (current.topic or ""):
            payload["topic"] = spec["topic"]
        await self._discord.modify_channel(current.id, payload, reason=self._reason)

    def _channel_overwrites(
        self, existing: Sequence[Overwrite], spec: dict[str, Any], category: GuildChannel | None
    ) -> list[dict[str, Any]]:
        if spec["sync_permissions"] and category is not None:
            # 카테고리 권한을 그대로 복사하면 Discord에서 "카테고리와 동기화됨"으로 표시된다
            return [overwrite_payload(o) for o in category.overwrites]
        return merge_role_overwrites(existing, self._desired(spec["overwrites"]))
