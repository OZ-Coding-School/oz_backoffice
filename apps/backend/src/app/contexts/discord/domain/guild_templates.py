"""기수 서버 템플릿 구성과 저장할 때 검증 (decisions G9·G18, 원본 07 문서·guild_template_content).

템플릿은 역할·카테고리·채널·채널 권한을 한 JSON(`content`)으로 둔다.
이름·주제의 변수는 메시지와 같은 한글 이름 `{기수}`(G18) — 시스템 `{과정
코드}`·`{과정명}`·`{기수}`, 사용자 변수(템플릿에 선언),
여러 개 만드는 항목에서는 그 반복의 값
(G31: 숫자 범위 '팀' → `{팀 번호}`, 값 목록 '트랙' → `{트랙}`).
항목 하나에 숫자 범위 1개 + 값 목록 1개까지 걸고, 둘 다 걸면 조합만큼 만든다.
이름에는 날짜 형식·계산·멘션을 쓸 수 없다.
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
NUMBER_SUFFIX = " 번호"  # 숫자 범위의 값 이름: '{이름} 번호'
EVERYONE = "@everyone"
KEY_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,29}$")
MAX_VARIABLES = 10
MAX_REPEAT_SETS = 10
MAX_ROLES = 50
MAX_CATEGORIES = 20
MAX_CHANNELS = 100  # 펼치기 전 (카테고리 안 + 밖)
MAX_CHANNELS_PER_CATEGORY = 50
MAX_OVERWRITES = 20
MAX_REPEAT = 20  # 숫자 범위·값 목록 하나의 개수
MAX_PER_ITEM = 50  # 항목 하나가 만드는 개수 (조합)
NUMBER_MAX = 999
LABEL_MAX = 20
NAME_MAX = 100
DISCORD_MAX_ROLES = 250
DISCORD_MAX_CHANNELS = 500
TOPIC_MAX = 1024
VALUE_MAX = 100

RepeatKind = Literal["RANGE", "LIST"]  # 숫자 범위 / 값 목록 (G31)
ChannelKind = Literal["TEXT", "VOICE"]


@dataclass(frozen=True, slots=True)
class TemplateVariable:
    """사용자 변수 — 적용할 때 값을 넣는다(기본값이 없으면 필수)."""

    name: str
    default: str | None = None


@dataclass(frozen=True, slots=True)
class RepeatSet:
    """여러 개 만들기 (G31). 숫자 범위는 기본 시작 ~ 끝, 값 목록은 기본 값들.
    이름에 넣는 값은 숫자 범위면 `{이름 번호}`, 값 목록이면 `{이름}`."""

    key: str
    label: str
    kind: RepeatKind = "RANGE"
    default_start: int = 1
    default_end: int = 1
    default_values: tuple[str, ...] = ()

    @property
    def variable(self) -> str:
        return f"{self.label}{NUMBER_SUFFIX}" if self.kind == "RANGE" else self.label


@dataclass(frozen=True, slots=True)
class Repeats:
    """항목에 건 여러 개 만들기: 숫자 범위 1개 + 값 목록 1개까지 (둘 다면 조합)."""

    range_key: str | None = None
    list_key: str | None = None

    @property
    def keys(self) -> tuple[str, ...]:
        return tuple(k for k in (self.list_key, self.range_key) if k is not None)

    def __bool__(self) -> bool:
        return bool(self.keys)


NO_REPEATS = Repeats()


@dataclass(frozen=True, slots=True)
class TemplateOverwrite:
    """역할별 채널 보기·보내기. role = 템플릿 역할 키, @everyone, 또는 서버에 있는 역할 이름."""

    role: str
    view_channel: OverwriteState = "inherit"
    send_messages: OverwriteState = "inherit"


@dataclass(frozen=True, slots=True)
class TemplateRole:
    """역할. 여러 개 만드는 역할은 역할 자체 권한만 — 카테고리·채널 권한에는 쓰지 않는다(G31).
    여러 개 만드는 카테고리·채널의 전용 역할(own_role)도 같은 모양(repeats는 항목을 따른다)."""

    key: str
    name: str
    color: str | None = None  # 없으면 서버의 색을 건드리지 않음
    hoist: bool = False
    mentionable: bool = False
    permissions: tuple[str, ...] = ()
    repeats: Repeats = NO_REPEATS


@dataclass(frozen=True, slots=True)
class TemplateChannel:
    name: str
    type: ChannelKind = "TEXT"
    topic: str | None = None  # 텍스트만, 없으면 건드리지 않음
    sync_permissions: bool = False  # 카테고리 권한을 따름
    overwrites: tuple[TemplateOverwrite, ...] = ()
    repeats: Repeats = NO_REPEATS  # 여러 개 만드는 카테고리 안 채널에는 둘 수 없음
    own_role: TemplateRole | None = None  # 항목마다 전용 역할 (여러 개 만드는 채널만)


@dataclass(frozen=True, slots=True)
class TemplateCategory:
    key: str
    name: str
    overwrites: tuple[TemplateOverwrite, ...] = ()
    channels: tuple[TemplateChannel, ...] = ()
    repeats: Repeats = NO_REPEATS
    own_role: TemplateRole | None = None  # 항목마다 전용 역할 (여러 개 만드는 카테고리만)


@dataclass(frozen=True, slots=True)
class TemplateContent:
    variables: tuple[TemplateVariable, ...] = ()
    repeat_sets: tuple[RepeatSet, ...] = ()
    roles: tuple[TemplateRole, ...] = ()  # 위가 높은 순서
    everyone_permissions: tuple[str, ...] | None = None  # 없으면 건드리지 않음
    categories: tuple[TemplateCategory, ...] = ()
    channels: tuple[TemplateChannel, ...] = ()  # 카테고리 밖 채널

    def own_roles(self) -> list[TemplateRole]:
        """카테고리·채널의 전용 역할 (구성 순서: 카테고리, 카테고리 안 채널, 카테고리 밖 채널)."""
        roles = [c.own_role for c in self.categories if c.own_role is not None]
        roles += [ch.own_role for ch in self.own_role_channels() if ch.own_role is not None]
        return roles

    def own_role_channels(self) -> list[TemplateChannel]:
        """전용 역할을 둘 수 있는 채널: 여러 개 만들지 않는 카테고리 안 채널과 카테고리 밖 채널."""
        inner = [ch for c in self.categories if not c.repeats for ch in c.channels]
        return [*inner, *self.channels]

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


def _repeats(data: dict[str, Any]) -> Repeats:
    return Repeats(range_key=data.get("range_repeat"), list_key=data.get("list_repeat"))


def _role(r: dict[str, Any]) -> TemplateRole:
    return TemplateRole(
        key=str(r["key"]),
        name=str(r["name"]),
        color=r.get("color"),
        hoist=bool(r.get("hoist", False)),
        mentionable=bool(r.get("mentionable", False)),
        permissions=tuple(r.get("permissions") or ()),
        repeats=_repeats(r),
    )


def _own_role(data: dict[str, Any] | None) -> TemplateRole | None:
    return _role(data) if data else None


def _channel(c: dict[str, Any]) -> TemplateChannel:
    return TemplateChannel(
        name=str(c["name"]),
        type=c.get("type", "TEXT"),
        topic=c.get("topic"),
        sync_permissions=bool(c.get("sync_permissions", False)),
        overwrites=_overwrites(c.get("overwrites")),
        repeats=_repeats(c),
        own_role=_own_role(c.get("own_role")),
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
                kind=r.get("kind", "RANGE"),
                default_start=int(r.get("default_start", 1)),
                default_end=int(r.get("default_end", 1)),
                default_values=tuple(str(v) for v in r.get("default_values") or []),
            )
            for r in data.get("repeat_sets") or []
        ),
        roles=tuple(_role(r) for r in data.get("roles") or []),
        everyone_permissions=tuple(everyone) if everyone is not None else None,
        categories=tuple(
            TemplateCategory(
                key=str(c["key"]),
                name=str(c["name"]),
                overwrites=_overwrites(c.get("overwrites")),
                channels=tuple(_channel(ch) for ch in c.get("channels") or []),
                repeats=_repeats(c),
                own_role=_own_role(c.get("own_role")),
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


def _repeats_json(repeats: Repeats) -> dict[str, Any]:
    return {"range_repeat": repeats.range_key, "list_repeat": repeats.list_key}


def _role_json(r: TemplateRole) -> dict[str, Any]:
    return {
        "key": r.key,
        "name": r.name,
        "color": r.color,
        "hoist": r.hoist,
        "mentionable": r.mentionable,
        "permissions": list(r.permissions),
        **_repeats_json(r.repeats),
    }


def _own_role_json(r: TemplateRole | None) -> dict[str, Any] | None:
    if r is None:
        return None
    data = _role_json(r)
    # 전용 역할은 항목의 여러 개 만들기를 따른다
    del data["range_repeat"], data["list_repeat"]
    return data


def _channel_json(c: TemplateChannel) -> dict[str, Any]:
    return {
        "name": c.name,
        "type": c.type,
        "topic": c.topic,
        "sync_permissions": c.sync_permissions,
        "overwrites": _overwrites_json(c.overwrites),
        **_repeats_json(c.repeats),
        "own_role": _own_role_json(c.own_role),
    }


def content_to_json(content: TemplateContent) -> dict[str, Any]:
    return {
        "variables": [{"name": v.name, "default": v.default} for v in content.variables],
        "repeat_sets": [
            {
                "key": r.key,
                "label": r.label,
                "kind": r.kind,
                "default_start": r.default_start,
                "default_end": r.default_end,
                "default_values": list(r.default_values),
            }
            for r in content.repeat_sets
        ],
        "roles": [_role_json(r) for r in content.roles],
        "everyone_permissions": list(content.everyone_permissions)
        if content.everyone_permissions is not None
        else None,
        "categories": [
            {
                "key": c.key,
                "name": c.name,
                "overwrites": _overwrites_json(c.overwrites),
                "channels": [_channel_json(ch) for ch in c.channels],
                **_repeats_json(c.repeats),
                "own_role": _own_role_json(c.own_role),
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


def repeat_size(repeat_set: RepeatSet) -> int:
    """기본값으로 만드는 개수."""
    if repeat_set.kind == "RANGE":
        return max(0, repeat_set.default_end - repeat_set.default_start + 1)
    return len(repeat_set.default_values)


def size_errors(content: TemplateContent, sizes: dict[str, int]) -> list[str]:
    """여러 개 만들기마다 개수(`sizes`)로 펼쳤을 때 한도를 넘는 곳 (G31):
    항목 하나 50개, 역할 250 · 채널(카테고리 포함) 500 · 카테고리당 채널 50."""
    errors: list[str] = []

    def times(repeats: Repeats) -> int:
        n = 1
        for key in repeats.keys:
            n *= sizes.get(key, 0)
        return n

    def item(label: str, repeats: Repeats) -> int:
        n = times(repeats)
        if repeats and n > MAX_PER_ITEM:
            errors.append(f"{label}: 한 항목은 {MAX_PER_ITEM}개까지 만들 수 있습니다 ({n}개).")
        return n

    roles = sum(item(f"역할 '{r.name}'", r.repeats) for r in content.roles)
    channels = 0
    for c in content.categories:
        n = item(f"카테고리 '{c.name}'", c.repeats)
        if c.own_role is not None:
            roles += n
        inner = len(c.channels)
        if inner > MAX_CHANNELS_PER_CATEGORY:
            errors.append(
                f"카테고리 '{c.name}': 채널은 {MAX_CHANNELS_PER_CATEGORY}개까지입니다 ({inner}개)."
            )
        channels += n * (1 + inner)
    for ch in content.channels:
        n = item(f"채널 '{ch.name}'", ch.repeats)
        if ch.own_role is not None:
            roles += n
        channels += n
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


def validate_content(content: TemplateContent) -> list[str]:
    """구성 규칙을 어긴 곳의 문장들 (원본 규칙, G18 변수 문법, G31 여러 개 만들기)."""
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
        self._limit("여러 개 만들기", len(c.repeat_sets), MAX_REPEAT_SETS)
        self._limit("역할", len(c.roles), MAX_ROLES)
        self._limit("카테고리", len(c.categories), MAX_CATEGORIES)
        self._variables()
        self._repeat_sets()
        self._duplicates("역할", [r.key for r in [*c.roles, *c.own_roles()]])
        self._roles()
        self._permissions("@everyone 권한", c.everyone_permissions or ())
        self._categories()
        for index, channel in enumerate(c.channels):
            self._channel(channel, f"카테고리 밖 채널 {index + 1}번째 '{channel.name}'", None)
        total = c.counts["channels"]
        if total > MAX_CHANNELS:
            self.errors.append(f"채널은 {MAX_CHANNELS}개까지 둘 수 있습니다 (현재 {total}개).")
        if not self.errors:
            self.errors.extend(size_errors(c, {s.key: repeat_size(s) for s in c.repeat_sets}))
        return self.errors

    def _limit(self, label: str, count: int, limit: int) -> None:
        if count > limit:
            self.errors.append(f"{label}은(는) {limit}개까지 둘 수 있습니다.")

    def _variables(self) -> None:
        self._duplicates("사용자 변수", [v.name for v in self.c.variables])
        for v in self.c.variables:
            if (problem := name_error(v.name)) is not None:
                self.errors.append(f"사용자 변수: {problem}")
            if v.name in SYSTEM_NAMES:
                self.errors.append(
                    f"사용자 변수 '{v.name}': 시스템 변수와 같은 이름은 쓸 수 없습니다."
                )
            if v.default is not None and len(v.default) > VALUE_MAX:
                self.errors.append(f"사용자 변수 '{v.name}': 기본값은 {VALUE_MAX}자까지입니다.")

    def _repeat_sets(self) -> None:
        self._duplicates("여러 개 만들기", [s.key for s in self.c.repeat_sets])
        self._duplicates("여러 개 만들기 값 이름", [s.variable for s in self.c.repeat_sets])
        for s in self.c.repeat_sets:
            loc = f"여러 개 만들기 '{s.label}'"
            if not KEY_PATTERN.match(s.key):
                self.errors.append(f"{loc}: 키 형식이 올바르지 않습니다.")
            if len(s.label) > LABEL_MAX:
                self.errors.append(f"{loc}: 이름은 {LABEL_MAX}자까지입니다.")
            if (problem := name_error(s.variable)) is not None:
                self.errors.append(f"{loc}: {problem}")
            if s.variable in SYSTEM_NAMES or s.variable in self.user_names:
                self.errors.append(
                    f"{loc}: 값 이름 '{s.variable}'이 시스템 변수·사용자 변수와 같습니다."
                )
            if s.kind == "RANGE":
                if s.default_values:
                    self.errors.append(f"{loc}: 숫자 범위에는 값 목록을 둘 수 없습니다.")
                if not 1 <= s.default_start <= s.default_end <= NUMBER_MAX:
                    self.errors.append(
                        f"{loc}: 기본 범위는 1~{NUMBER_MAX} 안에서 시작 ≤ 끝이어야 합니다."
                    )
                elif s.default_end - s.default_start + 1 > MAX_REPEAT:
                    self.errors.append(f"{loc}: 기본 범위는 {MAX_REPEAT}개까지입니다.")
            else:
                if len(s.default_values) > MAX_REPEAT:
                    self.errors.append(f"{loc}: 값은 {MAX_REPEAT}개까지입니다.")
                for value in s.default_values:
                    if not value.strip() or len(value) > VALUE_MAX:
                        self.errors.append(f"{loc}: 값은 1~{VALUE_MAX}자여야 합니다.")
                        break
                self._duplicates(f"{loc} 값", list(s.default_values))

    def _item_repeats(self, repeats: Repeats, loc: str) -> list[RepeatSet]:
        """항목에 건 여러 개 만들기 (숫자 범위·값 목록 각각 맞는 방식인지)."""
        found: list[RepeatSet] = []
        for key, kind in ((repeats.list_key, "LIST"), (repeats.range_key, "RANGE")):
            if key is None:
                continue
            s = self.sets.get(key)
            if s is None:
                self.errors.append(f"{loc}: 없는 여러 개 만들기입니다 ({key}).")
            elif s.kind != kind:
                label = "숫자 범위" if kind == "RANGE" else "값 목록"
                self.errors.append(f"{loc}: '{s.label}'은(는) {label} 칸에 걸 수 없습니다.")
            else:
                found.append(s)
        return found

    def _needs_values(self, text: str, sets: Sequence[RepeatSet], loc: str) -> None:
        names, _ = text_names(text)
        missing = [s.variable for s in sets if s.variable not in names]
        if missing:
            listed = ", ".join(f"{{{m}}}" for m in missing)
            self.errors.append(f"{loc}: 여러 개 만드는 항목은 이름에 {listed}이(가) 있어야 합니다.")

    def _role(self, role: TemplateRole, loc: str, sets: Sequence[RepeatSet]) -> None:
        self._key(role.key, loc)
        self._text(role.name, loc, "이름", sets, NAME_MAX)
        if sets:
            self._needs_values(role.name, sets, loc)
        if role.color is not None and not re.fullmatch(r"#[0-9A-Fa-f]{6}", role.color):
            self.errors.append(f"{loc}: 색은 #RRGGBB 형식입니다.")
        self._permissions(loc, role.permissions)

    def _roles(self) -> None:
        for index, role in enumerate(self.c.roles):
            loc = f"역할 {index + 1}번째 '{role.name}'"
            self._role(role, loc, self._item_repeats(role.repeats, loc))

    def _own_role(self, owner: TemplateRole | None, sets: Sequence[RepeatSet], loc: str) -> None:
        if owner is None:
            return
        if not sets:
            self.errors.append(f"{loc}: 전용 역할은 여러 개 만드는 항목에만 둘 수 있습니다.")
            return
        self._role(owner, f"{loc} 전용 역할 '{owner.name}'", sets)

    def _categories(self) -> None:
        self._duplicates("카테고리", [c.key for c in self.c.categories])
        for index, category in enumerate(self.c.categories):
            loc = f"카테고리 {index + 1}번째 '{category.name}'"
            self._key(category.key, loc)
            sets = self._item_repeats(category.repeats, loc)
            self._text(category.name, loc, "이름", sets, NAME_MAX)
            if sets:
                self._needs_values(category.name, sets, loc)
            self._own_role(category.own_role, sets, loc)
            own = {category.own_role.key} if category.own_role else set()
            self._overwrites(category.overwrites, loc, own)
            if len(category.channels) > MAX_CHANNELS_PER_CATEGORY:
                self.errors.append(f"{loc}: 채널은 {MAX_CHANNELS_PER_CATEGORY}개까지입니다.")
            for ci, channel in enumerate(category.channels):
                self._channel(channel, f"{loc} 채널 {ci + 1}번째 '{channel.name}'", category, sets)

    def _channel(
        self,
        channel: TemplateChannel,
        loc: str,
        category: TemplateCategory | None,
        parent_sets: Sequence[RepeatSet] = (),
    ) -> None:
        inherited = category is not None and bool(category.repeats)
        if inherited and (channel.repeats or channel.own_role is not None):
            self.errors.append(
                f"{loc}: 여러 개 만드는 카테고리 안의 채널은 카테고리를 따라 만들어지므로 "
                f"따로 여러 개 만들기·전용 역할을 둘 수 없습니다."
            )
        own_sets = self._item_repeats(channel.repeats, loc) if not inherited else []
        sets = list(parent_sets) if inherited else own_sets
        self._text(channel.name, loc, "이름", sets, NAME_MAX)
        if channel.topic is not None:
            if channel.type != "TEXT":
                self.errors.append(f"{loc}: 음성 채널에는 주제를 둘 수 없습니다.")
            self._text(channel.topic, loc, "주제", sets, TOPIC_MAX)
        if own_sets:
            self._needs_values(channel.name, own_sets, loc)
        if not inherited:
            self._own_role(channel.own_role, own_sets, loc)
        if channel.sync_permissions:
            if category is None:
                self.errors.append(f"{loc}: 카테고리 밖 채널은 카테고리 권한을 따를 수 없습니다.")
            if channel.overwrites:
                self.errors.append(
                    f"{loc}: 카테고리 권한을 따르는 채널에는 역할별 권한을 따로 둘 수 없습니다."
                )
        own: set[str] = set()
        if channel.own_role is not None and not inherited:
            own.add(channel.own_role.key)
        if inherited and category is not None and category.own_role is not None:
            own.add(category.own_role.key)
        self._overwrites(channel.overwrites, loc, own)

    def _overwrites(self, overwrites: Sequence[TemplateOverwrite], loc: str, own: set[str]) -> None:
        """권한에 고를 수 있는 역할: @everyone · 하나씩 만드는 역할 · 그 항목(또는 상위
        카테고리)의 전용 역할 · 서버 역할 이름 (G31)."""
        if len(overwrites) > MAX_OVERWRITES:
            self.errors.append(f"{loc}: 역할별 권한은 {MAX_OVERWRITES}개까지입니다.")
        self._duplicates(f"{loc} 역할별 권한", [o.role for o in overwrites])
        own_keys = {r.key for r in self.c.own_roles()}
        for o in overwrites:
            if o.role == EVERYONE or o.role in own:
                continue
            role = self.roles.get(o.role)
            if role is not None:
                if role.repeats:
                    self.errors.append(
                        f"{loc}: 여러 개 만드는 역할 '{role.name}'은 카테고리·채널 권한에 쓸 수 "
                        f"없습니다. 카테고리·채널의 전용 역할을 쓰세요."
                    )
                continue
            if o.role in own_keys:
                self.errors.append(f"{loc}: 다른 항목의 전용 역할은 권한에 쓸 수 없습니다.")
            elif "{" in o.role or "}" in o.role:
                # 서버 역할 이름 칸에는 변수를 쓰지 않는다 — 글자 그대로 찾다가 없어서 건너뛰게 된다
                self.errors.append(
                    f"{loc}: 서버 역할 이름 '{o.role}'에 변수가 있습니다. 변수가 들어간 역할은 "
                    f"전용 역할로 만드세요."
                )

    def _permissions(self, loc: str, permissions: Iterable[str]) -> None:
        unknown = sorted(set(permissions) - PERMISSION_BITS.keys())
        if unknown:
            self.errors.append(f"{loc}: 없는 권한입니다: {', '.join(unknown)}")

    def _key(self, key: str, loc: str) -> None:
        if not KEY_PATTERN.match(key):
            self.errors.append(f"{loc}: 키 형식이 올바르지 않습니다.")

    def _text(self, text: str, loc: str, label: str, sets: Sequence[RepeatSet], limit: int) -> None:
        if not text.strip() or len(text) > limit:
            self.errors.append(f"{loc} {label}: 1~{limit}자여야 합니다.")
        allowed = {*SYSTEM_NAMES, *self.user_names, *(s.variable for s in sets)}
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
    """(역할 키 또는 @everyone, 위험 권한) — 위험 권한을 넣거나 빼는 것은 최고 관리자만 (G9).
    카테고리·채널의 전용 역할도 포함한다 (G31)."""
    grants = {
        (role.key, p)
        for role in (*content.roles, *content.own_roles())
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
