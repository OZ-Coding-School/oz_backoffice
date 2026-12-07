"""서버 템플릿 예시 구성 (원본 07 문서 5장 예시를 G18 한글 변수로)."""

import copy
from typing import Any

EXAMPLE: dict[str, Any] = {
    "variables": [
        {"name": "프로젝트명", "default": None},
        {"name": "멘토링 요일", "default": "화요일"},
    ],
    "repeat_sets": [
        # 숫자 범위 → {프로젝트 팀 번호}, 값 목록 → {주제} (G31)
        {"key": "project", "label": "프로젝트 팀", "kind": "RANGE", "default_end": 2},
        {"key": "study", "label": "주제", "kind": "LIST", "default_values": ["알고리즘"]},
    ],
    "roles": [
        {"key": "cohort", "name": "{과정 코드} {기수}", "color": "#7C3AED", "hoist": True},
        {"key": "study", "name": "{주제} 스터디원", "list_repeat": "study"},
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
            "key": "study",
            "name": "스터디",
            "channels": [
                {"name": "스터디-{주제}", "list_repeat": "study", "topic": "{주제} · {멘토링 요일}"}
            ],
        },
        {
            "key": "project",
            "name": "프로젝트 {프로젝트 팀 번호}팀",
            "range_repeat": "project",
            "own_role": {
                "key": "team",
                "name": "{과정 코드} {기수} 프로젝트 {프로젝트 팀 번호}팀",
            },
            "overwrites": [
                {"role": "@everyone", "view_channel": "deny"},
                {"role": "team", "view_channel": "allow"},
            ],
            "channels": [
                {
                    "name": "회의",
                    "topic": "{프로젝트명} · {프로젝트 팀 번호}팀",
                    "sync_permissions": True,
                },
                {"type": "VOICE", "name": "음성", "sync_permissions": True},
            ],
        },
    ],
}


def example(**overrides: Any) -> dict[str, Any]:
    content = copy.deepcopy(EXAMPLE)
    content.update(overrides)
    return content
