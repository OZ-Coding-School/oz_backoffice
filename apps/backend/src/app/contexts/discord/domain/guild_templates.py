"""기수 서버 템플릿 구성과 저장할 때 검증 (decisions G9·G18, 원본 07 문서·guild_template_content).

템플릿은 역할·카테고리·채널·채널 권한을 한 JSON(`content`)으로 둔다.
이름·주제의 변수는 메시지와 같은 한글 이름 `{기수}`(G18) — 시스템 `{과정
코드}`·`{과정명}`·`{기수}`, 사용자 변수(템플릿에 선언),
반복 항목에서는 `{번호}`와 반복 기준 변수. 이름에는 날짜 형식·계산·멘션을 쓸 수 없다.
항목을 가리키는 키(역할·카테고리·반복 기준)는 화면이 만드는 영문 키라 이름과 따로 둔다.
"""

import re
import uuid
from collections.abc import Iterable, Sequence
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
REPEAT_NUMBER = "번호"
EVERYONE = "@everyone"
KEY_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,29}$")
MAX_VARIABLES = 10
MAX_REPEAT_SETS = 10
MAX_REPEAT_VARIABLES = 5
MAX_ROLES = 50
MAX_CATEGORIES = 20
MAX_CHANNELS = 100  # 펼치기 전 (카테고리 안 + 밖)
MAX_CHANNELS_PER_CATEGORY = 50
MAX_OVERWRITES = 20
MAX_REPEAT = 20  # 기준당 반복 수
NAME_MAX = 100
TOPIC_MAX = 1024
VALUE_MAX = 100

RepeatInput = Literal["COUNT", "NAMES"]  # 개수 반복 / 목록 적용
ChannelKind = Literal["TEXT", "VOICE"]


@dataclass(frozen=True, slots=True)
class TemplateVariable:
    """사용자 변수 — 적용할 때 값을 넣는다(기본값이 없으면 필수)."""

    name: str
    default: str | None = None


@dataclass(frozen=True, slots=True)
class RepeatSet:
    """반복 기준 — 같은 기준을 고른 역할·카테고리·채널이 같은 번호(행)로 함께 반복된다."""

    key: str
    label: str
    input: RepeatInput = "COUNT"
    default_count: int = 1
    variables: tuple[str, ...] = ()  # 목록 적용 기준의 변수 이름


@dataclass(frozen=True, slots=True)
class TemplateOverwrite:
    """역할별 채널 보기·보내기. role = 템플릿 역할 키, @everyone, 또는 서버에 있는 역할 이름."""

    role: str
    view_channel: OverwriteState = "inherit"
    send_messages: OverwriteState = "inherit"


@dataclass(frozen=True, slots=True)
class TemplateRole:
    key: str
    name: str
    color: str | None = None  # 없으면 서버의 색을 건드리지 않음
    hoist: bool = False
    mentionable: bool = False
    permissions: tuple[str, ...] = ()
    repeat: str | None = None


@dataclass(frozen=True, slots=True)
class TemplateChannel:
    name: str
    type: ChannelKind = "TEXT"
    topic: str | None = None  # 텍스트만, 없으면 건드리지 않음
    sync_permissions: bool = False  # 카테고리 권한을 따름
    overwrites: tuple[TemplateOverwrite, ...] = ()
    repeat: str | None = None  # 반복 카테고리 안 채널에는 둘 수 없음


@dataclass(frozen=True, slots=True)
class TemplateCategory:
    key: str
    name: str
    overwrites: tuple[TemplateOverwrite, ...] = ()
    channels: tuple[TemplateChannel, ...] = ()
    repeat: str | None = None


@dataclass(frozen=True, slots=True)
class TemplateContent:
    variables: tuple[TemplateVariable, ...] = ()
    repeat_sets: tuple[RepeatSet, ...] = ()
    roles: tuple[TemplateRole, ...] = ()  # 위가 높은 순서
    everyone_permissions: tuple[str, ...] | None = None  # 없으면 건드리지 않음
    categories: tuple[TemplateCategory, ...] = ()
    channels: tuple[TemplateChannel, ...] = ()  # 카테고리 밖 채널

    @property
    def counts(self) -> dict[str, int]:
        return {
            "roles": len(self.roles),
            "categories": len(self.categories),
            "channels": len(self.channels) + sum(len(c.channels) for c in self.categories),
            "repeat_sets": len(self.repeat_sets),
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


def _channel(c: dict[str, Any]) -> TemplateChannel:
    return TemplateChannel(
        name=str(c["name"]),
        type=c.get("type", "TEXT"),
        topic=c.get("topic"),
        sync_permissions=bool(c.get("sync_permissions", False)),
        overwrites=_overwrites(c.get("overwrites")),
        repeat=c.get("repeat"),
    )


def content_from_json(data: dict[str, Any]) -> TemplateContent:
    everyone = data.get("everyone_permissions")
    return TemplateContent(
        variables=tuple(
            TemplateVariable(name=str(v["name"]), default=v.get("default"))
            for v in data.get("variables") or []
        ),
        repeat_sets=tuple(
            RepeatSet(
                key=str(r["key"]),
                label=str(r["label"]),
                input=r.get("input", "COUNT"),
                default_count=int(r.get("default_count", 1)),
                variables=tuple(str(v) for v in r.get("variables") or []),
            )
            for r in data.get("repeat_sets") or []
        ),
        roles=tuple(
            TemplateRole(
                key=str(r["key"]),
                name=str(r["name"]),
                color=r.get("color"),
                hoist=bool(r.get("hoist", False)),
                mentionable=bool(r.get("mentionable", False)),
                permissions=tuple(r.get("permissions") or ()),
                repeat=r.get("repeat"),
            )
            for r in data.get("roles") or []
        ),
        everyone_permissions=tuple(everyone) if everyone is not None else None,
        categories=tuple(
            TemplateCategory(
                key=str(c["key"]),
                name=str(c["name"]),
                overwrites=_overwrites(c.get("overwrites")),
                channels=tuple(_channel(ch) for ch in c.get("channels") or []),
                repeat=c.get("repeat"),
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


def _channel_json(c: TemplateChannel) -> dict[str, Any]:
    return {
        "name": c.name,
        "type": c.type,
        "topic": c.topic,
        "sync_permissions": c.sync_permissions,
        "overwrites": _overwrites_json(c.overwrites),
        "repeat": c.repeat,
    }


def content_to_json(content: TemplateContent) -> dict[str, Any]:
    return {
        "variables": [{"name": v.name, "default": v.default} for v in content.variables],
        "repeat_sets": [
            {
                "key": r.key,
                "label": r.label,
                "input": r.input,
                "default_count": r.default_count,
                "variables": list(r.variables),
            }
            for r in content.repeat_sets
        ],
        "roles": [
            {
                "key": r.key,
                "name": r.name,
                "color": r.color,
                "hoist": r.hoist,
                "mentionable": r.mentionable,
                "permissions": list(r.permissions),
                "repeat": r.repeat,
            }
            for r in content.roles
        ],
        "everyone_permissions": list(content.everyone_permissions)
        if content.everyone_permissions is not None
        else None,
        "categories": [
            {
                "key": c.key,
                "name": c.name,
                "overwrites": _overwrites_json(c.overwrites),
                "channels": [_channel_json(ch) for ch in c.channels],
                "repeat": c.repeat,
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


def has_repeat_variable(text: str, repeat_set: RepeatSet) -> bool:
    names, _ = text_names(text)
    return bool(names & {REPEAT_NUMBER, *repeat_set.variables})


def validate_content(content: TemplateContent) -> list[str]:
    """구성 규칙을 어긴 곳의 문장들 (원본 규칙, G18 변수 문법)."""
    return _Validator(content).run()


class _Validator:
    def __init__(self, content: TemplateContent) -> None:
        self.c = content
        self.errors: list[str] = []
        self.user_names = {v.name for v in content.variables}
        self.sets = {s.key: s for s in content.repeat_sets}
        self.roles = {r.key: r for r in content.roles}

    def run(self) -> list[str]:
        c = self.c
        self._limit("사용자 변수", len(c.variables), MAX_VARIABLES)
        self._limit("반복 기준", len(c.repeat_sets), MAX_REPEAT_SETS)
        self._limit("역할", len(c.roles), MAX_ROLES)
        self._limit("카테고리", len(c.categories), MAX_CATEGORIES)
        self._variables()
        self._repeat_sets()
        self._roles()
        self._permissions("@everyone 권한", c.everyone_permissions or ())
        self._categories()
        for index, channel in enumerate(c.channels):
            self._channel(channel, f"카테고리 밖 채널 {index + 1}번째 '{channel.name}'", None, None)
        total = c.counts["channels"]
        if total > MAX_CHANNELS:
            self.errors.append(f"채널은 {MAX_CHANNELS}개까지 둘 수 있습니다 (현재 {total}개).")
        return self.errors

    def _limit(self, label: str, count: int, limit: int) -> None:
        if count > limit:
            self.errors.append(f"{label}은(는) {limit}개까지 둘 수 있습니다.")

    def _variables(self) -> None:
        self._duplicates("사용자 변수", [v.name for v in self.c.variables])
        for v in self.c.variables:
            if (problem := name_error(v.name)) is not None:
                self.errors.append(f"사용자 변수: {problem}")
            if v.name in (*SYSTEM_NAMES, REPEAT_NUMBER):
                self.errors.append(
                    f"사용자 변수 '{v.name}': 시스템 변수·{{번호}}와 같은 이름은 쓸 수 없습니다."
                )
            if v.default is not None and len(v.default) > VALUE_MAX:
                self.errors.append(f"사용자 변수 '{v.name}': 기본값은 {VALUE_MAX}자까지입니다.")

    def _repeat_sets(self) -> None:
        self._duplicates("반복 기준", [s.key for s in self.c.repeat_sets])
        for s in self.c.repeat_sets:
            loc = f"반복 기준 '{s.label}'"
            if not KEY_PATTERN.match(s.key):
                self.errors.append(f"{loc}: 키 형식이 올바르지 않습니다.")
            if not 0 <= s.default_count <= MAX_REPEAT:
                self.errors.append(f"{loc}: 기본 개수는 0~{MAX_REPEAT}입니다.")
            if s.input == "COUNT" and s.variables:
                self.errors.append(
                    f"{loc}: 개수 반복은 {{번호}}만 씁니다. 기준 변수는 목록 적용에서 추가합니다."
                )
            if s.input == "NAMES" and not s.variables:
                self.errors.append(f"{loc}: 목록 적용에는 기준 변수가 하나 이상 필요합니다.")
            if len(s.variables) > MAX_REPEAT_VARIABLES:
                self.errors.append(f"{loc}: 기준 변수는 {MAX_REPEAT_VARIABLES}개까지입니다.")
            self._duplicates(f"{loc} 변수", list(s.variables))
            for name in s.variables:
                if (problem := name_error(name)) is not None:
                    self.errors.append(f"{loc}: {problem}")
                if name in (*SYSTEM_NAMES, REPEAT_NUMBER) or name in self.user_names:
                    self.errors.append(
                        f"{loc} 변수 '{name}': 시스템 변수·{{번호}}·사용자 변수와 같은 이름은 쓸 "
                        f"수 없습니다."
                    )

    def _roles(self) -> None:
        self._duplicates("역할", [r.key for r in self.c.roles])
        for index, role in enumerate(self.c.roles):
            loc = f"역할 {index + 1}번째 '{role.name}'"
            self._key(role.key, loc)
            repeat_set = self._repeat_set(role.repeat, loc)
            self._text(role.name, loc, "이름", repeat_set, NAME_MAX)
            if repeat_set is not None and not has_repeat_variable(role.name, repeat_set):
                self.errors.append(
                    f"{loc}: 반복 역할은 이름에 반복 변수({{번호}} 또는 기준 변수)가 있어야 합니다."
                )
            if role.color is not None and not re.fullmatch(r"#[0-9A-Fa-f]{6}", role.color):
                self.errors.append(f"{loc}: 색은 #RRGGBB 형식입니다.")
            self._permissions(loc, role.permissions)

    def _categories(self) -> None:
        self._duplicates("카테고리", [c.key for c in self.c.categories])
        for index, category in enumerate(self.c.categories):
            loc = f"카테고리 {index + 1}번째 '{category.name}'"
            self._key(category.key, loc)
            repeat_set = self._repeat_set(category.repeat, loc)
            self._text(category.name, loc, "이름", repeat_set, NAME_MAX)
            if repeat_set is not None and not has_repeat_variable(category.name, repeat_set):
                self.errors.append(
                    f"{loc}: 반복 카테고리는 이름에 반복 변수({{번호}} 또는 기준 변수)가 있어야 "
                    f"합니다."
                )
            self._overwrites(category.overwrites, loc, repeat_set)
            if len(category.channels) > MAX_CHANNELS_PER_CATEGORY:
                self.errors.append(f"{loc}: 채널은 {MAX_CHANNELS_PER_CATEGORY}개까지입니다.")
            for ci, channel in enumerate(category.channels):
                self._channel(
                    channel, f"{loc} 채널 {ci + 1}번째 '{channel.name}'", category.key, repeat_set
                )

    def _channel(
        self, channel: TemplateChannel, loc: str, category_key: str | None, parent: RepeatSet | None
    ) -> None:
        if parent is not None and channel.repeat is not None:
            self.errors.append(
                f"{loc}: 반복 카테고리 안의 채널은 카테고리와 함께 반복되므로 따로 반복할 수 "
                f"없습니다."
            )
        own = self._repeat_set(channel.repeat, loc) if parent is None else None
        repeat_set = parent or own
        self._text(channel.name, loc, "이름", repeat_set, NAME_MAX)
        if channel.topic is not None:
            if channel.type != "TEXT":
                self.errors.append(f"{loc}: 음성 채널에는 주제를 둘 수 없습니다.")
            self._text(channel.topic, loc, "주제", repeat_set, TOPIC_MAX)
        if own is not None and not has_repeat_variable(channel.name, own):
            self.errors.append(
                f"{loc}: 혼자 반복하는 채널은 이름에 반복 변수({{번호}} 또는 기준 변수)가 있어야 "
                f"합니다."
            )
        if channel.sync_permissions:
            if category_key is None:
                self.errors.append(f"{loc}: 카테고리 밖 채널은 카테고리 권한을 따를 수 없습니다.")
            if channel.overwrites:
                self.errors.append(
                    f"{loc}: 카테고리 권한을 따르는 채널에는 역할별 권한을 따로 둘 수 없습니다."
                )
        self._overwrites(channel.overwrites, loc, repeat_set)

    def _overwrites(
        self, overwrites: Sequence[TemplateOverwrite], loc: str, repeat_set: RepeatSet | None
    ) -> None:
        if len(overwrites) > MAX_OVERWRITES:
            self.errors.append(f"{loc}: 역할별 권한은 {MAX_OVERWRITES}개까지입니다.")
        self._duplicates(f"{loc} 역할별 권한", [o.role for o in overwrites])
        for o in overwrites:
            role = self.roles.get(o.role)
            if role is None and o.role != EVERYONE and ("{" in o.role or "}" in o.role):
                # 서버 역할 이름 칸에는 변수를 쓰지 않는다 — 글자 그대로 찾다가 없어서 건너뛰게 된다
                self.errors.append(
                    f"{loc}: 서버 역할 이름 '{o.role}'에 변수가 있습니다. 변수가 들어간 역할은 "
                    f"템플릿 역할로 "
                    "추가하고(반복이면 '반복으로 만들기') 권한에서 고르세요."
                )
                continue
            if role is None or role.repeat is None:
                continue
            if repeat_set is None or role.repeat != repeat_set.key:
                label = self.sets[role.repeat].label if role.repeat in self.sets else role.repeat
                self.errors.append(
                    f"{loc}: 반복 역할 '{role.name}'은 같은 반복 기준('{label}')의 항목에서만 "
                    f"권한을 줄 수 있습니다."
                )

    def _permissions(self, loc: str, permissions: Iterable[str]) -> None:
        unknown = sorted(set(permissions) - PERMISSION_BITS.keys())
        if unknown:
            self.errors.append(f"{loc}: 없는 권한입니다: {', '.join(unknown)}")

    def _repeat_set(self, key: str | None, loc: str) -> RepeatSet | None:
        if key is None:
            return None
        found = self.sets.get(key)
        if found is None:
            self.errors.append(f"{loc}: 없는 반복 기준입니다 ({key}).")
        return found

    def _key(self, key: str, loc: str) -> None:
        if not KEY_PATTERN.match(key):
            self.errors.append(f"{loc}: 키 형식이 올바르지 않습니다.")

    def _text(
        self, text: str, loc: str, label: str, repeat_set: RepeatSet | None, limit: int
    ) -> None:
        if not text.strip() or len(text) > limit:
            self.errors.append(f"{loc} {label}: 1~{limit}자여야 합니다.")
        allowed = {*SYSTEM_NAMES, *self.user_names}
        if repeat_set is not None:
            allowed |= {REPEAT_NUMBER, *repeat_set.variables}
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
    """(역할 키 또는 @everyone, 위험 권한) — 위험 권한을 넣거나 빼는 것은 최고 관리자만 (G9)."""
    grants = {
        (role.key, p)
        for role in content.roles
        for p in role.permissions
        if p in DANGEROUS_PERMISSIONS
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
