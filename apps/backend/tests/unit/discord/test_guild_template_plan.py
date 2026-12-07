"""서버 템플릿 펼치기·계획 (DB-9b·DB-9e, decisions G18·G31).
원본 test_guild_template_content를 옮겨서."""

from typing import Any

import pytest

from app.contexts.discord.domain.guild_template_plan import (
    ApplyInput,
    DangerousChange,
    GuildState,
    Plan,
    PlanItem,
    RepeatValue,
    TemplateInputError,
    build_plan,
    expand,
    normalize_channel_name,
    render,
    role_positions,
)
from app.contexts.discord.domain.guild_templates import TemplateContent, content_from_json
from app.contexts.discord.domain.guilds import GuildChannel, GuildRole, Overwrite
from app.contexts.discord.domain.permissions import PERMISSION_BITS, VIEW_CHANNEL
from tests.factories.discord_templates import example

pytestmark = pytest.mark.unit

GUILD = "1000"
SYSTEM = {"과정 코드": "AH", "과정명": "AI 헬스케어", "기수": "3기"}


def _content(data: dict[str, Any] | None = None) -> TemplateContent:
    return content_from_json(data or example())


def _no_project() -> TemplateContent:
    """여러 개 만드는 프로젝트 카테고리를 뺀 구성 (역할: 기수 + 주제별 스터디원)."""
    data = example()
    data["categories"] = data["categories"][:2]
    return content_from_json(data)


def _input(variables: dict[str, str] | None = None, **repeats: RepeatValue) -> ApplyInput:
    base = {"study": RepeatValue(values=("알고리즘", "CS"))}
    return ApplyInput(
        variables={"프로젝트명": "헬스 앱"} if variables is None else variables,
        repeats={**base, **repeats},
    )


NO_STUDY = RepeatValue(values=())


def test_render_fills_names_and_escapes() -> None:
    assert render("{과정 코드} {{팀}} {기수}", SYSTEM) == "AH {팀} 3기"


def test_expand_repeats_items_and_pairs_own_roles() -> None:
    expanded = expand(_content(), SYSTEM, _input(project=RepeatValue(start=3, end=4)))
    assert [(r.id, r.name) for r in expanded.roles] == [
        ("role:cohort", "AH 3기"),
        ("role:study:1", "알고리즘 스터디원"),
        ("role:study:2", "CS 스터디원"),
        # 전용 역할은 템플릿 역할 다음, 카테고리와 같은 값으로
        ("role:team:1", "AH 3기 프로젝트 3팀"),
        ("role:team:2", "AH 3기 프로젝트 4팀"),
    ]
    assert expanded.roles[1].repeat_label == "주제"
    assert [c.name for c in expanded.categories] == [
        "공지",
        "스터디",
        "프로젝트 3팀",
        "프로젝트 4팀",
    ]
    project = expanded.categories[3]
    assert (project.id, project.repeat_label) == ("category:project:2", "프로젝트 팀")
    # 전용 역할은 같은 값의 역할을 가리킨다
    assert [(o.kind, o.ref) for o in project.overwrites] == [
        ("EVERYONE", "@everyone"),
        ("TEMPLATE", "role:team:2"),
    ]
    channels = [(c.id, c.name, c.topic) for c in expanded.channels]
    assert ("channel:study:1:1", "스터디-알고리즘", "알고리즘 · 화요일") in channels
    assert ("channel:study:1:2", "스터디-CS", "CS · 화요일") in channels
    # 여러 개 만드는 카테고리 안 채널은 이름이 같아도 카테고리마다 만든다
    assert ("channel:project:2:1", "회의", "헬스 앱 · 4팀") in channels
    assert ("channel:notice:1", "공지사항", "AI 헬스케어 3기 공지") in channels


def test_expand_defaults_when_no_input() -> None:
    expanded = expand(_content(), SYSTEM, ApplyInput(variables={"프로젝트명": "앱"}))
    assert [r.name for r in expanded.roles] == [
        "AH 3기",
        "알고리즘 스터디원",
        "AH 3기 프로젝트 1팀",
        "AH 3기 프로젝트 2팀",
    ]


def test_expand_combination_makes_product() -> None:
    """값 목록 × 숫자 범위 → 조합만큼 (값 목록이 바깥), 안쪽 채널은 전용 역할과 짝."""
    data = example()
    data["categories"].append(
        {
            "key": "track",
            "name": "{주제} {프로젝트 팀 번호}팀",
            "list_repeat": "study",
            "range_repeat": "project",
            "own_role": {"key": "member", "name": "{주제}-{프로젝트 팀 번호}"},
            "channels": [
                {"name": "잡담", "overwrites": [{"role": "member", "send_messages": "allow"}]}
            ],
        }
    )
    expanded = expand(_content(data), SYSTEM, _input(project=RepeatValue(start=1, end=2)))
    tracks = [c for c in expanded.categories if c.id.startswith("category:track")]
    assert [(c.id, c.name, c.repeat_label) for c in tracks] == [
        ("category:track:1-1", "알고리즘 1팀", "주제 × 프로젝트 팀"),
        ("category:track:1-2", "알고리즘 2팀", "주제 × 프로젝트 팀"),
        ("category:track:2-1", "CS 1팀", "주제 × 프로젝트 팀"),
        ("category:track:2-2", "CS 2팀", "주제 × 프로젝트 팀"),
    ]
    chat = next(c for c in expanded.channels if c.id == "channel:track:2-1:1")
    assert [(o.kind, o.ref) for o in chat.overwrites] == [("TEMPLATE", "role:member:2-1")]
    assert "CS-1" in [r.name for r in expanded.roles]


def test_expand_loose_channel_own_role() -> None:
    data = example(
        channels=[
            {
                "name": "{주제}-질문",
                "list_repeat": "study",
                "own_role": {"key": "asker", "name": "{주제} 질문자"},
                "overwrites": [{"role": "asker", "view_channel": "allow"}],
            }
        ]
    )
    expanded = expand(_content(data), SYSTEM, _input())
    asks = [c for c in expanded.channels if c.category_id is None]
    assert [(c.id, c.name) for c in asks] == [
        ("channel:-:1:1", "알고리즘-질문"),
        ("channel:-:1:2", "CS-질문"),
    ]
    assert [o.ref for o in asks[1].overwrites] == ["role:asker:2"]
    assert expanded.roles[-1].name == "CS 질문자"


def test_expand_own_role_of_channel_in_single_category() -> None:
    data = example()
    data["categories"][1]["channels"][0].update(
        own_role={"key": "member", "name": "{주제} 참여자"},
        overwrites=[{"role": "member", "view_channel": "allow"}],
    )
    expanded = expand(_content(data), SYSTEM, _input())
    assert [r.name for r in expanded.roles if r.name.endswith("참여자")] == [
        "알고리즘 참여자",
        "CS 참여자",
    ]
    studies = [c for c in expanded.channels if c.category_id == "category:study"]
    assert [o.ref for o in studies[1].overwrites] == ["role:member:2"]
    assert "role:member:2" in [r.id for r in expanded.roles]


def test_expand_input_errors() -> None:
    given = ApplyInput(
        variables={},
        repeats={
            "study": RepeatValue(values=(" ",)),
            "project": RepeatValue(start=5, end=2),
            "nope": RepeatValue(start=1, end=1),
        },
    )
    with pytest.raises(TemplateInputError) as caught:
        expand(_content(), SYSTEM, given)
    errors = caught.value.errors
    assert "사용자 변수 '프로젝트명' 값을 입력하세요." in errors
    assert "여러 개 만들기 '주제' 1번째 값을 입력하세요." in errors
    assert "여러 개 만들기 '프로젝트 팀': 번호는 1~999 안에서 시작 ≤ 끝이어야 합니다." in errors
    assert "없는 여러 개 만들기입니다: nope" in errors


def test_expand_wrong_input_kind_and_limits() -> None:
    given = _input(study=RepeatValue(start=1, end=2), project=RepeatValue(values=("a",)))
    with pytest.raises(TemplateInputError) as caught:
        expand(_content(), SYSTEM, given)
    assert "여러 개 만들기 '주제': 값 목록은 값으로 입력합니다." in caught.value.errors
    assert "여러 개 만들기 '프로젝트 팀': 숫자 범위는 시작 ~ 끝 번호로 입력합니다." in (
        caught.value.errors
    )
    with pytest.raises(TemplateInputError) as caught:
        expand(_content(), SYSTEM, _input(project=RepeatValue(start=1, end=21)))
    assert "여러 개 만들기 '프로젝트 팀': 20개까지 만들 수 있습니다." in caught.value.errors


def test_expand_duplicated_values_rejected() -> None:
    with pytest.raises(TemplateInputError) as caught:
        expand(_content(), SYSTEM, _input(study=RepeatValue(values=("CS", "CS"))))
    assert "여러 개 만들기 '주제': 값 'CS'이 겹칩니다." in caught.value.errors
    with pytest.raises(TemplateInputError) as caught:
        expand(_content(), SYSTEM, _input(study=RepeatValue(values=("CS", "cs"))))
    assert any("채널 이름 '스터디-cs'이 겹칩니다" in e for e in caught.value.errors)


def test_expand_empty_list_creates_no_listed_items() -> None:
    expanded = expand(_no_project(), SYSTEM, _input(study=NO_STUDY))
    assert [r.name for r in expanded.roles] == ["AH 3기"]
    assert [c.name for c in expanded.channels] == ["공지사항"]


def test_expand_combination_over_item_limit() -> None:
    data = example(
        repeat_sets=[
            {"key": "project", "label": "프로젝트 팀", "default_end": 2},
            {"key": "study", "label": "주제", "kind": "LIST"},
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
    given = _input(study=RepeatValue(values=tuple("abc")), project=RepeatValue(start=1, end=20))
    with pytest.raises(TemplateInputError) as caught:
        expand(_content(data), SYSTEM, given)
    assert any("한 항목은 50개까지 만들 수 있습니다 (60개)" in e for e in caught.value.errors)


# ------------------------------------------------------------------ 계획
def _role(role_id: str, name: str, position: int, permissions: int = 0, **extra: Any) -> GuildRole:
    return GuildRole(
        id=role_id,
        name=name,
        position=position,
        permissions=permissions,
        managed=extra.get("managed", False),
        color=extra.get("color", 0),
        hoist=extra.get("hoist", False),
        mentionable=extra.get("mentionable", False),
    )


def _channel(
    channel_id: str, name: str, channel_type: int = 0, parent_id: str | None = None, **extra: Any
) -> GuildChannel:
    return GuildChannel(
        id=channel_id,
        name=name,
        type=channel_type,
        position=0,
        parent_id=parent_id,
        guild_id=GUILD,
        topic=extra.get("topic"),
        overwrites=tuple(extra.get("overwrites", ())),
    )


def _state(
    roles: list[GuildRole], channels: list[GuildChannel], *, bot_is_admin: bool = False
) -> GuildState:
    bot = _role("800", "오즈봇", 10, managed=True)
    return GuildState(
        guild_id=GUILD,
        roles=[_role(GUILD, "@everyone", 0), bot, *roles],
        channels=channels,
        bot_top_position=10,
        bot_role=bot,
        bot_is_admin=bot_is_admin,
    )


def _items(plan: Plan) -> dict[str, PlanItem]:
    return {i.id: i for i in plan.items}


def test_build_plan_matches_existing_by_name_and_marks_actions() -> None:
    expanded = expand(_content(), SYSTEM, _input(project=RepeatValue(start=1, end=1)))
    notice = (
        Overwrite(GUILD, 0, 0, VIEW_CHANNEL),
        Overwrite("701", 0, VIEW_CHANNEL, 0),
        Overwrite("800", 0, VIEW_CHANNEL, 0),  # 비공개 카테고리의 봇 보기 허용
    )
    state = _state(
        roles=[_role("701", "AH 3기", 3, color=0x7C3AED, hoist=True), _role("900", "운영진", 12)],
        channels=[
            _channel("10", "공지", 4, overwrites=notice),
            _channel("11", "공지사항", 0, "10", topic="옛 주제", overwrites=notice),
            _channel("20", "스터디", 4),
            _channel("21", "스터디", 4),
        ],
    )
    plan = build_plan(expanded, state, super_admin=False)
    items = _items(plan)
    assert (items["role:cohort"].action, items["role:cohort"].target_id) == ("UNCHANGED", "701")
    assert items["role:team:1"].action == "CREATE"
    assert items["role:study:2"].action == "CREATE"
    assert items["role-order"].action == "UPDATE"
    assert items["category:notice"].action == "UNCHANGED"
    assert (items["channel:notice:1"].action, items["channel:notice:1"].changes) == (
        "UPDATE",
        ["주제"],
    )
    # 같은 이름 카테고리가 둘이면 충돌, 그 안의 채널은 건너뜀
    assert items["category:study"].action == "CONFLICT"
    assert items["channel:study:1:1"].action == "SKIP"
    assert items["category:project:1"].action == "CREATE"
    assert items["channel:project:1:1"].spec["category_item"] == "category:project:1"
    # 스터디원 역할 2 + 팀 역할 1 + 프로젝트 카테고리 1 + 회의·음성 2
    assert plan.summary["create"] == 6
    assert plan.summary["conflict"] == 1


def test_build_plan_role_above_bot_is_skipped() -> None:
    expanded = expand(_no_project(), SYSTEM, _input(study=NO_STUDY))
    items = _items(
        build_plan(expanded, _state([_role("701", "AH 3기", 11)], []), super_admin=False)
    )
    assert items["role:cohort"].action == "SKIP"
    assert "role-order" not in items  # 맞출 역할이 없음


def test_build_plan_role_update_lists_changes() -> None:
    expanded = expand(_no_project(), SYSTEM, _input(study=NO_STUDY))
    state = _state([_role("701", "AH 3기", 3, PERMISSION_BITS["ATTACH_FILES"])], [])
    items = _items(build_plan(expanded, state, super_admin=False))
    assert (items["role:cohort"].action, items["role:cohort"].changes) == (
        "UPDATE",
        ["색", "따로 표시", "권한"],
    )


def test_build_plan_dangerous_permission_requires_super_admin() -> None:
    data = example()
    data["roles"][0]["permissions"] = ["ADMINISTRATOR"]
    expanded = expand(_content(data), SYSTEM, _input())
    with pytest.raises(DangerousChange):
        build_plan(expanded, _state([], []), super_admin=False)
    assert build_plan(expanded, _state([], []), super_admin=True).summary["create"] > 0


def test_build_plan_unknown_server_role_overwrite_is_skipped_with_reason() -> None:
    data = example()
    data["categories"][0]["overwrites"].append({"role": "캠프원", "view_channel": "deny"})
    expanded = expand(_content(data), SYSTEM, _input())
    items = _items(build_plan(expanded, _state([], []), super_admin=False))
    assert "서버에 '캠프원' 역할이 없어" in (items["category:notice"].reason or "")
    assert [e["role_name"] for e in items["category:notice"].spec["overwrites"]] == [
        "@everyone",
        "AH 3기",
        "오즈봇",
    ]


def test_build_plan_over_discord_role_limit_rejected() -> None:
    roles = [_role(str(2000 + i), f"역할{i}", 1) for i in range(248)]
    expanded = expand(_content(), SYSTEM, _input())
    with pytest.raises(TemplateInputError) as caught:
        build_plan(expanded, _state(roles, []), super_admin=False)
    assert any("Discord 한도(250개)" in e for e in caught.value.errors)


@pytest.mark.parametrize(
    ("bot_is_admin", "expected"),
    [(False, ["@everyone", "AH 3기", "오즈봇"]), (True, ["@everyone", "AH 3기"])],
)
def test_private_category_keeps_bot_access(bot_is_admin: bool, expected: list[str]) -> None:
    """@everyone 보기 거부(비공개)면 봇 역할에 보기 허용을 더한다 — 봇이 관리자면 필요 없다."""
    expanded = expand(_content(), SYSTEM, _input())
    items = _items(
        build_plan(expanded, _state([], [], bot_is_admin=bot_is_admin), super_admin=False)
    )
    overwrites = items["category:notice"].spec["overwrites"]
    assert [e["role_name"] for e in overwrites] == expected
    if not bot_is_admin:
        assert (overwrites[-1]["view_channel"], overwrites[-1]["send_messages"]) == (
            "allow",
            "inherit",
        )


def test_category_missing_listed_role_is_update() -> None:
    """역할이 카테고리 권한 목록에 없으면(모두 상속이어도) 변경으로 본다."""
    data = example()
    data["categories"][0]["overwrites"][1]["view_channel"] = "inherit"
    data["categories"] = data["categories"][:2]
    expanded = expand(_content(data), SYSTEM, _input(study=NO_STUDY))
    everyone_only = (Overwrite(GUILD, 0, 0, VIEW_CHANNEL), Overwrite("800", 0, VIEW_CHANNEL, 0))
    state = _state(
        [_role("701", "AH 3기", 3)], [_channel("10", "공지", 4, overwrites=everyone_only)]
    )
    items = _items(build_plan(expanded, state, super_admin=False))
    assert (items["category:notice"].action, items["category:notice"].changes) == (
        "UPDATE",
        ["역할별 권한"],
    )


def test_plan_item_json_round_trip() -> None:
    plan = build_plan(expand(_content(), SYSTEM, _input()), _state([], []), super_admin=False)
    for item in plan.items:
        assert PlanItem.from_json(item.to_json()) == item


def test_role_positions() -> None:
    roles = [
        _role(GUILD, "@everyone", 0),
        _role("1", "캠프원", 3),
        _role("2", "팀1", 2),
        _role("3", "기수", 1),
        _role("800", "봇", 4),
        _role("900", "운영진", 5),
    ]
    assert role_positions(roles, GUILD, 4, ["3", "2"]) == [("3", 3), ("2", 2), ("1", 1)]
    assert role_positions(roles, GUILD, 4, ["1", "2"]) == []
    tied = [
        _role(GUILD, "@everyone", 0),
        _role("800", "봇", 3),
        _role("1", "취업집중반", 2),
        _role("2", "도약반", 1),
        _role("3", "수료생", 1),
        _role("4", "캠프원", 1),
    ]
    positions = role_positions(tied, GUILD, 3, ["4", "2"])
    assert positions == [("4", 2), ("2", 1)]  # 위치가 겹친 서버는 템플릿 역할만 봇 아래로


def test_normalize_channel_name_only_text() -> None:
    assert normalize_channel_name("Study  Room", "TEXT") == "study-room"
    assert normalize_channel_name("Study Room", "VOICE") == "Study Room"
