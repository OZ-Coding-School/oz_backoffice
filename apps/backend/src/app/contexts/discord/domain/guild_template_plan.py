"""서버 템플릿 펼치기·적용 계획 (decisions G18·G36, 계획 DB-9b, 원본 guild_template_content).

- expand: 적용 입력값(사용자 변수, 그룹형이면 그룹 목록)으로 그룹마다 만드는 항목을 펼치고
  변수를 채운다(G36). 그룹 역할 `{앞말}{그룹}`·`{앞말}{그룹}_{역할 구분}`은 공통 역할 아래에
  그룹 순서대로 만들고, 그룹마다 만드는 카테고리·채널의 권한에 같은 그룹의 역할로 짝짓는다.
- build_plan: 펼친 구성을 서버의 지금 역할·채널과 이름으로 맞춰 항목마다 조치를 정한다
  (CREATE·UPDATE·UNCHANGED·CONFLICT·SKIP). 적용(DB-9c)은 이 계획을 그대로 실행한다.
"""

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from app.contexts.discord.domain.guild_templates import (
    EVERYONE,
    GROUP_KIND_PREFIX,
    GROUP_ROLE,
    NAME_MAX,
    TOPIC_MAX,
    VALUE_MAX,
    GroupOverride,
    RoleStyle,
    TemplateChannel,
    TemplateContent,
    TemplateGroup,
    TemplateOverwrite,
    group_value_errors,
    size_errors,
)
from app.contexts.discord.domain.guilds import GuildChannel, GuildRole, Overwrite
from app.contexts.discord.domain.message_variables import VarToken, parse_body
from app.contexts.discord.domain.permissions import (
    KNOWN_PERMISSIONS_MASK,
    ROLE_OVERWRITE,
    SEND_MESSAGES,
    VIEW_CHANNEL,
    changed_dangerous,
    permission_bits,
    state_of,
)

DISCORD_MAX_ROLES = 250
DISCORD_MAX_CHANNELS = 500
CATEGORY_TYPE = 4
CHANNEL_TYPE_VALUE = {"TEXT": 0, "VOICE": 2}
MATCHING_TYPES = {"TEXT": (0, 5), "VOICE": (2,)}  # 공지 채널도 텍스트 채널로 본다

Action = Literal["CREATE", "UPDATE", "UNCHANGED", "CONFLICT", "SKIP"]
Kind = Literal["ROLE", "EVERYONE", "ROLE_ORDER", "CATEGORY", "CHANNEL"]


class TemplateInputError(Exception):
    """적용 입력값이 잘못됨 (빠진 값·개수 범위·이름 겹침·Discord 한도)."""

    def __init__(self, errors: list[str]) -> None:
        super().__init__(" / ".join(errors))
        self.errors = errors


class DangerousChange(Exception):
    """적용하면 위험 권한이 붙거나 떨어진다 (최고 관리자만, G9)."""


# ------------------------------------------------------------------ 입력·펼친 구성
@dataclass(frozen=True, slots=True)
class ApplyInput:
    variables: Mapping[str, str] = field(default_factory=dict)  # 사용자 변수 이름 → 값
    groups: tuple[str, ...] | None = None  # 그룹 목록 (그룹형, 없으면 템플릿의 예시 값)
    # 템플릿에 없는 그룹의 역할 설정 (G38, 없는 역할은 새 그룹 기본값)
    group_overrides: tuple[GroupOverride, ...] = ()


@dataclass(frozen=True, slots=True)
class OverwriteSpec:
    """권한 대상: TEMPLATE(템플릿 역할 항목 id) / EVERYONE / NAME(서버의 기존 역할 이름)."""

    kind: str
    ref: str
    view_channel: str
    send_messages: str


@dataclass(slots=True)
class RoleSpec:
    id: str
    name: str
    color: str | None
    hoist: bool
    mentionable: bool
    permissions: list[str]
    repeat_label: str | None  # 그룹마다 만든 역할이면 그룹 변수 이름


@dataclass(slots=True)
class CategorySpec:
    id: str
    name: str
    overwrites: list[OverwriteSpec]
    repeat_label: str | None


@dataclass(slots=True)
class ChannelSpec:
    id: str
    category_id: str | None
    type: str
    name: str
    topic: str | None
    sync_permissions: bool
    overwrites: list[OverwriteSpec]
    repeat_label: str | None


@dataclass(slots=True)
class Expanded:
    roles: list[RoleSpec] = field(default_factory=list)
    everyone_permissions: list[str] | None = None
    categories: list[CategorySpec] = field(default_factory=list)
    channels: list[ChannelSpec] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class _Group:
    index: int  # 1부터 — 항목 id에 쓴다
    value: str


def render(text: str, values: Mapping[str, str]) -> str:
    """`{이름}`을 값으로 채운다 (`{{`·`}}`는 글자). 저장할 때 검증했으므로 변수만 있다."""
    parts, _ = parse_body(text)
    out: list[str] = []
    for part in parts:
        if isinstance(part, str):
            out.append(part)
        elif isinstance(part, VarToken):
            out.append(values.get(part.name, part.source))
    return "".join(out)


def expand(content: TemplateContent, system: Mapping[str, str], given: ApplyInput) -> Expanded:
    return _Expander(content, system, given).run()


class _Expander:
    def __init__(
        self, content: TemplateContent, system: Mapping[str, str], given: ApplyInput
    ) -> None:
        self.c = content
        self.given = given
        self.errors: list[str] = []
        self.base = dict(system)
        self.role_keys = {r.key for r in content.roles}
        self.groups: list[_Group] = []
        self.overrides: dict[str, GroupOverride | None] = {}  # 그룹 값 → 따로 둔 역할 설정
        self.label = content.group_variable if content.group is not None else None

    def run(self) -> Expanded:
        self._user_variables()
        self._group_inputs()
        if not self.errors:
            self.errors.extend(size_errors(self.c, len(self.groups)))
        if self.errors:
            raise TemplateInputError(self.errors)
        expanded = Expanded(
            everyone_permissions=list(self.c.everyone_permissions)
            if self.c.everyone_permissions is not None
            else None
        )
        self._roles(expanded)
        self._categories(expanded)
        for index, channel in enumerate(self.c.channels):
            self._channel(expanded, channel, f"channel:-:{index + 1}", None)
        self._unique_names(expanded)
        if self.errors:
            raise TemplateInputError(self.errors)
        return expanded

    def _user_variables(self) -> None:
        declared = {v.name for v in self.c.variables}
        for name in sorted(set(self.given.variables) - declared):
            self.errors.append(f"선언하지 않은 사용자 변수입니다: {name}")
        for v in self.c.variables:
            value = (self.given.variables.get(v.name) or "").strip() or (v.default or "").strip()
            if not value:
                self.errors.append(f"사용자 변수 '{v.name}' 값을 입력하세요.")
            elif len(value) > VALUE_MAX:
                self.errors.append(f"사용자 변수 '{v.name}' 값은 {VALUE_MAX}자까지입니다.")
            self.base[v.name] = value

    def _group_inputs(self) -> None:
        group = self.c.group
        if group is None:
            if self.given.groups is not None:
                self.errors.append("과정별 기본 템플릿에는 그룹 목록을 넣지 않습니다.")
            return
        values = list(self.given.groups if self.given.groups is not None else group.example_values)
        errors = group_value_errors(values, f"그룹 목록({self.label})")
        if errors:
            self.errors.extend(errors)
            return
        self.groups = [_Group(i + 1, v.strip()) for i, v in enumerate(values)]
        self._override_inputs(group)

    def _override_inputs(self, group: TemplateGroup) -> None:
        """적용 입력의 그룹별 역할 설정 (G38): 넣은 그룹 중 템플릿에 없는 그룹만.
        템플릿 그룹의 설정은 템플릿을 그대로 쓴다 (G35)."""
        given = {g.value for g in self.groups}
        templated = {v.strip() for v in group.example_values}
        kinds = {k.name for k in group.role_kinds}
        seen: set[str] = set()
        for o in self.given.group_overrides:
            value = o.value.strip()
            loc = f"그룹 '{value}' 역할 설정"
            if value in seen:
                self.errors.append(f"{loc}: 같은 그룹이 두 번 있습니다.")
            seen.add(value)
            if value not in given:
                self.errors.append(f"{loc}: 그룹 목록에 없는 그룹입니다.")
            elif value in templated:
                self.errors.append(f"{loc}: 템플릿에 있는 그룹은 템플릿의 설정을 씁니다.")
            for name, _ in o.role_kinds:
                if name not in kinds:
                    self.errors.append(f"{loc}: 없는 역할 구분입니다: {name}")
        templated_overrides = {o.value.strip(): o for o in group.overrides}
        given_overrides = {o.value.strip(): o for o in self.given.group_overrides}
        self.overrides = {
            g.value: given_overrides.get(g.value) or templated_overrides.get(g.value)
            for g in self.groups
        }

    def _contexts(self, per_group: bool) -> list[_Group | None]:
        if per_group and self.c.group is not None:
            return list(self.groups)
        return [None]

    def _render(self, text: str, group: _Group | None, loc: str, *, limit: int) -> str:
        values = dict(self.base)
        if group is not None and self.label is not None:
            values[self.label] = group.value
        rendered = render(text, values).strip()
        if not rendered:
            self.errors.append(f"{loc}: 변수를 채운 결과가 비어 있습니다.")
        elif len(rendered) > limit:
            self.errors.append(
                f"{loc}: 변수를 채운 결과가 {limit}자를 넘습니다 ('{rendered[:30]}…')."
            )
        return rendered

    def _role(
        self, expanded: Expanded, role_id: str, name: str, style: RoleStyle, label: str | None
    ) -> None:
        if len(name) > NAME_MAX:
            self.errors.append(f"역할 '{name[:30]}…': 이름이 {NAME_MAX}자를 넘습니다.")
        expanded.roles.append(
            RoleSpec(
                id=role_id,
                name=name,
                color=style.color,
                hoist=style.hoist,
                mentionable=style.mentionable,
                permissions=list(style.permissions),
                repeat_label=label,
            )
        )

    def _roles(self, expanded: Expanded) -> None:
        for role in self.c.roles:
            name = self._render(role.name, None, f"역할 '{role.name}'", limit=NAME_MAX)
            self._role(expanded, f"role:{role.key}", name, role.style, None)
        group = self.c.group
        if group is None:
            return
        # 그룹 역할: 그룹마다 그룹 역할 → 역할 구분별 역할 (공통 역할 아래).
        # 설정은 그 그룹에 따로 둔 것(적용 입력 > 템플릿), 없으면 새 그룹 기본값 (G38)
        for g in self.groups:
            override = self.overrides.get(g.value)
            self._role(
                expanded,
                _group_role_id(g),
                self._render(group.role_name, g, "그룹 역할", limit=NAME_MAX),
                override.role_style(group.role) if override else group.role,
                self.label,
            )
            for k, kind in enumerate(group.role_kinds):
                self._role(
                    expanded,
                    f"{_group_role_id(g)}:{k + 1}",
                    self._render(kind.role_name, g, f"역할 구분 '{kind.name}'", limit=NAME_MAX),
                    override.kind_style(kind.name, kind.style) if override else kind.style,
                    self.label,
                )

    def _categories(self, expanded: Expanded) -> None:
        for category in self.c.categories:
            for g in self._contexts(category.per_group):
                category_id = (
                    f"category:{category.key}:{g.index}" if g else f"category:{category.key}"
                )
                expanded.categories.append(
                    CategorySpec(
                        id=category_id,
                        name=self._render(
                            category.name, g, f"카테고리 '{category.name}'", limit=NAME_MAX
                        ),
                        overwrites=self._overwrites(category.overwrites, g),
                        repeat_label=self.label if g else None,
                    )
                )
                for index, channel in enumerate(category.channels):
                    channel_id = f"channel:{category_id.removeprefix('category:')}:{index + 1}"
                    if g is not None:
                        # 카테고리를 따라 만들어지는 채널: 카테고리의 그룹
                        self._channel_spec(expanded, channel, channel_id, category_id, g, None)
                    else:
                        self._channel(expanded, channel, channel_id, category_id)

    def _channel(
        self,
        expanded: Expanded,
        channel: TemplateChannel,
        base_id: str,
        category_id: str | None,
    ) -> None:
        """공통 카테고리 안이나 카테고리 밖 채널: 그룹마다면 그룹 수만큼."""
        for g in self._contexts(channel.per_group):
            channel_id = f"{base_id}:{g.index}" if g is not None else base_id
            label = self.label if g is not None else None
            self._channel_spec(expanded, channel, channel_id, category_id, g, label)

    def _channel_spec(
        self,
        expanded: Expanded,
        channel: TemplateChannel,
        channel_id: str,
        category_id: str | None,
        g: _Group | None,
        label: str | None,
    ) -> None:
        loc = f"채널 '{channel.name}'"
        expanded.channels.append(
            ChannelSpec(
                id=channel_id,
                category_id=category_id,
                type=channel.type,
                name=self._render(channel.name, g, loc, limit=NAME_MAX),
                topic=self._render(channel.topic, g, f"{loc} 주제", limit=TOPIC_MAX)
                if channel.topic is not None and channel.type == "TEXT"
                else None,
                sync_permissions=channel.sync_permissions,
                overwrites=self._overwrites(channel.overwrites, g),
                repeat_label=label,
            )
        )

    def _overwrites(
        self, overwrites: Sequence[TemplateOverwrite], g: _Group | None
    ) -> list[OverwriteSpec]:
        kinds = [k.name for k in self.c.group.role_kinds] if self.c.group else []
        specs = []
        for o in overwrites:
            if o.role == EVERYONE:
                kind, ref = "EVERYONE", EVERYONE
            elif o.role == GROUP_ROLE and g is not None:
                kind, ref = "TEMPLATE", _group_role_id(g)
            elif o.role.startswith(GROUP_KIND_PREFIX) and g is not None:
                # 저장할 때 확인함: 그룹마다 만드는 항목의 있는 역할 구분
                k = kinds.index(o.role.removeprefix(GROUP_KIND_PREFIX))
                kind, ref = "TEMPLATE", f"{_group_role_id(g)}:{k + 1}"
            elif o.role in self.role_keys:
                kind, ref = "TEMPLATE", f"role:{o.role}"
            else:
                kind, ref = "NAME", o.role
            specs.append(OverwriteSpec(kind, ref, o.view_channel, o.send_messages))
        return specs

    def _unique_names(self, expanded: Expanded) -> None:
        for name in _duplicated(r.name for r in expanded.roles):
            self.errors.append(f"펼친 역할 이름 '{name}'이 겹칩니다. 그룹 값을 다르게 입력하세요.")
        for name in _duplicated(c.name for c in expanded.categories):
            self.errors.append(
                f"펼친 카테고리 이름 '{name}'이 겹칩니다. 그룹 값을 다르게 입력하세요."
            )
        keys = (
            (c.category_id, c.type, normalize_channel_name(c.name, c.type))
            for c in expanded.channels
        )
        for _, _, name in _duplicated(keys):
            self.errors.append(
                f"같은 위치에 채널 이름 '{name}'이 겹칩니다. 그룹 값을 다르게 입력하세요."
            )


def _group_role_id(g: _Group) -> str:
    return f"group:{g.index}"


def _duplicated[T](values: Iterable[T]) -> list[T]:
    seen: set[T] = set()
    duplicated: list[T] = []
    for value in values:
        if value in seen and value not in duplicated:
            duplicated.append(value)
        seen.add(value)
    return duplicated


def normalize_channel_name(name: str, channel_type: str) -> str:
    """Discord는 텍스트 채널 이름을 소문자·공백 대신 하이픈으로 바꿔 저장한다."""
    if channel_type == "TEXT":
        return "-".join(name.lower().split())
    return name


# ------------------------------------------------------------------ 계획
@dataclass(frozen=True, slots=True)
class GuildState:
    guild_id: str
    roles: list[GuildRole]
    channels: list[GuildChannel]
    bot_top_position: int
    # 비공개 채널에서도 봇이 채널을 보고 고칠 수 있게 권한을 줄 봇 역할 (연동 역할 우선)
    bot_role: GuildRole | None = None
    bot_is_admin: bool = False


@dataclass(slots=True)
class PlanItem:
    """계획 항목. 화면용 칸 + 적용에 쓰는 대상 ID(target_id)·설정(spec)."""

    id: str
    kind: Kind
    name: str
    action: Action
    parent: str | None = None  # 채널이 속한 카테고리 이름
    channel_type: str | None = None
    repeat_label: str | None = None
    changes: list[str] = field(default_factory=list)
    reason: str | None = None
    color: str | None = None
    hoist: bool | None = None
    mentionable: bool | None = None
    permissions: list[str] | None = None
    topic: str | None = None
    overwrites: list[dict[str, str]] | None = None  # 화면: {role, view_channel, send_messages}
    target_id: str | None = None
    spec: dict[str, Any] = field(default_factory=dict)

    def to_json(self) -> dict[str, Any]:
        return {f: getattr(self, f) for f in self.__slots__}

    @classmethod
    def from_json(cls, data: Mapping[str, Any]) -> "PlanItem":
        return cls(**{k: v for k, v in data.items() if k in cls.__slots__})


@dataclass(frozen=True, slots=True)
class Plan:
    items: list[PlanItem]

    @property
    def summary(self) -> dict[str, int]:
        counts = {a.lower(): 0 for a in ("CREATE", "UPDATE", "UNCHANGED", "CONFLICT", "SKIP")}
        for item in self.items:
            counts[item.action.lower()] += 1
        return counts


def build_plan(expanded: Expanded, state: GuildState, *, super_admin: bool) -> Plan:
    """역할·카테고리는 이름, 채널은 (카테고리, 종류, 이름)으로 같은 것을 찾는다. 같은 이름이
    여럿이면
    충돌(적용 안 함), 봇이 관리할 수 없는 역할은 건너뜀. 위험 권한을 바꾸게 되면 최고 관리자만."""
    return Plan(_Planner(expanded, state, super_admin=super_admin).run())


def color_value(color: str | None) -> int:
    return int(color[1:], 16) if color else 0


class _Planner:
    def __init__(self, expanded: Expanded, state: GuildState, *, super_admin: bool) -> None:
        self.e = expanded
        self.s = state
        self.super_admin = super_admin
        self.roles_by_name: dict[str, list[GuildRole]] = defaultdict(list)
        for role in state.roles:
            if role.id != state.guild_id:
                self.roles_by_name[role.name].append(role)
        self.role_items: dict[str, PlanItem] = {}
        self.category_items: dict[str, PlanItem] = {}
        self.channels_by_id = {c.id: c for c in state.channels}

    def run(self) -> list[PlanItem]:
        items: list[PlanItem] = [self._role(r) for r in self.e.roles]
        if self.e.everyone_permissions is not None:
            items.append(self._everyone(self.e.everyone_permissions))
        if (order := self._role_order()) is not None:
            items.append(order)
        items.extend(self._category(c) for c in self.e.categories)
        items.extend(self._channel(c) for c in self.e.channels)
        self._check_limits(items)
        return items

    def _dangerous(self, before: int, after: int) -> None:
        if changed_dangerous(before, after) and not self.super_admin:
            raise DangerousChange

    # 역할
    def _role(self, spec: RoleSpec) -> PlanItem:
        bits = permission_bits(spec.permissions)
        item = PlanItem(
            id=spec.id,
            kind="ROLE",
            name=spec.name,
            action="CREATE",
            repeat_label=spec.repeat_label,
            color=spec.color,
            hoist=spec.hoist,
            mentionable=spec.mentionable,
            permissions=list(spec.permissions),
            spec={
                "name": spec.name,
                "color": spec.color,
                "hoist": spec.hoist,
                "mentionable": spec.mentionable,
                "permissions": list(spec.permissions),
            },
        )
        self.role_items[spec.id] = item
        matches = self.roles_by_name.get(spec.name, [])
        if not matches:
            self._dangerous(0, bits)
            return item
        if len(matches) > 1:
            item.action = "CONFLICT"
            item.reason = f"서버에 같은 이름의 역할이 {len(matches)}개 있어 적용하지 않습니다."
            return item
        role = matches[0]
        item.target_id = role.id
        if role.managed:
            item.action, item.reason = "SKIP", "봇·연동이 관리하는 역할이라 바꿀 수 없습니다."
            return item
        if role.position >= self.s.bot_top_position:
            item.action, item.reason = "SKIP", "봇 역할보다 위에 있어 바꿀 수 없습니다."
            return item
        changes = []
        if spec.color is not None and color_value(spec.color) != role.color:
            changes.append("색")
        if spec.hoist != role.hoist:
            changes.append("따로 표시")
        if spec.mentionable != role.mentionable:
            changes.append("멘션 허용")
        if role.permissions & KNOWN_PERMISSIONS_MASK != bits:
            self._dangerous(role.permissions, (role.permissions & ~KNOWN_PERMISSIONS_MASK) | bits)
            changes.append("권한")
        item.action, item.changes = ("UPDATE", changes) if changes else ("UNCHANGED", [])
        return item

    def _everyone(self, permissions: list[str]) -> PlanItem:
        everyone = next((r for r in self.s.roles if r.id == self.s.guild_id), None)
        current = everyone.permissions if everyone else 0
        bits = permission_bits(permissions)
        changed = current & KNOWN_PERMISSIONS_MASK != bits
        if changed:
            self._dangerous(current, (current & ~KNOWN_PERMISSIONS_MASK) | bits)
        return PlanItem(
            id="everyone",
            kind="EVERYONE",
            name=EVERYONE,
            action="UPDATE" if changed else "UNCHANGED",
            changes=["권한"] if changed else [],
            permissions=permissions,
            target_id=self.s.guild_id,
            spec={"permissions": permissions},
        )

    def _role_order(self) -> PlanItem | None:
        managed = [
            i for i in self.role_items.values() if i.action in ("CREATE", "UPDATE", "UNCHANGED")
        ]
        if not managed:
            return None
        if any(i.action == "CREATE" for i in managed):
            needed = True
        else:
            ordered = [i.target_id for i in managed if i.target_id]
            needed = bool(
                role_positions(self.s.roles, self.s.guild_id, self.s.bot_top_position, ordered)
            )
        return PlanItem(
            id="role-order",
            kind="ROLE_ORDER",
            name="역할 순서",
            action="UPDATE" if needed else "UNCHANGED",
            changes=["템플릿 순서대로 봇 역할 바로 아래에 놓음"] if needed else [],
            spec={"role_items": [i.id for i in managed]},
        )

    # 채널 권한
    def _resolve(
        self, overwrites: Sequence[OverwriteSpec]
    ) -> tuple[list[dict[str, Any]], list[str]]:
        """권한 대상 역할을 ID(이미 있음) 또는 역할 항목(새로 만듦)으로 바꾼다.
        찾을 수 없는 역할은 건너뛰고 사유를 남긴다."""
        resolved: list[dict[str, Any]] = []
        problems: list[str] = []
        for o in overwrites:
            entry: dict[str, Any] = {
                "role_id": None,
                "role_item": None,
                "role_name": o.ref,
                "view_channel": o.view_channel,
                "send_messages": o.send_messages,
            }
            if o.kind == "EVERYONE":
                entry["role_id"] = self.s.guild_id
            elif o.kind == "TEMPLATE":
                role_item = self.role_items[o.ref]
                entry["role_name"] = role_item.name
                if role_item.action == "CONFLICT":
                    problems.append(
                        f"역할 '{role_item.name}'이 서버에 여러 개라 이 역할의 권한은 건너뜁니다."
                    )
                    continue
                if role_item.action == "CREATE":
                    entry["role_item"] = role_item.id
                else:
                    entry["role_id"] = role_item.target_id
            else:
                matches = self.roles_by_name.get(o.ref, [])
                if len(matches) != 1:
                    why = "없어" if not matches else "여러 개라"
                    problems.append(f"서버에 '{o.ref}' 역할이 {why} 이 역할의 권한은 건너뜁니다.")
                    continue
                entry["role_id"] = matches[0].id
            resolved.append(entry)
        self._keep_bot_access(resolved)
        return resolved, problems

    def _keep_bot_access(self, resolved: list[dict[str, Any]]) -> None:
        """@everyone 보기·보내기를 거부하면(비공개) 봇도 볼 수 없어 다시 적용할 때 고치지 못한다.
        봇 역할에 같은 권한을 허용하는 줄을 더한다(봇이 관리자이거나 템플릿이 봇 역할을 정했으면
        그대로)."""
        bot = self.s.bot_role
        if bot is None or self.s.bot_is_admin:
            return
        everyone = next((e for e in resolved if e["role_id"] == self.s.guild_id), None)
        if everyone is None or any(e["role_id"] == bot.id for e in resolved):
            return
        view = "allow" if everyone["view_channel"] == "deny" else "inherit"
        send = "allow" if everyone["send_messages"] == "deny" else "inherit"
        if view == "inherit" and send == "inherit":
            return
        resolved.append(
            {
                "role_id": bot.id,
                "role_item": None,
                "role_name": bot.name,
                "view_channel": view,
                "send_messages": send,
            }
        )

    @staticmethod
    def _overwrites_change(
        existing: Sequence[Overwrite], resolved: Sequence[dict[str, Any]]
    ) -> bool:
        current = {o.id: o for o in existing if o.type == ROLE_OVERWRITE}
        for entry in resolved:
            if entry["role_id"] is None:
                return True  # 새로 만들 역할
            o = current.get(entry["role_id"])
            if o is None:
                return True  # 모두 상속이어도 역할을 권한 목록에 넣는다 (Discord 화면과 같음)
            if (state_of(o, VIEW_CHANNEL), state_of(o, SEND_MESSAGES)) != (
                entry["view_channel"],
                entry["send_messages"],
            ):
                return True
        return False

    @staticmethod
    def _display(resolved: Sequence[dict[str, Any]]) -> list[dict[str, str]]:
        return [
            {
                "role": e["role_name"],
                "view_channel": e["view_channel"],
                "send_messages": e["send_messages"],
            }
            for e in resolved
        ]

    # 카테고리·채널
    def _category(self, spec: CategorySpec) -> PlanItem:
        resolved, problems = self._resolve(spec.overwrites)
        item = PlanItem(
            id=spec.id,
            kind="CATEGORY",
            name=spec.name,
            action="CREATE",
            repeat_label=spec.repeat_label,
            overwrites=self._display(resolved),
            reason=" ".join(problems) or None,
            spec={"name": spec.name, "overwrites": resolved},
        )
        self.category_items[spec.id] = item
        matches = [c for c in self.s.channels if c.type == CATEGORY_TYPE and c.name == spec.name]
        if len(matches) > 1:
            item.action = "CONFLICT"
            item.reason = f"서버에 같은 이름의 카테고리가 {len(matches)}개 있어 적용하지 않습니다."
        elif matches:
            category = matches[0]
            item.target_id = category.id
            changed = self._overwrites_change(category.overwrites, resolved)
            item.action, item.changes = (
                ("UPDATE", ["역할별 권한"]) if changed else ("UNCHANGED", [])
            )
        return item

    def _channel(self, spec: ChannelSpec) -> PlanItem:
        parent = self.category_items.get(spec.category_id) if spec.category_id else None
        resolved, problems = self._resolve(spec.overwrites)
        display_name = normalize_channel_name(spec.name, spec.type)
        item = PlanItem(
            id=spec.id,
            kind="CHANNEL",
            name=display_name,
            action="CREATE",
            parent=parent.name if parent else None,
            channel_type=spec.type,
            repeat_label=spec.repeat_label,
            topic=spec.topic,
            overwrites=None if spec.sync_permissions else self._display(resolved),
            reason=" ".join(problems) or None,
            spec={
                "category_item": parent.id if parent else None,
                "type": spec.type,
                "name": spec.name,
                "topic": spec.topic,
                "sync_permissions": spec.sync_permissions,
                "overwrites": resolved,
            },
        )
        if parent is not None and parent.action == "CONFLICT":
            item.action, item.reason = "SKIP", "카테고리 이름이 서버에 여러 개라 적용하지 않습니다."
            return item
        if parent is not None and parent.action == "CREATE":
            return item
        parent_id = parent.target_id if parent else None
        matches = [
            c
            for c in self.s.channels
            if c.type in MATCHING_TYPES[spec.type]
            and c.parent_id == parent_id
            and normalize_channel_name(c.name, spec.type) == display_name
        ]
        if len(matches) > 1:
            item.action = "CONFLICT"
            item.reason = f"같은 위치에 같은 이름의 채널이 {len(matches)}개 있어 적용하지 않습니다."
            return item
        if not matches:
            return item
        channel = matches[0]
        item.target_id = channel.id
        changes = []
        if spec.topic is not None and spec.topic != (channel.topic or ""):
            changes.append("주제")
        if spec.sync_permissions:
            category = self.channels_by_id.get(parent_id) if parent_id else None
            if (parent is not None and parent.action == "UPDATE") or (
                category is not None
                and _overwrite_set(channel.overwrites) != _overwrite_set(category.overwrites)
            ):
                changes.append("카테고리 권한 동기화")
        elif self._overwrites_change(channel.overwrites, resolved):
            changes.append("역할별 권한")
        item.action, item.changes = ("UPDATE", changes) if changes else ("UNCHANGED", [])
        return item

    def _check_limits(self, items: Sequence[PlanItem]) -> None:
        new_roles = sum(1 for i in items if i.kind == "ROLE" and i.action == "CREATE")
        new_channels = sum(
            1 for i in items if i.kind in ("CATEGORY", "CHANNEL") and i.action == "CREATE"
        )
        errors = []
        if len(self.s.roles) + new_roles > DISCORD_MAX_ROLES:
            errors.append(
                f"역할이 Discord 한도({DISCORD_MAX_ROLES}개)를 넘습니다 "
                f"(현재 {len(self.s.roles)}개 + 새로 {new_roles}개)."
            )
        if len(self.s.channels) + new_channels > DISCORD_MAX_CHANNELS:
            errors.append(
                f"채널이 Discord 한도({DISCORD_MAX_CHANNELS}개)를 넘습니다 "
                f"(현재 {len(self.s.channels)}개 + 새로 {new_channels}개)."
            )
        if errors:
            raise TemplateInputError(errors)


def _overwrite_set(overwrites: Sequence[Overwrite]) -> set[tuple[str, int, int, int]]:
    return {(o.id, o.type, o.allow, o.deny) for o in overwrites}


# ------------------------------------------------------------------ 적용 도우미 (DB-9c에서 씀)
def role_positions(
    roles: Sequence[GuildRole], guild_id: str, bot_top_position: int, ordered_ids: Sequence[str]
) -> list[tuple[str, int]]:
    """템플릿 역할(위가 높은 순)을 봇 역할 바로 아래에 차례로 놓는 역할 순서. 이미 그 순서면 빈
    목록.

    Discord 역할 위치 값은 겹칠 수 있다(여러 역할이 모두 1 등). 봇 아래 역할을 1부터 다시 매기면
    봇보다
    높은 값이 나와 거부되므로, 그때는 템플릿 역할만 봇 바로 아래 값으로 보낸다(원본 실제 확인)."""
    below = sorted(
        (r for r in roles if r.id != guild_id and r.position < bot_top_position),
        key=lambda r: (r.position, int(r.id)),
        reverse=True,
    )
    below_ids = {r.id for r in below}
    wanted = [rid for rid in ordered_ids if rid in below_ids]
    wanted_set = set(wanted)
    new_order = wanted + [r.id for r in below if r.id not in wanted_set]
    if new_order == [r.id for r in below]:
        return []
    if len(new_order) < bot_top_position:
        return [(rid, len(new_order) - i) for i, rid in enumerate(new_order)]
    return [(rid, max(bot_top_position - 1 - i, 1)) for i, rid in enumerate(wanted)]
