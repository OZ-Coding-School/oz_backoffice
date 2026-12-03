"""Discord 권한 비트·채널 종류와 덮어쓰기 병합 (원본 discord_permissions, 계획 DB-4).

https://discord.com/developers/docs/topics/permissions
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

from app.contexts.discord.domain.guilds import Overwrite


class DiscordPermission(StrEnum):
    """화면이 다루는 역할 권한 (값은 Discord 권한 이름)."""

    CREATE_INSTANT_INVITE = "CREATE_INSTANT_INVITE"
    KICK_MEMBERS = "KICK_MEMBERS"
    BAN_MEMBERS = "BAN_MEMBERS"
    ADMINISTRATOR = "ADMINISTRATOR"
    MANAGE_CHANNELS = "MANAGE_CHANNELS"
    MANAGE_GUILD = "MANAGE_GUILD"
    ADD_REACTIONS = "ADD_REACTIONS"
    VIEW_AUDIT_LOG = "VIEW_AUDIT_LOG"
    PRIORITY_SPEAKER = "PRIORITY_SPEAKER"
    STREAM = "STREAM"
    VIEW_CHANNEL = "VIEW_CHANNEL"
    SEND_MESSAGES = "SEND_MESSAGES"
    SEND_TTS_MESSAGES = "SEND_TTS_MESSAGES"
    MANAGE_MESSAGES = "MANAGE_MESSAGES"
    EMBED_LINKS = "EMBED_LINKS"
    ATTACH_FILES = "ATTACH_FILES"
    READ_MESSAGE_HISTORY = "READ_MESSAGE_HISTORY"
    MENTION_EVERYONE = "MENTION_EVERYONE"
    USE_EXTERNAL_EMOJIS = "USE_EXTERNAL_EMOJIS"
    CONNECT = "CONNECT"
    SPEAK = "SPEAK"
    MUTE_MEMBERS = "MUTE_MEMBERS"
    DEAFEN_MEMBERS = "DEAFEN_MEMBERS"
    MOVE_MEMBERS = "MOVE_MEMBERS"
    CHANGE_NICKNAME = "CHANGE_NICKNAME"
    MANAGE_NICKNAMES = "MANAGE_NICKNAMES"
    MANAGE_ROLES = "MANAGE_ROLES"
    MANAGE_WEBHOOKS = "MANAGE_WEBHOOKS"
    MANAGE_GUILD_EXPRESSIONS = "MANAGE_GUILD_EXPRESSIONS"
    MANAGE_THREADS = "MANAGE_THREADS"
    CREATE_PUBLIC_THREADS = "CREATE_PUBLIC_THREADS"
    SEND_MESSAGES_IN_THREADS = "SEND_MESSAGES_IN_THREADS"
    MODERATE_MEMBERS = "MODERATE_MEMBERS"


PERMISSION_BITS: dict[str, int] = {
    "CREATE_INSTANT_INVITE": 1 << 0,
    "KICK_MEMBERS": 1 << 1,
    "BAN_MEMBERS": 1 << 2,
    "ADMINISTRATOR": 1 << 3,
    "MANAGE_CHANNELS": 1 << 4,
    "MANAGE_GUILD": 1 << 5,
    "ADD_REACTIONS": 1 << 6,
    "VIEW_AUDIT_LOG": 1 << 7,
    "PRIORITY_SPEAKER": 1 << 8,
    "STREAM": 1 << 9,
    "VIEW_CHANNEL": 1 << 10,
    "SEND_MESSAGES": 1 << 11,
    "SEND_TTS_MESSAGES": 1 << 12,
    "MANAGE_MESSAGES": 1 << 13,
    "EMBED_LINKS": 1 << 14,
    "ATTACH_FILES": 1 << 15,
    "READ_MESSAGE_HISTORY": 1 << 16,
    "MENTION_EVERYONE": 1 << 17,
    "USE_EXTERNAL_EMOJIS": 1 << 18,
    "CONNECT": 1 << 20,
    "SPEAK": 1 << 21,
    "MUTE_MEMBERS": 1 << 22,
    "DEAFEN_MEMBERS": 1 << 23,
    "MOVE_MEMBERS": 1 << 24,
    "CHANGE_NICKNAME": 1 << 26,
    "MANAGE_NICKNAMES": 1 << 27,
    "MANAGE_ROLES": 1 << 28,
    "MANAGE_WEBHOOKS": 1 << 29,
    "MANAGE_GUILD_EXPRESSIONS": 1 << 30,
    "MANAGE_THREADS": 1 << 34,
    "CREATE_PUBLIC_THREADS": 1 << 35,
    "SEND_MESSAGES_IN_THREADS": 1 << 38,
    "MODERATE_MEMBERS": 1 << 40,
}
KNOWN_PERMISSIONS_MASK = sum(PERMISSION_BITS.values())

# 서버 전체에 영향을 주는 권한 — 붙이거나 떼는 것은 최고 관리자만 (G9, 원본 '어드민만')
DANGEROUS_PERMISSIONS = frozenset(
    {
        "ADMINISTRATOR",
        "MANAGE_GUILD",
        "MANAGE_ROLES",
        "MANAGE_CHANNELS",
        "KICK_MEMBERS",
        "BAN_MEMBERS",
        "MANAGE_WEBHOOKS",
    }
)
DANGEROUS_PERMISSIONS_MASK = sum(PERMISSION_BITS[name] for name in DANGEROUS_PERMISSIONS)

VIEW_CHANNEL = PERMISSION_BITS["VIEW_CHANNEL"]
SEND_MESSAGES = PERMISSION_BITS["SEND_MESSAGES"]
MANAGED_OVERWRITE_BITS = VIEW_CHANNEL | SEND_MESSAGES  # 화면이 다루는 덮어쓰기 비트
ROLE_OVERWRITE = 0


def permission_names(bits: int) -> list[str]:
    return [name for name, bit in PERMISSION_BITS.items() if bits & bit]


def permission_bits(names: Iterable[str]) -> int:
    bits = 0
    for name in names:
        bits |= PERMISSION_BITS[name]
    return bits


def changed_dangerous(before: int, after: int) -> list[str]:
    """붙이거나 뗀 위험 권한 이름 (없으면 빈 목록)."""
    changed = (before ^ after) & DANGEROUS_PERMISSIONS_MASK
    return sorted(name for name in DANGEROUS_PERMISSIONS if PERMISSION_BITS[name] & changed)


def keep_unknown_bits(current: int, names: Iterable[str]) -> int:
    """화면이 모르는 권한 비트는 그대로 두고 아는 비트만 요청대로 바꾼다."""
    return (current & ~KNOWN_PERMISSIONS_MASK) | permission_bits(names)


class ChannelType(StrEnum):
    TEXT = "TEXT"
    VOICE = "VOICE"
    CATEGORY = "CATEGORY"
    ANNOUNCEMENT = "ANNOUNCEMENT"
    STAGE = "STAGE"
    FORUM = "FORUM"
    OTHER = "OTHER"


CHANNEL_TYPE_VALUES: dict[ChannelType, int] = {
    ChannelType.TEXT: 0,
    ChannelType.VOICE: 2,
    ChannelType.CATEGORY: 4,
    ChannelType.ANNOUNCEMENT: 5,
    ChannelType.STAGE: 13,
    ChannelType.FORUM: 15,
}


def channel_type_of(value: int) -> ChannelType:
    for channel_type, type_value in CHANNEL_TYPE_VALUES.items():
        if type_value == value:
            return channel_type
    return ChannelType.OTHER


OverwriteState = Literal["allow", "deny", "inherit"]


@dataclass(frozen=True, slots=True)
class RoleOverwrite:
    """역할(@everyone은 서버 ID)별 채널 보기·메시지 보내기. inherit = 서버 기본 권한을 따름."""

    role_id: str
    view_channel: OverwriteState = "inherit"
    send_messages: OverwriteState = "inherit"


def state_of(overwrite: Overwrite, bit: int) -> OverwriteState:
    if overwrite.allow & bit:
        return "allow"
    if overwrite.deny & bit:
        return "deny"
    return "inherit"


def _apply(allow: int, deny: int, bit: int, state: OverwriteState) -> tuple[int, int]:
    if state == "allow":
        return allow | bit, deny
    if state == "deny":
        return allow, deny | bit
    return allow, deny


apply_state = _apply  # 서버 템플릿 적용(DB-9c)도 같은 규칙으로 비트를 바꾼다


def merge_overwrites(
    existing: Sequence[Overwrite], requested: Sequence[RoleOverwrite]
) -> list[Overwrite]:
    """요청한 역할별 보기·보내기를 기존 덮어쓰기와 합친다 (원본 규칙).

    멤버별 설정과 보기·보내기 외 비트는 그대로 두고,
    요청에 없는 역할은 보기·보내기를 inherit로 둔다.
    비트가 하나도 남지 않은 역할 덮어쓰기는 뺀다.
    """
    wanted = {item.role_id: item for item in requested}
    merged: list[Overwrite] = []
    for overwrite in existing:
        if overwrite.type != ROLE_OVERWRITE:
            merged.append(overwrite)
            continue
        allow = overwrite.allow & ~MANAGED_OVERWRITE_BITS
        deny = overwrite.deny & ~MANAGED_OVERWRITE_BITS
        if (item := wanted.pop(overwrite.id, None)) is not None:
            allow, deny = _apply(allow, deny, VIEW_CHANNEL, item.view_channel)
            allow, deny = _apply(allow, deny, SEND_MESSAGES, item.send_messages)
        if allow or deny:
            merged.append(Overwrite(overwrite.id, ROLE_OVERWRITE, allow, deny))
    for role_id, item in wanted.items():
        allow, deny = _apply(0, 0, VIEW_CHANNEL, item.view_channel)
        allow, deny = _apply(allow, deny, SEND_MESSAGES, item.send_messages)
        if allow or deny:
            merged.append(Overwrite(role_id, ROLE_OVERWRITE, allow, deny))
    return merged


def role_overwrites_of(overwrites: Sequence[Overwrite]) -> list[RoleOverwrite]:
    """화면에 보여줄 역할별 보기·보내기 (그 비트가 있는 역할 덮어쓰기만)."""
    return [
        RoleOverwrite(o.id, state_of(o, VIEW_CHANNEL), state_of(o, SEND_MESSAGES))
        for o in overwrites
        if o.type == ROLE_OVERWRITE and (o.allow | o.deny) & MANAGED_OVERWRITE_BITS
    ]


def has_other_overwrites(overwrites: Sequence[Overwrite]) -> bool:
    """멤버별 설정이나 보기·보내기 외 권한 설정이 있는지 (화면은 고치지 않고 그대로 둔다)."""
    return any(
        o.type != ROLE_OVERWRITE or (o.allow | o.deny) & ~MANAGED_OVERWRITE_BITS for o in overwrites
    )
