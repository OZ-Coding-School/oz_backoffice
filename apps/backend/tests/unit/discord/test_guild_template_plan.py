"""서버 템플릿 펼치기·계획 (DB-9b·DB-9i, decisions G18·G36).
원본 test_guild_template_content를 옮겨서."""

from typing import Any

import pytest

from app.contexts.discord.domain.guild_template_plan import (
    ApplyInput,
    DangerousChange,
    GuildState,
    Plan,
    PlanItem,
    TemplateInputError,
    build_plan,
    expand,
    normalize_channel_name,
    render,
    role_positions,
)
from app.contexts.discord.domain.guild_templates import (
    GroupOverride,
    RoleStyle,
    TemplateContent,
    content_from_json,
)
from app.contexts.discord.domain.guilds import GuildChannel, GuildRole, Overwrite
from app.contexts.discord.domain.permissions import PERMISSION_BITS, VIEW_CHANNEL
from tests.factories.discord_templates import basic, example

pytestmark = pytest.mark.unit

GUILD = "1000"
SYSTEM = {"과정 코드": "AH", "과정명": "AI 헬스케어", "기수": "3기"}


def _content(data: dict[str, Any] | None = None) -> TemplateContent:
    return content_from_json(data or example())


def _input(
    variables: dict[str, str] | None = None, groups: tuple[str, ...] | None = ("A", "B")
) -> ApplyInput:
    return ApplyInput(
        variables={"프로젝트명": "헬스 앱"} if variables is None else variables, groups=groups
    )


def _cohort_only() -> dict[str, Any]:
    """기수 역할·공지 카테고리만 있는 기본 템플릿."""
    return basic(roles=basic()["roles"][:1], channels=[])


def test_render_fills_names_and_escapes() -> None:
    assert render("{과정 코드} {{팀}} {기수}", SYSTEM) == "AH {팀} 3기"


def test_expand_group_roles_and_items() -> None:
    expanded = expand(_content(), SYSTEM, _input())
    assert [(r.id, r.name, r.repeat_label) for r in expanded.roles] == [
        ("role:cohort", "AH 3기", None),
        # 공통 역할 아래에 그룹마다 그룹 역할 → 역할 구분별 역할
        ("group:1", "프로젝트_A", "팀명"),
        ("group:1:1", "프로젝트_A_리더", "팀명"),
        ("group:1:2", "프로젝트_A_팀원", "팀명"),
        ("group:2", "프로젝트_B", "팀명"),
        ("group:2:1", "프로젝트_B_리더", "팀명"),
        ("group:2:2", "프로젝트_B_팀원", "팀명"),
    ]
    assert expanded.roles[1].color == "#22C55E"
    assert expanded.roles[2].hoist is True
    assert [c.name for c in expanded.categories] == ["공지", "라운지", "프로젝트 A", "프로젝트 B"]
    project = expanded.categories[3]
    assert (project.id, project.repeat_label) == ("category:project:2", "팀명")
    # 같은 그룹의 그룹 역할을 가리킨다
    assert [(o.kind, o.ref) for o in project.overwrites] == [
        ("EVERYONE", "@everyone"),
        ("TEMPLATE", "group:2"),
    ]
    channels = {c.id: c for c in expanded.channels}
    assert (channels["channel:lounge:1:2"].name, channels["channel:lounge:1:2"].topic) == (
        "B-잡담",
        "B · 화요일",
    )
    assert channels["channel:lounge:1:2"].repeat_label == "팀명"
    assert (channels["channel:project:2:1"].name, channels["channel:project:2:1"].topic) == (
        "회의",
        "헬스 앱 · B",
    )
    notice = channels["channel:project:1:3"]
    assert [(o.kind, o.ref, o.send_messages) for o in notice.overwrites] == [
        ("TEMPLATE", "group:1", "deny"),
        ("TEMPLATE", "group:1:1", "allow"),
    ]
    assert channels["channel:notice:1"].topic == "AI 헬스케어 3기 공지"


def test_expand_uses_example_groups_without_input() -> None:
    expanded = expand(_content(), SYSTEM, _input(groups=None))
    assert [c.name for c in expanded.categories][-2:] == ["프로젝트 1팀", "프로젝트 2팀"]


def test_expand_group_overrides_template_then_input_then_default() -> None:
    """그룹 역할 설정 (G38): 템플릿 그룹은 템플릿의 따로 둔 설정, 새 그룹은 적용 입력,
    없으면 새 그룹 기본값."""
    data = example()
    data["group"]["overrides"] = [
        {
            "value": "1팀",
            "role": {"color": "#FF0000"},
            "role_kinds": [{"name": "팀원", "hoist": True}],
        }
    ]
    given = ApplyInput(
        variables={"프로젝트명": "헬스 앱"},
        groups=("1팀", "새팀", "다른팀"),
        group_overrides=(GroupOverride(value="새팀", role=RoleStyle(color="#0000FF")),),
    )
    roles = {r.name: r for r in expand(_content(data), SYSTEM, given).roles}
    assert roles["프로젝트_1팀"].color == "#FF0000"
    assert roles["프로젝트_1팀_리더"].hoist is True  # 기본값 (example 리더는 hoist)
    assert roles["프로젝트_1팀_팀원"].hoist is True
    assert roles["프로젝트_새팀"].color == "#0000FF"
    assert roles["프로젝트_다른팀"].color == "#22C55E"  # 새 그룹 기본값


def test_expand_input_overrides_only_for_new_groups() -> None:
    given = ApplyInput(
        variables={"프로젝트명": "헬스 앱"},
        groups=("1팀", "새팀"),
        group_overrides=(
            GroupOverride(value="1팀", role=RoleStyle()),
            GroupOverride(value="없는팀", role=RoleStyle()),
            GroupOverride(value="새팀", role_kinds=(("코치", RoleStyle()),)),
            GroupOverride(value="새팀"),
        ),
    )
    with pytest.raises(TemplateInputError) as e:
        expand(_content(), SYSTEM, given)
    assert "그룹 '1팀' 역할 설정: 템플릿에 있는 그룹은 템플릿의 설정을 씁니다." in e.value.errors
    assert "그룹 '없는팀' 역할 설정: 그룹 목록에 없는 그룹입니다." in e.value.errors
    assert "그룹 '새팀' 역할 설정: 없는 역할 구분입니다: 코치" in e.value.errors
    assert "그룹 '새팀' 역할 설정: 같은 그룹이 두 번 있습니다." in e.value.errors


def test_expand_group_role_name_without_role_kinds() -> None:
    data = example(kind="LEVEL")
    data["group"].update(role_name="{반 이름}", role_kinds=[])
    data["categories"] = [
        {"key": "level", "name": "{반 이름}", "per_group": True, "channels": [{"name": "질문"}]}
    ]
    expanded = expand(_content(data), SYSTEM, _input(groups=("초급", "중급")))
    assert [r.name for r in expanded.roles] == ["AH 3기", "초급", "중급"]
    assert [c.name for c in expanded.categories] == ["초급", "중급"]


def test_expand_basic_template() -> None:
    expanded = expand(content_from_json(basic()), SYSTEM, ApplyInput())
    assert [r.name for r in expanded.roles] == ["AH 3기", "3기 운영진"]
    assert [(c.name, c.topic) for c in expanded.channels] == [
        ("공지사항", "AI 헬스케어 3기 공지"),
        ("잡담", "화요일 멘토링"),
    ]
    with pytest.raises(TemplateInputError) as caught:
        expand(content_from_json(basic()), SYSTEM, ApplyInput(groups=("A",)))
    assert "과정별 기본 템플릿에는 그룹 목록을 넣지 않습니다." in caught.value.errors


def test_expand_input_errors() -> None:
    with pytest.raises(TemplateInputError) as caught:
        expand(_content(), SYSTEM, ApplyInput(variables={"모름": "x"}, groups=(" ", "A", "A")))
    errors = caught.value.errors
    assert "사용자 변수 '프로젝트명' 값을 입력하세요." in errors
    assert "선언하지 않은 사용자 변수입니다: 모름" in errors
    assert "그룹 목록(팀명) 1번째 값을 입력하세요." in errors
    assert "그룹 목록(팀명): 값 'A'이 겹칩니다." in errors
    with pytest.raises(TemplateInputError) as caught:
        expand(_content(), SYSTEM, _input(groups=()))
    assert "그룹 목록(팀명): 그룹을 하나 이상 넣으세요." in caught.value.errors
    with pytest.raises(TemplateInputError) as caught:
        expand(_content(), SYSTEM, _input(groups=tuple(str(n) for n in range(21))))
    assert "그룹 목록(팀명): 그룹은 20개까지입니다." in caught.value.errors


def test_expand_duplicated_names_rejected() -> None:
    with pytest.raises(TemplateInputError) as caught:
        expand(_content(), SYSTEM, _input(groups=("CS", "cs")))
    assert any("채널 이름 'cs-잡담'이 겹칩니다" in e for e in caught.value.errors)
    data = example()
    data["roles"].append({"key": "dup", "name": "프로젝트_A"})
    with pytest.raises(TemplateInputError) as caught:
        expand(_content(data), SYSTEM, _input())
    assert any("펼친 역할 이름 '프로젝트_A'이 겹칩니다" in e for e in caught.value.errors)


def test_expand_over_discord_role_limit() -> None:
    data = example()
    data["group"]["role_kinds"] = [{"name": f"구분{n}"} for n in range(10)]
    data["roles"] = [{"key": f"r{n}", "name": f"역할 {n}"} for n in range(50)]
    groups = tuple(f"{n}팀" for n in range(20))
    with pytest.raises(TemplateInputError) as caught:
        expand(_content(data), SYSTEM, _input(groups=groups))
    assert any("만들 역할이 270개입니다" in e for e in caught.value.errors)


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
    expanded = expand(_content(), SYSTEM, _input(groups=("1팀",)))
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
            _channel("20", "라운지", 4),
            _channel("21", "라운지", 4),
        ],
    )
    plan = build_plan(expanded, state, super_admin=False)
    items = _items(plan)
    assert (items["role:cohort"].action, items["role:cohort"].target_id) == ("UNCHANGED", "701")
    assert items["group:1"].action == "CREATE"
    assert items["group:1:2"].action == "CREATE"
    assert items["role-order"].action == "UPDATE"
    assert items["category:notice"].action == "UNCHANGED"
    assert (items["channel:notice:1"].action, items["channel:notice:1"].changes) == (
        "UPDATE",
        ["주제"],
    )
    # 같은 이름 카테고리가 둘이면 충돌, 그 안의 채널은 건너뜀
    assert items["category:lounge"].action == "CONFLICT"
    assert items["channel:lounge:1:1"].action == "SKIP"
    assert items["category:project:1"].action == "CREATE"
    assert items["channel:project:1:1"].spec["category_item"] == "category:project:1"
    # 그룹 역할 3 + 프로젝트 카테고리 1 + 회의·음성·공지 3
    assert plan.summary["create"] == 7
    assert plan.summary["conflict"] == 1


def test_build_plan_role_above_bot_is_skipped() -> None:
    expanded = expand(_content(_cohort_only()), SYSTEM, ApplyInput())
    items = _items(
        build_plan(expanded, _state([_role("701", "AH 3기", 11)], []), super_admin=False)
    )
    assert items["role:cohort"].action == "SKIP"
    assert "role-order" not in items  # 맞출 역할이 없음


def test_build_plan_role_update_lists_changes() -> None:
    expanded = expand(_content(_cohort_only()), SYSTEM, ApplyInput())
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
    data = _cohort_only()
    data["categories"][0]["overwrites"][1]["view_channel"] = "inherit"
    expanded = expand(_content(data), SYSTEM, ApplyInput())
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
