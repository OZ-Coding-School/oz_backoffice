"""서버 템플릿 적용 도우미 (DB-9c). 원본 merge_role_overwrites 테스트를 옮겨서."""

import pytest

from app.contexts.discord.application.guild_template_apply import item_error_message
from app.contexts.discord.domain.guild_template_applications import (
    input_from_json,
    input_to_json,
    merge_role_overwrites,
    role_bits,
)
from app.contexts.discord.domain.guild_template_plan import ApplyInput
from app.contexts.discord.domain.guild_templates import GroupOverride, RoleStyle
from app.contexts.discord.domain.guilds import DiscordCallError, Overwrite
from app.contexts.discord.domain.permissions import PERMISSION_BITS, SEND_MESSAGES, VIEW_CHANNEL

pytestmark = pytest.mark.unit


def test_merge_role_overwrites_changes_only_template_roles() -> None:
    attach = PERMISSION_BITS["ATTACH_FILES"]
    existing = [
        Overwrite("1", 0, VIEW_CHANNEL | attach, 0),
        Overwrite("2", 0, SEND_MESSAGES, 0),  # 템플릿에 없는 역할 — 그대로
        Overwrite("3", 1, SEND_MESSAGES, 0),  # 멤버 — 그대로
    ]
    merged = merge_role_overwrites(existing, [("1", "deny", "inherit"), ("4", "allow", "allow")])
    assert merged == [
        {"id": "1", "type": 0, "allow": str(attach), "deny": str(VIEW_CHANNEL)},
        {"id": "2", "type": 0, "allow": str(SEND_MESSAGES), "deny": "0"},
        {"id": "3", "type": 1, "allow": str(SEND_MESSAGES), "deny": "0"},
        {"id": "4", "type": 0, "allow": str(VIEW_CHANNEL | SEND_MESSAGES), "deny": "0"},
    ]


def test_merge_role_overwrites_keeps_listed_role_even_if_all_inherit() -> None:
    """템플릿에 넣은 역할은 모두 상속이어도 권한 목록에 남긴다."""
    merged = merge_role_overwrites(
        [Overwrite("1", 0, VIEW_CHANNEL, 0)],
        [("1", "inherit", "inherit"), ("2", "inherit", "inherit")],
    )
    assert merged == [
        {"id": "1", "type": 0, "allow": "0", "deny": "0"},
        {"id": "2", "type": 0, "allow": "0", "deny": "0"},
    ]


def test_role_bits_keeps_unknown_bits() -> None:
    unknown = 1 << 50
    assert role_bits(unknown | VIEW_CHANNEL, ["SEND_MESSAGES"]) == unknown | SEND_MESSAGES


def test_input_json_round_trip() -> None:
    given = ApplyInput(
        variables={"프로젝트명": "헬스 앱"},
        groups=("1팀", "2팀", "새팀"),
        group_overrides=(
            GroupOverride(
                value="새팀",
                role=RoleStyle(color="#FF0000"),
                role_kinds=(("리더", RoleStyle(hoist=True)),),
            ),
        ),
    )
    assert input_from_json(input_to_json(given)) == given
    assert input_from_json(input_to_json(ApplyInput())) == ApplyInput()


@pytest.mark.parametrize(
    ("status", "message"),
    [
        (403, "봇 권한이 없거나 대상이 봇 역할보다 위에 있습니다."),
        (400, "Discord가 요청을 거부했습니다. (Invalid Form Body)"),
        (404, "Discord에서 대상을 찾을 수 없습니다."),
        (500, "Discord API 호출에 실패했습니다."),
    ],
)
def test_item_error_message(status: int, message: str) -> None:
    assert item_error_message(DiscordCallError(status, "Invalid Form Body")) == message
