"""Discord 권한 비트·덮어쓰기 병합 규칙 (계획 DB-4, 원본 규칙)."""

import pytest

from app.contexts.discord.domain.guilds import Overwrite
from app.contexts.discord.domain.permissions import (
    SEND_MESSAGES,
    VIEW_CHANNEL,
    RoleOverwrite,
    changed_dangerous,
    has_other_overwrites,
    keep_unknown_bits,
    merge_overwrites,
    permission_bits,
    permission_names,
    role_overwrites_of,
)

pytestmark = pytest.mark.unit

ATTACH = 1 << 15  # 화면이 다루지 않는 덮어쓰기 비트
UNKNOWN = 1 << 45  # 화면이 모르는 역할 권한 비트


def test_merge_keeps_members_and_other_bits() -> None:
    existing = [
        Overwrite("10", 0, VIEW_CHANNEL | ATTACH, SEND_MESSAGES),  # 역할: 다른 비트 있음
        Overwrite("11", 0, VIEW_CHANNEL, 0),  # 요청에 없는 역할 → 보기·보내기만 있으니 빠짐
        Overwrite("99", 1, VIEW_CHANNEL, 0),  # 멤버별 설정은 그대로
    ]
    merged = merge_overwrites(
        existing,
        [
            RoleOverwrite("10", view_channel="deny", send_messages="inherit"),
            RoleOverwrite("12", view_channel="allow", send_messages="deny"),
            RoleOverwrite("13"),  # 전부 inherit → 만들지 않음
        ],
    )
    assert merged == [
        Overwrite("10", 0, ATTACH, VIEW_CHANNEL),
        Overwrite("99", 1, VIEW_CHANNEL, 0),
        Overwrite("12", 0, VIEW_CHANNEL, SEND_MESSAGES),
    ]


def test_role_overwrite_view_and_other_flag() -> None:
    overwrites = [Overwrite("10", 0, VIEW_CHANNEL, SEND_MESSAGES), Overwrite("11", 0, ATTACH, 0)]
    assert role_overwrites_of(overwrites) == [RoleOverwrite("10", "allow", "deny")]
    assert has_other_overwrites(overwrites)
    assert not has_other_overwrites(overwrites[:1])
    assert has_other_overwrites([Overwrite("99", 1, VIEW_CHANNEL, 0)])


def test_dangerous_and_unknown_bits() -> None:
    admin = permission_bits(["ADMINISTRATOR"])
    assert changed_dangerous(0, admin) == ["ADMINISTRATOR"]
    assert changed_dangerous(admin, 0) == ["ADMINISTRATOR"]  # 떼는 것도
    assert changed_dangerous(admin, admin | VIEW_CHANNEL) == []  # 그대로 두면 괜찮다
    assert keep_unknown_bits(UNKNOWN | admin, ["VIEW_CHANNEL"]) == UNKNOWN | VIEW_CHANNEL
    assert permission_names(UNKNOWN | VIEW_CHANNEL) == ["VIEW_CHANNEL"]
