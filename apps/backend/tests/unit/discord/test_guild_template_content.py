"""서버 템플릿 구성 검증 (DB-9a·DB-9e, decisions G18·G31).
원본 test_guild_template_content를 옮겨서."""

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
        # 여러 개 만들지 않는 항목에서는 반복 값을 쓸 수 없다 ({번호}도 없앰)
        ({"roles": [{"key": "a", "name": "팀 {번호}"}]}, "쓸 수 없는 변수가 있습니다: 번호"),
        (
            {"roles": [{"key": "a", "name": "{프로젝트 팀 번호}팀"}]},
            "쓸 수 없는 변수가 있습니다: 프로젝트 팀 번호",
        ),
        (
            {"roles": [{"key": "a", "name": "팀", "range_repeat": "project"}]},
            "이름에 {프로젝트 팀 번호}이(가) 있어야 합니다",
        ),
        (
            {"roles": [{"key": "a", "name": "팀", "range_repeat": "nope"}]},
            "없는 여러 개 만들기입니다",
        ),
        (
            {"roles": [{"key": "a", "name": "{주제}", "range_repeat": "study"}]},
            "'주제'은(는) 숫자 범위 칸에 걸 수 없습니다",
        ),
        (
            {"roles": [{"key": "a", "name": "A"}, {"key": "a", "name": "B"}]},
            "역할: 'a'가 중복됩니다",
        ),
        (
            {"roles": [{"key": "team", "name": "A"}]},  # 전용 역할 키와 겹침
            "역할: 'team'가 중복됩니다",
        ),
        ({"roles": [{"key": "A!", "name": "A"}]}, "키 형식이 올바르지 않습니다"),
        ({"roles": [{"key": "a", "name": "{기수:M/D}"}]}, "날짜 형식·계산을 쓸 수 없습니다"),
        ({"roles": [{"key": "a", "name": "{@역할:운영진}"}]}, "멘션·D-day를 쓸 수 없습니다"),
        ({"roles": [{"key": "a", "name": "A", "permissions": ["FLY"]}]}, "없는 권한입니다: FLY"),
        ({"variables": [{"name": "기수"}]}, "시스템 변수와 같은 이름은 쓸 수 없습니다"),
        (
            {"variables": [{"name": "주제"}]},
            "값 이름 '주제'이 시스템 변수·사용자 변수와 같습니다",
        ),
    ],
)
def test_rejects_invalid_roles_and_variables(overrides: dict[str, Any], expected: str) -> None:
    assert any(expected in error for error in _errors(example(**overrides)))


def test_combination_needs_both_values_in_name() -> None:
    data = example()
    data["roles"].append(
        {"key": "pair", "name": "{주제} 팀", "list_repeat": "study", "range_repeat": "project"}
    )
    assert any("이름에 {프로젝트 팀 번호}이(가) 있어야 합니다" in e for e in _errors(data))
    data["roles"][-1]["name"] = "{주제} {프로젝트 팀 번호}팀"
    assert _errors(data) == []


def test_channel_in_repeated_category_cannot_repeat_alone() -> None:
    data = example()
    data["categories"][2]["channels"][0]["list_repeat"] = "study"
    assert any("카테고리를 따라 만들어지므로" in e for e in _errors(data))


def test_channel_in_repeated_category_uses_category_values() -> None:
    data = example()
    data["categories"][2]["channels"][1]["name"] = "음성 {프로젝트 팀 번호}"
    assert _errors(data) == []
    data["categories"][2]["channels"][1]["name"] = "음성 {주제}"
    assert any("쓸 수 없는 변수가 있습니다: 주제" in e for e in _errors(data))


def test_repeated_channel_needs_its_value() -> None:
    data = example()
    data["categories"][1]["channels"][0]["name"] = "스터디"
    assert any("이름에 {주제}이(가) 있어야 합니다" in e for e in _errors(data))


def test_repeated_role_cannot_be_used_in_overwrites() -> None:
    """역할 단계의 여러 개 만드는 역할은 역할 권한만 — 카테고리·채널 권한에는 전용 역할 (G31)."""
    data = example()
    data["categories"][1]["overwrites"] = [{"role": "study", "view_channel": "allow"}]
    assert any("여러 개 만드는 역할 '{주제} 스터디원'은" in e for e in _errors(data))


def test_own_role_only_in_its_item() -> None:
    data = example()
    data["categories"][0]["overwrites"][1]["role"] = "team"  # 다른 항목의 전용 역할
    assert any("다른 항목의 전용 역할은" in e for e in _errors(data))
    # 여러 개 만드는 카테고리 안 채널은 카테고리의 전용 역할을 쓸 수 있다
    data = example()
    channel = data["categories"][2]["channels"][0]
    channel.update(sync_permissions=False, overwrites=[{"role": "team", "send_messages": "allow"}])
    assert _errors(data) == []


def test_own_role_needs_repeated_item_and_its_value() -> None:
    data = example()
    data["categories"][0]["own_role"] = {"key": "x", "name": "공지 역할"}
    assert any("전용 역할은 여러 개 만드는 항목에만" in e for e in _errors(data))
    data = example()
    data["categories"][2]["own_role"]["name"] = "팀원"
    assert any("전용 역할 '팀원': 여러 개 만드는 항목은 이름에" in e for e in _errors(data))


def test_loose_repeated_channel_with_own_role() -> None:
    data = example(
        channels=[
            {
                "name": "{주제}-질문",
                "list_repeat": "study",
                "own_role": {"key": "asker", "name": "{주제} 질문자"},
                "overwrites": [
                    {"role": "@everyone", "view_channel": "deny"},
                    {"role": "asker", "view_channel": "allow"},
                ],
            }
        ]
    )
    assert _errors(data) == []


def test_own_role_of_channel_in_single_category() -> None:
    """하나만 만드는 카테고리 안의 여러 개 만드는 채널도 전용 역할을 둘 수 있다 (G31)."""
    data = example()
    data["categories"][1]["channels"][0].update(
        own_role={"key": "member", "name": "{주제} 참여자"},
        overwrites=[{"role": "member", "view_channel": "allow"}],
    )
    assert _errors(data) == []
    data["categories"][1]["channels"][0]["own_role"]["key"] = "team"  # 다른 전용 역할과 같은 키
    assert any("역할" in e and "team" in e for e in _errors(data))
    # 다른 항목(카테고리 안 채널)의 전용 역할은 쓸 수 없다
    data = example()
    data["categories"][1]["channels"][0]["own_role"] = {"key": "member", "name": "{주제} 참여자"}
    data["categories"][0]["overwrites"].append({"role": "member", "view_channel": "allow"})
    assert any("다른 항목의 전용 역할은" in e for e in _errors(data))


def test_repeat_set_rules() -> None:
    errors = _errors(
        example(
            repeat_sets=[
                {"key": "project", "label": "프로젝트 팀", "default_start": 5, "default_end": 2},
                {"key": "study", "label": "주제", "kind": "LIST", "default_values": ["a", "a"]},
                {"key": "big", "label": "큰 팀", "default_start": 1, "default_end": 21},
                {"key": "dup", "label": "프로젝트 팀", "kind": "RANGE"},
            ]
        )
    )
    assert any("기본 범위는 1~999 안에서 시작 ≤ 끝" in e for e in errors)
    assert any("'주제' 값: 'a'가 중복됩니다" in e for e in errors)
    assert any("'큰 팀': 기본 범위는 20개까지" in e for e in errors)
    assert any("값 이름: '프로젝트 팀 번호'가 중복됩니다" in e for e in errors)


def test_item_combination_limit() -> None:
    data = example(
        repeat_sets=[
            {"key": "project", "label": "프로젝트 팀", "default_end": 20},
            {"key": "study", "label": "주제", "kind": "LIST", "default_values": list("abc")},
        ]
    )
    data["roles"].append(
        {
            "key": "pair",
            "name": "{주제} {프로젝트 팀 번호}",
            "list_repeat": "study",
            "range_repeat": "project",
        }
    )
    assert any("한 항목은 50개까지 만들 수 있습니다 (60개)" in e for e in _errors(data))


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
    assert any("서버 역할 이름" in e and "전용 역할로" in e for e in _errors(data))


def test_dangerous_grants() -> None:
    data = example(everyone_permissions=["VIEW_CHANNEL", "ADMINISTRATOR"])
    data["roles"][0]["permissions"] = ["MANAGE_ROLES", "SEND_MESSAGES"]
    data["categories"][2]["own_role"]["permissions"] = ["MANAGE_CHANNELS"]
    assert dangerous_grants(content_from_json(data)) == {
        ("cohort", "MANAGE_ROLES"),
        ("team", "MANAGE_CHANNELS"),
        ("@everyone", "ADMINISTRATOR"),
    }
