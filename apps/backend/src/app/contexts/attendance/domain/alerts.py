"""Slack 운영진 즉시 알림 (decisions T58 ①②④·⑫, 계획 AT-13a). 순수 함수만 둔다.

- 수업 중 생기는 확인 필요 히스토리(ZEP 입실 지연·1회 휴식 초과·하루 휴식 초과·조기 퇴실·재입실)만
  즉시 보낸다. 하루 마감 항목은 아침 요약(AT-13b)에 넣는다.
- 모양: 한 줄 제목(유형·수강생·기수) + 근거 줄 + 담당 조교 태그 + 버튼.
  확인 대기면 [정정 처리] 링크 버튼(AT-13b에서 [정정 불필요]·[휴식으로 처리]를 더한다),
  처리됐으면 버튼 없이 처리 줄(정정 불필요·휴식 처리·정정 요청함 + 처리자·시각)을 붙인다.
- 보낼 때와 고칠 때 모두 지금 히스토리 상태로 다시 만든다(보내기 전에 처리됐으면 처리 줄과 함께).
"""

import hashlib
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.contexts.attendance.domain.enums import (
    BreakKind,
    CheckResult,
    CheckStatus,
    DeliveryChannel,
    DeliveryKind,
    HistoryType,
)
from app.contexts.attendance.domain.history_check import HistoryRecord
from app.shared.time import KST

# 수업 중 생겨 즉시 알리는 확인 필요 유형 (T58 ①)
IN_CLASS_ALERT_TYPES = frozenset(
    {
        HistoryType.ZEP_LATE_ENTRY,
        HistoryType.BREAK_OVER_LIMIT,
        HistoryType.DAILY_BREAK_EXCEEDED,
        HistoryType.EARLY_EXIT,
        HistoryType.REENTRY,
    }
)

TYPE_LABELS: dict[HistoryType, str] = {
    HistoryType.FIRST_ENTRY: "최초 입실",
    HistoryType.READY: "수강 준비 완료",
    HistoryType.EXIT: "퇴실",
    HistoryType.REENTRY: "재입실",
    HistoryType.ZEP_LATE_ENTRY: "ZEP 입실 지연",
    HistoryType.BREAK_OVER_LIMIT: "1회 휴식 초과",
    HistoryType.DAILY_BREAK_EXCEEDED: "하루 휴식 초과",
    HistoryType.EARLY_EXIT: "조기 퇴실",
    HistoryType.LATE_CHECKOUT: "늦은 퇴실",
    HistoryType.NO_CHECKOUT: "미퇴실",
    HistoryType.NO_PARTICIPATION: "종일 미참여",
}
WEEKDAYS = "월화수목금토일"


def alert_delivery_id(history_id: uuid.UUID) -> str:
    """히스토리 즉시 알림의 발송 id (결정적 해시, 히스토리마다 하나).

    DB의 `encode(sha256(convert_to('HISTORY_ALERT:' || id || ':SLACK', 'UTF8')), 'hex')`와 같다.
    """
    key = f"{DeliveryKind.HISTORY_ALERT}:{history_id}:{DeliveryChannel.SLACK}"
    return hashlib.sha256(key.encode()).hexdigest()


@dataclass(frozen=True, slots=True)
class AlertContext:
    """알림을 만들 때 필요한 값 (서비스가 모은다)."""

    history: HistoryRecord
    student_name: str
    cohort_label: str  # 예: "AIG 7기"
    break_limit_minutes: int
    assistant_slack_ids: Sequence[str]  # 태그할 조교 (Slack ID가 있는 사람만)
    correction_url: str  # [정정 처리] 링크
    checked_by_name: str | None = None


@dataclass(frozen=True, slots=True)
class SlackMessage:
    text: str  # 알림·검색용 대체 글
    blocks: list[dict[str, Any]]


def _at(value: datetime) -> str:
    local = value.astimezone(KST)
    return f"{local.month}/{local.day}({WEEKDAYS[local.weekday()]}) {local:%H:%M}"


def _hm(value: datetime) -> str:
    return f"{value.astimezone(KST):%H:%M}"


def title(history: HistoryRecord) -> str:
    label = TYPE_LABELS[history.type]
    interval = history.interval
    if (
        history.type is HistoryType.BREAK_OVER_LIMIT
        and interval is not None
        and interval.over_limit_seq
    ):
        return f"{label} (이번 달 {interval.over_limit_seq}번째)"
    return label


def evidence(history: HistoryRecord, break_limit_minutes: int) -> str:
    """근거 줄 (시각 · 무엇이 있었는지)."""
    at = _at(history.occurred_at)
    interval = history.interval
    match history.type:
        case HistoryType.ZEP_LATE_ENTRY:
            return f"{at} · 이 시각까지 ZEP 입실·카메라 ON이 없음"
        case HistoryType.BREAK_OVER_LIMIT if interval is not None:
            span = (
                f"{_hm(interval.started_at)}~{_hm(interval.ended_at)} ({interval.minutes}분)"
                if interval.ended_at is not None
                else f"{_hm(interval.started_at)}부터"
            )
            return f"{at} · 카메라 OFF {span} / 제한 {break_limit_minutes}분"
        case HistoryType.DAILY_BREAK_EXCEEDED:
            return f"{at} · 오늘 휴식 합계가 하루 총량을 넘음"
        case HistoryType.EARLY_EXIT if interval is not None:
            return f"{at} · {_hm(interval.started_at)} ZEP 퇴장 후 돌아오지 않음"
        case HistoryType.REENTRY if interval is not None and interval.ended_at is not None:
            return (
                f"{at} · ZEP 퇴장 {_hm(interval.started_at)} → 재입장 "
                f"{_hm(interval.ended_at)} ({interval.minutes}분)"
            )
        case _:
            return at


def processed_line(history: HistoryRecord, checked_by_name: str | None) -> str | None:
    """처리 줄. 확인 대기면 None."""
    if history.check_status is not CheckStatus.DONE or history.checked_at is None:
        return None
    who = checked_by_name or "운영진"
    when = _at(history.checked_at)
    if history.check_result is CheckResult.CORRECTION_REQUESTED:
        return f"📝 정정 요청함 · {who} · {when}"
    interval = history.interval
    if (
        history.type is HistoryType.REENTRY
        and interval is not None
        and interval.kind is BreakKind.ZEP_EXIT
        and interval.counted_as_break
    ):
        return f"☕ 휴식으로 처리 · {who} · {when}"
    return f"✅ 정정 불필요 · {who} · {when}"


def render(context: AlertContext) -> SlackMessage:
    history = context.history
    head = f"*{title(history)}* · {context.student_name} ({context.cohort_label})"
    lines = [evidence(history, context.break_limit_minutes)]
    if context.assistant_slack_ids:
        lines.append("담당: " + " ".join(f"<@{i}>" for i in context.assistant_slack_ids))
    done = processed_line(history, context.checked_by_name)
    emoji = "⚪" if done else "🟠"
    blocks: list[dict[str, Any]] = [
        {"type": "section", "text": {"type": "mrkdwn", "text": f"{emoji} {head}"}},
        {"type": "context", "elements": [{"type": "mrkdwn", "text": "\n".join(lines)}]},
    ]
    if done:
        blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": done}]})
    else:
        blocks.append(
            {
                "type": "actions",
                "block_id": f"history:{history.id}",
                "elements": [
                    {
                        "type": "button",
                        "action_id": "attendance_correction_open",
                        "text": {"type": "plain_text", "text": "정정 처리 ↗"},
                        "url": context.correction_url,
                    }
                ],
            }
        )
    text = f"{title(history)} · {context.student_name} ({context.cohort_label})"
    return SlackMessage(text=text, blocks=blocks)
