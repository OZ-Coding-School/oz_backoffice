"""기수 서버 템플릿 구성과 저장할 때 검증 (decisions G9·G18·G36, 원본 07 문서).

템플릿은 역할·카테고리·채널·채널 권한을 한 JSON(`content`)으로 둔다.
이름·주제의 변수는 메시지와 같은 한글 이름 `{기수}`(G18) — 시스템 `{과정
코드}`·`{과정명}`·`{기수}`, 사용자 변수(템플릿에 선언).

유형(G36): `BASIC` 과정별 기본 템플릿은 항목을 하나씩만 만든다. 그룹형(수준별 학습·프로젝트·
스터디·그룹)은 그룹 목록 하나로 그룹마다 역할 `{앞말}{그룹}`·`{앞말}{그룹}_{역할 구분}`을
서버 규칙대로 만들고, 카테고리·채널은 '그룹마다' 또는 '공통 하나'로 만든다. 그룹형에는 공통
역할과 @everyone 권한을 두지 않는다(G39). 그룹마다 만드는
항목의 이름에는 그룹 변수(`{팀명}` 등)를 넣는다. 그룹 목록은 적용할 때 넣고, 템플릿의 목록은
미리보기용 예시다. 이름에는 날짜 형식·계산·멘션을 쓸 수 없다.
"""

import re
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal, Protocol

from app.contexts.discord.domain.message_variables import (
    DdayToken,
    MentionToken,
    VarToken,
    name_error,
    parse_body,
)
from app.contexts.discord.domain.permissions import (
    DANGEROUS_PERMISSIONS,
    PERMISSION_BITS,
    OverwriteState,
)
from app.shared.ids import new_id

SYSTEM_NAMES = ("과정 코드", "과정명", "기수")
EVERYONE = "@everyone"
GROUP_ROLE = "@group"  # 권한 대상: 같은 그룹의 그룹 역할
GROUP_KIND_PREFIX = "@group:"  # 권한 대상: 같은 그룹의 역할 구분별 역할 ('@group:리더')
ROLE_KIND_VARIABLE = "역할"
KEY_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,29}$")
MAX_VARIABLES = 10
MAX_ROLES = 50
MAX_ROLE_KINDS = 10
MAX_CATEGORIES = 20
MAX_CHANNELS = 100  # 펼치기 전 (카테고리 안 + 밖)
MAX_CHANNELS_PER_CATEGORY = 50
MAX_OVERWRITES = 20
MAX_GROUPS = 20  # 그룹 목록 하나의 개수
LABEL_MAX = 20
NAME_MAX = 100
DISCORD_MAX_ROLES = 250
DISCORD_MAX_CHANNELS = 500
TOPIC_MAX = 1024
VALUE_MAX = 100

TemplateKind = Literal["BASIC", "LEVEL", "PROJECT", "STUDY", "GROUP"]
ChannelKind = Literal["TEXT", "VOICE"]
GROUP_KINDS: tuple[TemplateKind, ...] = ("LEVEL", "PROJECT", "STUDY", "GROUP")
GROUP_VARIABLE: dict[TemplateKind, str] = {
    "LEVEL": "반 이름",
    "PROJECT": "팀명",
    "STUDY": "팀명",
    "GROUP": "그룹명",
}
DEFAULT_PREFIX: dict[TemplateKind, str] = {
    "LEVEL": "",
    "PROJECT": "프로젝트_",
    "STUDY": "스터디_",
    "GROUP": "",
}


@dataclass(frozen=True, slots=True)
class TemplateVariable:
    """사용자 변수 — 적용할 때 값을 넣는다(기본값이 없으면 필수)."""

    name: str
    default: str | None = None


@dataclass(frozen=True, slots=True)
class TemplateOverwrite:
    """역할별 채널 보기·보내기. role = 템플릿 역할 키, @everyone, @group(같은 그룹의 그룹 역할),
    @group:<역할 구분>, 또는 서버에 있는 역할 이름."""

    role: str
    view_channel: OverwriteState = "inherit"
    send_messages: OverwriteState = "inherit"


@dataclass(frozen=True, slots=True)
class RoleStyle:
    """역할의 색·표시·권한 (이름은 따로)."""

    color: str | None = None  # 없으면 서버의 색을 건드리지 않음
    hoist: bool = False
    mentionable: bool = False
    permissions: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class TemplateRole:
    """공통 역할 (하나씩 만든다)."""

    key: str
    name: str
    style: RoleStyle = RoleStyle()


@dataclass(frozen=True, slots=True)
class GroupRoleKind:
    """역할 구분 (예: 리더·팀원) — 그룹마다 이름 템플릿 `role_name`으로 역할을 만든다 (G37).
    구분 이름 `name`은 권한 대상 `@group:<name>`에 쓴다."""

    name: str
    role_name: str = ""
    style: RoleStyle = RoleStyle()


@dataclass(frozen=True, slots=True)
class GroupOverride:
    """그룹 하나의 역할 설정을 따로 둔다 (G38). 없는 역할은 새 그룹 기본값(`TemplateGroup.role`·
    역할 구분의 style)을 따른다."""

    value: str  # 그룹 값 (템플릿이면 예시 그룹, 적용 입력이면 템플릿에 없는 그룹)
    role: RoleStyle | None = None  # 그룹 역할 (없으면 기본값)
    role_kinds: tuple[tuple[str, RoleStyle], ...] = ()  # (역할 구분 이름, 설정)

    def role_style(self, default: RoleStyle) -> RoleStyle:
        return self.role if self.role is not None else default

    def kind_style(self, name: str, default: RoleStyle) -> RoleStyle:
        return next((style for kind, style in self.role_kinds if kind == name), default)


@dataclass(frozen=True, slots=True)
class TemplateGroup:
    """그룹형 템플릿의 그룹 (G36). 예시 값은 템플릿의 그룹, 실제 값은 적용할 때 (G38).
    `role`·역할 구분의 style은 새 그룹 기본값, `overrides`는 템플릿 그룹마다 따로 둔 설정."""

    role_name: str = ""  # 그룹 역할 이름 템플릿 (그룹 변수 필수, G37)
    example_values: tuple[str, ...] = ()
    role: RoleStyle = RoleStyle()  # 그룹 역할의 색·권한 (새 그룹 기본값)
    role_kinds: tuple[GroupRoleKind, ...] = ()
    overrides: tuple[GroupOverride, ...] = ()


@dataclass(frozen=True, slots=True)
class TemplateChannel:
    name: str
    type: ChannelKind = "TEXT"
    topic: str | None = None  # 텍스트만, 없으면 건드리지 않음
    sync_permissions: bool = False  # 카테고리 권한을 따름
    overwrites: tuple[TemplateOverwrite, ...] = ()
    per_group: bool = False  # 그룹마다 (그룹마다 만드는 카테고리 안 채널은 카테고리를 따른다)


@dataclass(frozen=True, slots=True)
class TemplateCategory:
    key: str
    name: str
    overwrites: tuple[TemplateOverwrite, ...] = ()
    channels: tuple[TemplateChannel, ...] = ()
    per_group: bool = False


@dataclass(frozen=True, slots=True)
class TemplateContent:
    kind: TemplateKind = "BASIC"
    variables: tuple[TemplateVariable, ...] = ()
    group: TemplateGroup | None = None  # 그룹형만
    roles: tuple[TemplateRole, ...] = ()  # 공통 역할, 위가 높은 순서 (그룹 역할은 그 아래)
    everyone_permissions: tuple[str, ...] | None = None  # 없으면 건드리지 않음
    categories: tuple[TemplateCategory, ...] = ()
    channels: tuple[TemplateChannel, ...] = ()  # 카테고리 밖 채널

    @property
    def group_variable(self) -> str | None:
        return GROUP_VARIABLE.get(self.kind)

    @property
    def counts(self) -> dict[str, int]:
        return {
            "roles": len(self.roles),
            "categories": len(self.categories),
            "channels": len(self.channels) + sum(len(c.channels) for c in self.categories),
            "role_kinds": len(self.group.role_kinds) if self.group else 0,
        }


# ------------------------------------------------------------------ JSON
def _overwrites(rows: Iterable[dict[str, Any]] | None) -> tuple[TemplateOverwrite, ...]:
    return tuple(
        TemplateOverwrite(
            role=str(o["role"]),
            view_channel=o.get("view_channel", "inherit"),
            send_messages=o.get("send_messages", "inherit"),
        )
        for o in rows or []
    )


def _style(r: dict[str, Any]) -> RoleStyle:
    return RoleStyle(
        color=r.get("color"),
        hoist=bool(r.get("hoist", False)),
        mentionable=bool(r.get("mentionable", False)),
        permissions=tuple(r.get("permissions") or ()),
    )


def _channel(c: dict[str, Any]) -> TemplateChannel:
    return TemplateChannel(
        name=str(c["name"]),
        type=c.get("type", "TEXT"),
        topic=c.get("topic"),
        sync_permissions=bool(c.get("sync_permissions", False)),
        overwrites=_overwrites(c.get("overwrites")),
        per_group=bool(c.get("per_group", False)),
    )


def group_overrides_from_json(
    items: Sequence[Mapping[str, Any]] | None,
) -> tuple[GroupOverride, ...]:
    return tuple(
        GroupOverride(
            value=str(o["value"]),
            role=_style(o["role"]) if o.get("role") is not None else None,
            role_kinds=tuple((str(k["name"]), _style(k)) for k in o.get("role_kinds") or []),
        )
        for o in items or []
    )


def group_overrides_to_json(items: Sequence[GroupOverride]) -> list[dict[str, Any]]:
    return [
        {
            "value": o.value,
            "role": _style_json(o.role) if o.role is not None else None,
            "role_kinds": [{"name": name, **_style_json(style)} for name, style in o.role_kinds],
        }
        for o in items
    ]


def _group(data: dict[str, Any] | None) -> TemplateGroup | None:
    if data is None:
        return None
    return TemplateGroup(
        role_name=str(data.get("role_name") or ""),
        example_values=tuple(str(v) for v in data.get("example_values") or []),
        role=_style(data.get("role") or {}),
        role_kinds=tuple(
            GroupRoleKind(
                name=str(k["name"]), role_name=str(k.get("role_name") or ""), style=_style(k)
            )
            for k in data.get("role_kinds") or []
        ),
        overrides=group_overrides_from_json(data.get("overrides")),
    )


def content_from_json(data: dict[str, Any]) -> TemplateContent:
    everyone = data.get("everyone_permissions")
    return TemplateContent(
        kind=data.get("kind", "BASIC"),
        variables=tuple(
            TemplateVariable(name=str(v["name"]), default=v.get("default"))
            for v in data.get("variables") or []
        ),
        group=_group(data.get("group")),
        roles=tuple(
            TemplateRole(key=str(r["key"]), name=str(r["name"]), style=_style(r))
            for r in data.get("roles") or []
        ),
        everyone_permissions=tuple(everyone) if everyone is not None else None,
        categories=tuple(
            TemplateCategory(
                key=str(c["key"]),
                name=str(c["name"]),
                overwrites=_overwrites(c.get("overwrites")),
                channels=tuple(_channel(ch) for ch in c.get("channels") or []),
                per_group=bool(c.get("per_group", False)),
            )
            for c in data.get("categories") or []
        ),
        channels=tuple(_channel(c) for c in data.get("channels") or []),
    )


def _overwrites_json(items: Sequence[TemplateOverwrite]) -> list[dict[str, Any]]:
    return [
        {"role": o.role, "view_channel": o.view_channel, "send_messages": o.send_messages}
        for o in items
    ]


def _style_json(s: RoleStyle) -> dict[str, Any]:
    return {
        "color": s.color,
        "hoist": s.hoist,
        "mentionable": s.mentionable,
        "permissions": list(s.permissions),
    }


def _channel_json(c: TemplateChannel) -> dict[str, Any]:
    return {
        "name": c.name,
        "type": c.type,
        "topic": c.topic,
        "sync_permissions": c.sync_permissions,
        "overwrites": _overwrites_json(c.overwrites),
        "per_group": c.per_group,
    }


def content_to_json(content: TemplateContent) -> dict[str, Any]:
    group = content.group
    return {
        "kind": content.kind,
        "variables": [{"name": v.name, "default": v.default} for v in content.variables],
        "group": {
            "role_name": group.role_name,
            "example_values": list(group.example_values),
            "role": _style_json(group.role),
            "role_kinds": [
                {"name": k.name, "role_name": k.role_name, **_style_json(k.style)}
                for k in group.role_kinds
            ],
            "overrides": group_overrides_to_json(group.overrides),
        }
        if group is not None
        else None,
        "roles": [{"key": r.key, "name": r.name, **_style_json(r.style)} for r in content.roles],
        "everyone_permissions": list(content.everyone_permissions)
        if content.everyone_permissions is not None
        else None,
        "categories": [
            {
                "key": c.key,
                "name": c.name,
                "overwrites": _overwrites_json(c.overwrites),
                "channels": [_channel_json(ch) for ch in c.channels],
                "per_group": c.per_group,
            }
            for c in content.categories
        ],
        "channels": [_channel_json(c) for c in content.channels],
    }


# ------------------------------------------------------------------ 검증
def text_names(text: str) -> tuple[set[str], list[str]]:
    """이름·주제의 변수 이름들과 문제. 이름에는 `{이름}`만 쓴다(형식·계산·D-day·멘션 불가)."""
    parts, errors = parse_body(text)
    names: set[str] = set()
    for part in parts:
        if isinstance(part, MentionToken | DdayToken):
            errors.append("이름·주제에는 멘션·D-day를 쓸 수 없습니다.")
        elif isinstance(part, VarToken):
            if part.has_calc or part.date_format is not None:
                errors.append(f"이름·주제에는 날짜 형식·계산을 쓸 수 없습니다: {part.source}")
            names.add(part.name)
    return names, errors


def size_errors(content: TemplateContent, groups: int) -> list[str]:
    """그룹 `groups`개로 펼쳤을 때 디스코드 한도를 넘는 곳:
    역할 250 · 채널(카테고리 포함) 500 · 카테고리당 채널 50."""
    errors: list[str] = []
    kinds = len(content.group.role_kinds) if content.group else 0
    roles = len(content.roles) + (groups * (1 + kinds) if content.group else 0)
    channels = 0

    def times(per_group: bool) -> int:
        return groups if per_group else 1

    for c in content.categories:
        n = times(c.per_group)
        inner = len(c.channels) if c.per_group else sum(times(ch.per_group) for ch in c.channels)
        if inner > MAX_CHANNELS_PER_CATEGORY:
            errors.append(
                f"카테고리 '{c.name}': 채널은 {MAX_CHANNELS_PER_CATEGORY}개까지입니다 ({inner}개)."
            )
        channels += n * (1 + inner)
    channels += sum(times(ch.per_group) for ch in content.channels)
    if roles > DISCORD_MAX_ROLES:
        errors.append(
            f"만들 역할이 {roles}개입니다. 디스코드 서버는 {DISCORD_MAX_ROLES}개까지입니다."
        )
    if channels > DISCORD_MAX_CHANNELS:
        errors.append(
            f"만들 카테고리·채널이 {channels}개입니다. "
            f"디스코드 서버는 {DISCORD_MAX_CHANNELS}개까지입니다."
        )
    return errors


def group_value_errors(values: Sequence[str], loc: str) -> list[str]:
    """그룹 목록 값 검사 (예시·적용 입력 공통): 1~20개, 1~100자, 겹침 없음."""
    errors: list[str] = []
    if not values:
        errors.append(f"{loc}: 그룹을 하나 이상 넣으세요.")
    if len(values) > MAX_GROUPS:
        errors.append(f"{loc}: 그룹은 {MAX_GROUPS}개까지입니다.")
    for index, value in enumerate(values):
        if not value.strip():
            errors.append(f"{loc} {index + 1}번째 값을 입력하세요.")
        elif len(value.strip()) > VALUE_MAX:
            errors.append(f"{loc} {index + 1}번째 값은 {VALUE_MAX}자까지입니다.")
    seen: set[str] = set()
    for value in (v.strip() for v in values if v.strip()):
        if value in seen:
            errors.append(f"{loc}: 값 '{value}'이 겹칩니다.")
        seen.add(value)
    return errors


def validate_content(content: TemplateContent) -> list[str]:
    """구성 규칙을 어긴 곳의 문장들 (원본 규칙, G18 변수 문법, G36 유형·그룹)."""
    return _Validator(content).run()


class _Validator:
    def __init__(self, content: TemplateContent) -> None:
        self.c = content
        self.errors: list[str] = []
        self.user_names = {v.name for v in content.variables}
        self.roles = {r.key for r in content.roles}
        group = content.group
        self.kind_names = {k.name for k in group.role_kinds} if group else set()

    def run(self) -> list[str]:
        c = self.c
        self._limit("사용자 변수", len(c.variables), MAX_VARIABLES)
        self._limit("역할", len(c.roles), MAX_ROLES)
        self._limit("카테고리", len(c.categories), MAX_CATEGORIES)
        self._variables()
        self._group()
        self._duplicates("역할", [r.key for r in c.roles])
        for index, role in enumerate(c.roles):
            loc = f"역할 {index + 1}번째 '{role.name}'"
            self._key(role.key, loc)
            self._text(role.name, loc, "이름", False, NAME_MAX)
            self._style(role.style, loc)
        self._permissions("@everyone 권한", c.everyone_permissions or ())
        self._categories()
        for index, channel in enumerate(c.channels):
            self._channel(channel, f"카테고리 밖 채널 {index + 1}번째 '{channel.name}'", None)
        total = c.counts["channels"]
        if total > MAX_CHANNELS:
            self.errors.append(f"채널은 {MAX_CHANNELS}개까지 둘 수 있습니다 (현재 {total}개).")
        if not self.errors:
            groups = len(c.group.example_values) if c.group else 0
            self.errors.extend(size_errors(c, groups))
        return self.errors

    def _limit(self, label: str, count: int, limit: int) -> None:
        if count > limit:
            self.errors.append(f"{label}은(는) {limit}개까지 둘 수 있습니다.")

    def _variables(self) -> None:
        self._duplicates("사용자 변수", [v.name for v in self.c.variables])
        reserved = {*SYSTEM_NAMES}
        if self.c.group_variable is not None:
            reserved |= {self.c.group_variable, ROLE_KIND_VARIABLE}
        for v in self.c.variables:
            if (problem := name_error(v.name)) is not None:
                self.errors.append(f"사용자 변수: {problem}")
            if v.name in reserved:
                self.errors.append(
                    f"사용자 변수 '{v.name}': 시스템 변수·그룹 변수와 같은 이름은 쓸 수 없습니다."
                )
            if v.default is not None and len(v.default) > VALUE_MAX:
                self.errors.append(f"사용자 변수 '{v.name}': 기본값은 {VALUE_MAX}자까지입니다.")

    def _group(self) -> None:
        group = self.c.group
        if self.c.kind == "BASIC":
            if group is not None:
                self.errors.append("과정별 기본 템플릿에는 그룹을 둘 수 없습니다.")
            return
        # 그룹형은 역할을 그룹마다만 만든다 — 공통 역할·@everyone 권한을 두지 않는다 (G39)
        if self.c.roles:
            self.errors.append(
                "그룹형 템플릿에는 공통 역할을 둘 수 없습니다. 역할은 그룹마다 만들어요."
            )
        if self.c.everyone_permissions is not None:
            self.errors.append("그룹형 템플릿에는 @everyone 권한을 둘 수 없습니다.")
        if group is None:
            self.errors.append("그룹형 템플릿에는 그룹 정보가 있어야 합니다.")
            return
        self._group_role_name(group.role_name, "그룹 역할")
        self.errors.extend(group_value_errors(group.example_values, "예시 그룹 목록"))
        self._style(group.role, "그룹 역할")
        self._limit("역할 구분", len(group.role_kinds), MAX_ROLE_KINDS)
        self._duplicates("역할 구분", [k.name for k in group.role_kinds])
        for kind in group.role_kinds:
            loc = f"역할 구분 '{kind.name}'"
            if not kind.name.strip() or len(kind.name) > LABEL_MAX:
                self.errors.append(f"{loc}: 이름은 1~{LABEL_MAX}자여야 합니다.")
            if "{" in kind.name or "}" in kind.name:
                self.errors.append(f"{loc}: 이름에 변수를 쓸 수 없습니다.")
            self._style(kind.style, loc)
            self._group_role_name(kind.role_name, loc)
        self._overrides(group)

    def _overrides(self, group: TemplateGroup) -> None:
        """그룹별 역할 설정 (G38): 예시 그룹마다 하나, 있는 역할 구분만."""
        values = {v.strip() for v in group.example_values}
        self._duplicates("그룹별 역할 설정", [o.value.strip() for o in group.overrides])
        for o in group.overrides:
            loc = f"그룹 '{o.value}' 역할 설정"
            if o.value.strip() not in values:
                self.errors.append(f"{loc}: 예시 그룹 목록에 없는 그룹입니다.")
            if o.role is not None:
                self._style(o.role, loc)
            self._duplicates(loc, [name for name, _ in o.role_kinds])
            for name, style in o.role_kinds:
                if name not in self.kind_names:
                    self.errors.append(f"{loc}: 없는 역할 구분입니다: {name}")
                self._style(style, f"{loc} '{name}'")

    def _group_role_name(self, name: str, loc: str) -> None:
        """그룹 역할 이름 (G37): 그룹마다 이름이 달라야 하므로 그룹 변수가 꼭 있어야 한다."""
        self._text(name, loc, "역할 이름", True, NAME_MAX)
        if name.strip():
            self._needs_group_value(name, f"{loc} 역할 이름")

    def _style(self, style: RoleStyle, loc: str) -> None:
        if style.color is not None and not re.fullmatch(r"#[0-9A-Fa-f]{6}", style.color):
            self.errors.append(f"{loc}: 색은 #RRGGBB 형식입니다.")
        self._permissions(loc, style.permissions)

    def _per_group(self, per_group: bool, loc: str) -> bool:
        if per_group and self.c.group is None:
            self.errors.append(f"{loc}: 그룹마다 만드는 항목은 그룹형 템플릿에만 둘 수 있습니다.")
            return False
        return per_group

    def _needs_group_value(self, text: str, loc: str) -> None:
        names, _ = text_names(text)
        variable = self.c.group_variable
        if variable is not None and variable not in names:
            self.errors.append(
                f"{loc}: 그룹마다 만드는 항목은 이름에 {{{variable}}}이(가) 있어야 합니다."
            )

    def _categories(self) -> None:
        self._duplicates("카테고리", [c.key for c in self.c.categories])
        for index, category in enumerate(self.c.categories):
            loc = f"카테고리 {index + 1}번째 '{category.name}'"
            self._key(category.key, loc)
            per_group = self._per_group(category.per_group, loc)
            self._text(category.name, loc, "이름", per_group, NAME_MAX)
            if per_group:
                self._needs_group_value(category.name, loc)
            self._overwrites(category.overwrites, loc, per_group)
            if len(category.channels) > MAX_CHANNELS_PER_CATEGORY:
                self.errors.append(f"{loc}: 채널은 {MAX_CHANNELS_PER_CATEGORY}개까지입니다.")
            for ci, channel in enumerate(category.channels):
                self._channel(channel, f"{loc} 채널 {ci + 1}번째 '{channel.name}'", category)

    def _channel(
        self, channel: TemplateChannel, loc: str, category: TemplateCategory | None
    ) -> None:
        inherited = category is not None and category.per_group and self.c.group is not None
        if inherited and channel.per_group:
            self.errors.append(
                f"{loc}: 그룹마다 만드는 카테고리 안의 채널은 카테고리를 따라 만들어지므로 "
                f"따로 그룹마다로 둘 수 없습니다."
            )
        own = self._per_group(channel.per_group, loc) and not inherited
        per_group = inherited or own
        self._text(channel.name, loc, "이름", per_group, NAME_MAX)
        if channel.topic is not None:
            if channel.type != "TEXT":
                self.errors.append(f"{loc}: 음성 채널에는 주제를 둘 수 없습니다.")
            self._text(channel.topic, loc, "주제", per_group, TOPIC_MAX)
        if own:
            self._needs_group_value(channel.name, loc)
        if channel.sync_permissions:
            if category is None:
                self.errors.append(f"{loc}: 카테고리 밖 채널은 카테고리 권한을 따를 수 없습니다.")
            if channel.overwrites:
                self.errors.append(
                    f"{loc}: 카테고리 권한을 따르는 채널에는 역할별 권한을 따로 둘 수 없습니다."
                )
        self._overwrites(channel.overwrites, loc, per_group)

    def _overwrites(
        self, overwrites: Sequence[TemplateOverwrite], loc: str, per_group: bool
    ) -> None:
        """권한에 고를 수 있는 역할: @everyone · 공통 역할 · 서버 역할 이름 · (그룹마다 만드는
        항목이면) 같은 그룹의 그룹 역할과 역할 구분별 역할 (G36)."""
        if len(overwrites) > MAX_OVERWRITES:
            self.errors.append(f"{loc}: 역할별 권한은 {MAX_OVERWRITES}개까지입니다.")
        self._duplicates(f"{loc} 역할별 권한", [o.role for o in overwrites])
        for o in overwrites:
            if o.role == EVERYONE or o.role in self.roles:
                continue
            if o.role == GROUP_ROLE or o.role.startswith(GROUP_KIND_PREFIX):
                if not per_group:
                    self.errors.append(
                        f"{loc}: 그룹 역할은 그룹마다 만드는 카테고리·채널 권한에만 쓸 수 있습니다."
                    )
                elif (
                    o.role != GROUP_ROLE
                    and o.role.removeprefix(GROUP_KIND_PREFIX) not in self.kind_names
                ):
                    self.errors.append(f"{loc}: 없는 역할 구분입니다 ({o.role}).")
            elif "{" in o.role or "}" in o.role:
                # 서버 역할 이름 칸에는 변수를 쓰지 않는다 — 글자 그대로 찾다가 없어서 건너뛰게 된다
                self.errors.append(
                    f"{loc}: 서버 역할 이름 '{o.role}'에 변수가 있습니다. 그룹 역할을 쓰세요."
                )

    def _permissions(self, loc: str, permissions: Iterable[str]) -> None:
        unknown = sorted(set(permissions) - PERMISSION_BITS.keys())
        if unknown:
            self.errors.append(f"{loc}: 없는 권한입니다: {', '.join(unknown)}")

    def _key(self, key: str, loc: str) -> None:
        if not KEY_PATTERN.match(key):
            self.errors.append(f"{loc}: 키 형식이 올바르지 않습니다.")

    def _text(self, text: str, loc: str, label: str, per_group: bool, limit: int) -> None:
        if not text.strip() or len(text) > limit:
            self.errors.append(f"{loc} {label}: 1~{limit}자여야 합니다.")
        allowed = {*SYSTEM_NAMES, *self.user_names}
        if per_group and self.c.group_variable is not None:
            allowed.add(self.c.group_variable)
        names, problems = text_names(text)
        self.errors.extend(f"{loc} {label}: {p}" for p in problems)
        if unknown := sorted(names - allowed):
            self.errors.append(f"{loc} {label}: 쓸 수 없는 변수가 있습니다: {', '.join(unknown)}")

    def _duplicates(self, loc: str, keys: Iterable[str]) -> None:
        seen: set[str] = set()
        for key in keys:
            if key in seen:
                self.errors.append(f"{loc}: '{key}'가 중복됩니다.")
            seen.add(key)


def dangerous_grants(content: TemplateContent) -> set[tuple[str, str]]:
    """(역할 키·@group·@group:<역할 구분>·@everyone, 위험 권한) — 위험 권한을 넣거나 빼는 것은
    최고 관리자만 (G9)."""
    styles: list[tuple[str, RoleStyle]] = [(r.key, r.style) for r in content.roles]
    if content.group is not None:
        styles.append((GROUP_ROLE, content.group.role))
        styles += [(f"{GROUP_KIND_PREFIX}{k.name}", k.style) for k in content.group.role_kinds]
        for o in content.group.overrides:
            if o.role is not None:
                styles.append((f"{GROUP_ROLE}[{o.value}]", o.role))
            styles += [(f"{GROUP_KIND_PREFIX}{name}[{o.value}]", st) for name, st in o.role_kinds]
    grants = {
        (key, p) for key, style in styles for p in style.permissions if p in DANGEROUS_PERMISSIONS
    }
    grants |= {
        (EVERYONE, p) for p in content.everyone_permissions or () if p in DANGEROUS_PERMISSIONS
    }
    return grants


# ------------------------------------------------------------------ 엔티티·저장소
@dataclass(kw_only=True, eq=False)
class GuildTemplate:
    id: uuid.UUID = field(default_factory=new_id)
    bootcamp_id: uuid.UUID | None = None  # 없으면 공통 템플릿 (모든 과정)
    name: str
    description: str | None = None
    content: TemplateContent = field(default_factory=TemplateContent)
    created_at: datetime | None = None
    updated_at: datetime | None = None


class GuildTemplateRepository(Protocol):
    async def get(self, template_id: uuid.UUID) -> GuildTemplate | None: ...
    async def add(self, template: GuildTemplate) -> None: ...
    async def save(self, template: GuildTemplate) -> None: ...
    async def delete(self, template: GuildTemplate) -> None: ...
    async def search(
        self,
        *,
        visible_bootcamp_ids: frozenset[uuid.UUID] | None,
        bootcamp_id: uuid.UUID | None,
        common: bool | None,
        query: str | None = None,
        limit: int,
        offset: int,
    ) -> tuple[list[GuildTemplate], int]:
        """공통 → 과정 템플릿, 이름순. visible_bootcamp_ids가 None이면 제한 없음."""
        ...

    async def count_by_scope(
        self, *, visible_bootcamp_ids: frozenset[uuid.UUID] | None, query: str | None
    ) -> dict[str, int]:
        """범위 탭 건수 {ALL, BOOTCAMP, COMMON}: 과정·공통 필터 없이 검색·볼 범위만 (G30)."""
        ...

    async def list_for_bootcamp(self, bootcamp_id: uuid.UUID) -> list[GuildTemplate]:
        """기수에 쓸 수 있는 템플릿: 그 과정의 템플릿 → 공통 템플릿."""
        ...

    async def name_taken(
        self, bootcamp_id: uuid.UUID | None, name: str, *, exclude: uuid.UUID | None = None
    ) -> bool: ...
    async def applied_cohort_counts(
        self, template_ids: list[uuid.UUID]
    ) -> dict[uuid.UUID, int]: ...
