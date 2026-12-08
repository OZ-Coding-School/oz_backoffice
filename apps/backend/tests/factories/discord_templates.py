"""서버 템플릿 예시 구성 (원본 07 문서 5장 예시를 G18 한글 변수·G36 그룹형으로)."""

import copy
from typing import Any

# 프로젝트형: 그룹 목록 {팀명} 예시 1팀·2팀, 역할 구분 리더·팀원 (G36)
EXAMPLE: dict[str, Any] = {
    "kind": "PROJECT",
    "variables": [
        {"name": "프로젝트명", "default": None},
        {"name": "멘토링 요일", "default": "화요일"},
    ],
    "group": {
        "role_name": "프로젝트_{팀명}",
        "example_values": ["1팀", "2팀"],
        "role": {"color": "#22C55E"},
        "role_kinds": [
            {"name": "리더", "role_name": "프로젝트_{팀명}_리더", "hoist": True},
            {"name": "팀원", "role_name": "프로젝트_{팀명}_팀원"},
        ],
    },
    "roles": [
        {"key": "cohort", "name": "{과정 코드} {기수}", "color": "#7C3AED", "hoist": True},
    ],
    "categories": [
        {
            "key": "notice",
            "name": "공지",
            "overwrites": [
                {"role": "@everyone", "view_channel": "deny"},
                {"role": "cohort", "view_channel": "allow"},
            ],
            "channels": [
                {"name": "공지사항", "topic": "{과정명} {기수} 공지", "sync_permissions": True}
            ],
        },
        {
            "key": "lounge",
            "name": "라운지",
            "channels": [
                {"name": "{팀명}-잡담", "per_group": True, "topic": "{팀명} · {멘토링 요일}"}
            ],
        },
        {
            "key": "project",
            "name": "프로젝트 {팀명}",
            "per_group": True,
            "overwrites": [
                {"role": "@everyone", "view_channel": "deny"},
                {"role": "@group", "view_channel": "allow"},
            ],
            "channels": [
                {"name": "회의", "topic": "{프로젝트명} · {팀명}", "sync_permissions": True},
                {"type": "VOICE", "name": "음성", "sync_permissions": True},
                {
                    "name": "공지",
                    "overwrites": [
                        {"role": "@group", "view_channel": "allow", "send_messages": "deny"},
                        {"role": "@group:리더", "send_messages": "allow"},
                    ],
                },
            ],
        },
    ],
}

# 과정별 기본 템플릿 (반복 없음)
BASIC: dict[str, Any] = {
    "kind": "BASIC",
    "variables": [{"name": "멘토링 요일", "default": "화요일"}],
    "roles": [
        {"key": "cohort", "name": "{과정 코드} {기수}", "color": "#7C3AED", "hoist": True},
        {"key": "staff", "name": "{기수} 운영진"},
    ],
    "categories": [
        {
            "key": "notice",
            "name": "공지",
            "overwrites": [
                {"role": "@everyone", "view_channel": "deny"},
                {"role": "cohort", "view_channel": "allow"},
            ],
            "channels": [
                {"name": "공지사항", "topic": "{과정명} {기수} 공지", "sync_permissions": True}
            ],
        },
    ],
    "channels": [{"name": "잡담", "topic": "{멘토링 요일} 멘토링"}],
}


def example(**overrides: Any) -> dict[str, Any]:
    content = copy.deepcopy(EXAMPLE)
    content.update(overrides)
    return content


def basic(**overrides: Any) -> dict[str, Any]:
    content = copy.deepcopy(BASIC)
    content.update(overrides)
    return content
