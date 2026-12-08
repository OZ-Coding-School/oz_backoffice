"""서버 템플릿 구성 검증 (DB-9a·DB-9i, decisions G18·G36).
원본 test_guild_template_content를 옮겨서."""

from typing import Any

import pytest

from app.contexts.discord.domain.guild_templates import (
    content_from_json,
    content_to_json,
    dangerous_grants,
    validate_content,
)
from tests.factories.discord_templates import basic, example

pytestmark = pytest.mark.unit


def _errors(data: dict[str, Any]) -> list[str]:
    return validate_content(content_from_json(data))


def _has(data: dict[str, Any], expected: str) -> bool:
    return any(expected in error for error in _errors(data))


@pytest.mark.parametrize("data", [example(), basic()])
def test_examples_pass_and_round_trip(data: dict[str, Any]) -> None:
    content = content_from_json(data)
    assert validate_content(content) == []
    assert content_from_json(content_to_json(content)) == content


def test_counts() -> None:
    assert content_from_json(example()).counts == {
        "roles": 0,
        "categories": 3,
        "channels": 5,
        "role_kinds": 2,
    }
    assert content_from_json(basic()).counts["role_kinds"] == 0


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        (
            {"roles": [{"key": "a", "name": "{모르는 값} 역할"}]},
            "쓸 수 없는 변수가 있습니다: 모르는 값",
        ),
        ({"roles": [{"key": "a", "name": "가격 {"}]}, "닫는 } 가 없는 변수가 있습니다"),
        # 공통 역할에는 그룹 변수를 쓸 수 없다
        ({"roles": [{"key": "a", "name": "{팀명} 역할"}]}, "쓸 수 없는 변수가 있습니다: 팀명"),
        (
            {"roles": [{"key": "a", "name": "A"}, {"key": "a", "name": "B"}]},
            "역할: 'a'가 중복됩니다",
        ),
        ({"roles": [{"key": "A!", "name": "A"}]}, "키 형식이 올바르지 않습니다"),
        ({"roles": [{"key": "a", "name": "{기수:M/D}"}]}, "날짜 형식·계산을 쓸 수 없습니다"),
        ({"roles": [{"key": "a", "name": "{@역할:운영진}"}]}, "멘션·D-day를 쓸 수 없습니다"),
        ({"roles": [{"key": "a", "name": "A", "permissions": ["FLY"]}]}, "없는 권한입니다: FLY"),
        ({"variables": [{"name": "기수"}]}, "시스템 변수·그룹 변수와 같은 이름은 쓸 수 없습니다"),
        ({"variables": [{"name": "팀명"}]}, "시스템 변수·그룹 변수와 같은 이름은 쓸 수 없습니다"),
        ({"variables": [{"name": "역할"}]}, "시스템 변수·그룹 변수와 같은 이름은 쓸 수 없습니다"),
    ],
)
def test_rejects_invalid_roles_and_variables(overrides: dict[str, Any], expected: str) -> None:
    assert _has(example(**overrides), expected)


def test_basic_has_no_group() -> None:
    assert _has(basic(group=example()["group"]), "과정별 기본 템플릿에는 그룹을 둘 수 없습니다")
    data = basic()
    data["categories"][0]["per_group"] = True
    assert _has(data, "그룹마다 만드는 항목은 그룹형 템플릿에만")
    data = basic()
    data["categories"][0]["overwrites"].append({"role": "@group", "view_channel": "allow"})
    assert _has(data, "그룹 역할은 그룹마다 만드는 카테고리·채널 권한에만")
    # 기본 템플릿에서는 {팀명}도 쓸 수 없다
    assert _has(basic(channels=[{"name": "{팀명}"}]), "쓸 수 없는 변수가 있습니다: 팀명")


def test_group_rules() -> None:
    assert _has(example(group=None), "그룹형 템플릿에는 그룹 정보가 있어야 합니다")
    data = example()
    data["group"].update(
        example_values=["1팀", "1팀", " "],
        role_kinds=[
            {"name": "리더", "role_name": "{팀명}_리더"},
            {"name": "리더", "role_name": "{팀명}_리더2"},
            {"name": "{x}", "role_name": "{팀명}_x"},
        ],
    )
    errors = _errors(data)
    assert any("예시 그룹 목록: 값 '1팀'이 겹칩니다" in e for e in errors)
    assert any("예시 그룹 목록 3번째 값을 입력하세요" in e for e in errors)
    assert any("역할 구분: '리더'가 중복됩니다" in e for e in errors)
    assert any("역할 구분 '{x}': 이름에 변수를 쓸 수 없습니다" in e for e in errors)
    data = example()
    data["group"]["example_values"] = []
    assert _has(data, "예시 그룹 목록: 그룹을 하나 이상 넣으세요")


def test_group_role_names_need_group_value() -> None:
    """그룹 역할·역할 구분 이름 (G37): 그룹 변수 필수, 시스템·사용자 변수 가능, 1~100자."""
    data = example()
    data["group"]["role_name"] = "{기수} 프로젝트"
    assert _has(data, "그룹 역할 역할 이름: 그룹마다 만드는 항목은 이름에 {팀명}")
    data = example()
    data["group"]["role_kinds"][0]["role_name"] = "리더"
    assert _has(data, "역할 구분 '리더' 역할 이름: 그룹마다 만드는 항목은 이름에 {팀명}")
    data = example()
    data["group"]["role_name"] = "{팀명} {모르는 값}"
    assert _has(data, "쓸 수 없는 변수가 있습니다: 모르는 값")
    data = example()
    data["group"]["role_name"] = ""
    assert _has(data, "그룹 역할 역할 이름: 1~100자여야 합니다")
    data = example()
    data["group"]["role_name"] = "{기수} {팀명} {프로젝트명}"
    assert _errors(data) == []


def test_group_variable_per_kind() -> None:
    data = example(kind="LEVEL")
    assert _has(data, "이름에 {반 이름}이(가) 있어야 합니다")
    data["categories"][2]["name"] = "{반 이름}"
    data["group"]["role_name"] = "{반 이름}"
    for kind in data["group"]["role_kinds"]:
        kind["role_name"] = f"{{반 이름}}_{kind['name']}"
    data["categories"][1]["channels"][0].update(name="{반 이름}-잡담", topic=None)
    data["categories"][2]["channels"][0]["topic"] = "{프로젝트명}"
    assert _errors(data) == []


def test_per_group_items_need_group_value() -> None:
    data = example()
    data["categories"][2]["name"] = "프로젝트"
    assert _has(data, "카테고리 3번째 '프로젝트': 그룹마다 만드는 항목은 이름에 {팀명}")
    data = example()
    data["categories"][1]["channels"][0]["name"] = "잡담"
    assert _has(data, "그룹마다 만드는 항목은 이름에 {팀명}")


def test_channel_in_per_group_category() -> None:
    data = example()
    data["categories"][2]["channels"][0]["per_group"] = True
    assert _has(data, "카테고리를 따라 만들어지므로")
    # 안쪽 채널은 카테고리의 그룹 값을 쓸 수 있다
    data = example()
    data["categories"][2]["channels"][1]["name"] = "음성 {팀명}"
    assert _errors(data) == []


def test_group_role_overwrites() -> None:
    data = example()
    data["categories"][0]["overwrites"].append({"role": "@group", "view_channel": "allow"})
    assert _has(data, "그룹 역할은 그룹마다 만드는 카테고리·채널 권한에만")
    data = example()
    data["categories"][2]["channels"][2]["overwrites"][1]["role"] = "@group:멘토"
    assert _has(data, "없는 역할 구분입니다 (@group:멘토)")
    # 공통 카테고리 안의 그룹마다 채널은 그룹 역할을 쓸 수 있다
    data = example()
    data["categories"][1]["channels"][0]["overwrites"] = [
        {"role": "@group:팀원", "view_channel": "allow"}
    ]
    assert _errors(data) == []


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
    assert _has(data, "서버 역할 이름 '{과정 코드}{기수}_{반}'에 변수가 있습니다")


def test_size_limit_with_example_groups() -> None:
    # 그룹형은 공통 역할이 없어(G39) 그룹 20개 × 역할 11개 = 220개로 역할 한도(250) 안이다
    data = example()
    data["group"]["example_values"] = [f"{n}팀" for n in range(20)]
    data["group"]["role_kinds"] = [
        {"name": "리더", "role_name": "{팀명}_리더"},
        *({"name": f"구분{n}", "role_name": f"{{팀명}}_구분{n}"} for n in range(9)),
    ]
    assert validate_content(content_from_json(data)) == []
    # 그룹마다 만드는 채널은 그룹 수만큼 늘어 한도를 넘을 수 있다
    data["categories"][1]["channels"] = [
        {"name": f"{{팀명}}-{n}", "per_group": True} for n in range(30)
    ]
    assert _has(data, "카테고리 '라운지': 채널은 50개까지입니다")


def test_group_template_has_no_common_roles_or_everyone() -> None:
    """그룹형에는 공통 역할·@everyone 권한을 두지 않는다 (G39). 기본 템플릿은 그대로."""
    assert _has(example(roles=[{"key": "a", "name": "운영진"}]), "공통 역할을 둘 수 없습니다")
    assert _has(example(everyone_permissions=[]), "@everyone 권한을 둘 수 없습니다")
    assert validate_content(content_from_json(basic(everyone_permissions=["VIEW_CHANNEL"]))) == []


def test_dangerous_grants() -> None:
    data = basic(everyone_permissions=["VIEW_CHANNEL", "ADMINISTRATOR"])
    data["roles"][0]["permissions"] = ["MANAGE_ROLES", "SEND_MESSAGES"]
    assert dangerous_grants(content_from_json(data)) == {
        ("cohort", "MANAGE_ROLES"),
        ("@everyone", "ADMINISTRATOR"),
    }
    data = example()
    data["group"]["role"]["permissions"] = ["MANAGE_CHANNELS"]
    data["group"]["role_kinds"][0]["permissions"] = ["KICK_MEMBERS"]
    assert dangerous_grants(content_from_json(data)) == {
        ("@group", "MANAGE_CHANNELS"),
        ("@group:리더", "KICK_MEMBERS"),
    }


def _with_overrides() -> dict[str, Any]:
    data = example()
    data["group"]["overrides"] = [
        {
            "value": "1팀",
            "role": {"color": "#FF0000", "permissions": ["SEND_MESSAGES"]},
            "role_kinds": [{"name": "리더", "color": "#00FF00", "hoist": True}],
        }
    ]
    return data


def test_group_overrides_round_trip() -> None:
    content = content_from_json(_with_overrides())
    assert validate_content(content) == []
    assert content.group is not None
    override = content.group.overrides[0]
    assert override.role is not None
    assert override.role.color == "#FF0000"
    assert override.kind_style("리더", content.group.role).hoist is True
    # 따로 두지 않은 역할 구분은 새 그룹 기본값
    assert override.kind_style("팀원", content.group.role) == content.group.role
    assert content_from_json(content_to_json(content)) == content


def test_group_overrides_rules() -> None:
    data = _with_overrides()
    data["group"]["overrides"] += [
        {"value": "1팀", "role": None},
        {"value": "9팀", "role": {"color": "red"}},
        {"value": "2팀", "role_kinds": [{"name": "코치"}, {"name": "리더"}, {"name": "리더"}]},
    ]
    errors = _errors(data)
    assert any("그룹별 역할 설정: '1팀'가 중복됩니다" in e for e in errors)
    assert any("그룹 '9팀' 역할 설정: 예시 그룹 목록에 없는 그룹입니다" in e for e in errors)
    assert any("그룹 '9팀' 역할 설정: 색은 #RRGGBB 형식입니다" in e for e in errors)
    assert any("그룹 '2팀' 역할 설정: 없는 역할 구분입니다: 코치" in e for e in errors)
    assert any("그룹 '2팀' 역할 설정: '리더'가 중복됩니다" in e for e in errors)


def test_dangerous_grants_include_group_overrides() -> None:
    data = _with_overrides()
    data["group"]["overrides"][0]["role"]["permissions"] = ["ADMINISTRATOR"]
    data["group"]["overrides"][0]["role_kinds"][0]["permissions"] = ["BAN_MEMBERS"]
    assert dangerous_grants(content_from_json(data)) == {
        ("@group[1팀]", "ADMINISTRATOR"),
        ("@group:리더[1팀]", "BAN_MEMBERS"),
    }
