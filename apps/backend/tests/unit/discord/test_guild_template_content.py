"""서버 템플릿 구성 검증 (DB-9a, decisions G18). 원본 test_guild_template_content를 옮겨서."""

from typing import Any

import pytest

from app.contexts.discord.domain.guild_templates import (
    content_from_json,
    content_to_json,
    dangerous_grants,
    validate_content,
)
from tests.factories.discord_templates import example

pytestmark = pytest.mark.unit


def _errors(data: dict[str, Any]) -> list[str]:
    return validate_content(content_from_json(data))


def test_example_passes_and_round_trips() -> None:
    content = content_from_json(example())
    assert validate_content(content) == []
    assert content_from_json(content_to_json(content)) == content
    assert content.counts == {"roles": 2, "categories": 3, "channels": 4, "repeat_sets": 2}


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        (
            {"roles": [{"key": "a", "name": "{모르는 값} 역할"}]},
            "쓸 수 없는 변수가 있습니다: 모르는 값",
        ),
        ({"roles": [{"key": "a", "name": "가격 {"}]}, "닫는 } 가 없는 변수가 있습니다"),
        ({"roles": [{"key": "a", "name": "팀 {번호}"}]}, "쓸 수 없는 변수가 있습니다: 번호"),
        (
            {"roles": [{"key": "a", "name": "팀", "repeat": "project"}]},
            "반복 역할은 이름에 반복 변수",
        ),
        ({"roles": [{"key": "a", "name": "팀 {번호}", "repeat": "nope"}]}, "없는 반복 기준입니다"),
        (
            {"roles": [{"key": "a", "name": "A"}, {"key": "a", "name": "B"}]},
            "역할: 'a'가 중복됩니다",
        ),
        ({"roles": [{"key": "A!", "name": "A"}]}, "키 형식이 올바르지 않습니다"),
        ({"roles": [{"key": "a", "name": "{기수:M/D}"}]}, "날짜 형식·계산을 쓸 수 없습니다"),
        ({"roles": [{"key": "a", "name": "{@역할:운영진}"}]}, "멘션·D-day를 쓸 수 없습니다"),
        ({"roles": [{"key": "a", "name": "A", "permissions": ["FLY"]}]}, "없는 권한입니다: FLY"),
        ({"variables": [{"name": "번호"}]}, "시스템 변수·{번호}와 같은 이름은 쓸 수 없습니다"),
        ({"variables": [{"name": "기수"}]}, "시스템 변수·{번호}와 같은 이름은 쓸 수 없습니다"),
    ],
)
def test_rejects_invalid_roles_and_variables(overrides: dict[str, Any], expected: str) -> None:
    assert any(expected in error for error in _errors(example(**overrides)))


def test_channel_in_repeated_category_cannot_repeat_alone() -> None:
    data = example()
    data["categories"][2]["channels"][0]["repeat"] = "project"
    assert any("카테고리와 함께 반복되므로" in e for e in _errors(data))


def test_solo_repeat_channel_needs_repeat_variable() -> None:
    data = example()
    data["categories"][1]["channels"][0]["name"] = "스터디"
    assert any("혼자 반복하는 채널은 이름에 반복 변수" in e for e in _errors(data))


def test_repeat_role_only_in_same_repeat_set() -> None:
    data = example()
    data["categories"][0]["overwrites"][1]["role"] = "team"  # 반복 아닌 '공지'에 반복 역할
    assert any("같은 반복 기준('프로젝트 팀')의 항목에서만" in e for e in _errors(data))


def test_repeat_set_input_rules() -> None:
    errors = _errors(
        example(
            repeat_sets=[
                {"key": "project", "label": "프로젝트 팀", "input": "COUNT", "variables": ["X"]},
                {"key": "study", "label": "스터디", "input": "NAMES"},
            ]
        )
    )
    assert any("개수 반복은 {번호}만" in e for e in errors)
    assert any("목록 적용에는 기준 변수가 하나 이상" in e for e in errors)


def test_sync_channel_outside_category_and_voice_topic() -> None:
    errors = _errors(
        example(
            channels=[
                {"name": "잡담", "sync_permissions": True},
                {"name": "음성", "type": "VOICE", "topic": "주제"},
            ]
        )
    )
    assert any("카테고리 밖 채널은 카테고리 권한을 따를 수 없습니다" in e for e in errors)
    assert any("음성 채널에는 주제를 둘 수 없습니다" in e for e in errors)


def test_server_role_name_with_variable_rejected() -> None:
    data = example()
    data["categories"][2]["overwrites"].append({"role": "{과정 코드}{기수}_{반}"})
    assert any("서버 역할 이름" in e and "템플릿 역할로" in e for e in _errors(data))


def test_dangerous_grants() -> None:
    data = example(everyone_permissions=["VIEW_CHANNEL", "ADMINISTRATOR"])
    data["roles"][0]["permissions"] = ["MANAGE_ROLES", "SEND_MESSAGES"]
    assert dangerous_grants(content_from_json(data)) == {
        ("cohort", "MANAGE_ROLES"),
        ("@everyone", "ADMINISTRATOR"),
    }
