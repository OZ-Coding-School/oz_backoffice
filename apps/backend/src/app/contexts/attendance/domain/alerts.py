"""Slack 운영진 즉시 알림 (재설계 문서 15~18번, decisions T74·T86·T87). 순수 함수만 둔다.

- 종류: 1회 휴식 제한 초과 · 1일 휴식 제한 초과 · 훈련 불참 발생 · 결석 처리 대상
  (`notices.slack_alert_kind`). 기수 설정에서 종류별로 끌 수 있다(T87 ①).
- 모양(T74): 왼쪽 색 띠 안에 `⚠️ *알림 이름*  @태그` → `• 라벨: 값` 줄 → [상세 보기 ↗] →
  작은 글씨 안내(재설계 문서의 `#-` 줄).
- 태그(T86 ②): 휴식 알림은 기수 담당 조교만, 결석 처리 대상은 조교 + 과정 운영 매니저.
- 1회 초과의 [제재 없음]·[경고 처리] 버튼은 R-3b에서 붙인다(T86 ①).
"""

import hashlib
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from app.contexts.attendance.domain.enums import (
    DeliveryChannel,
    DeliveryKind,
    SlackAlertKind,
)
from app.contexts.attendance.domain.history_record import HistoryRecord
from app.contexts.attendance.domain.notices import MANAGER_TAGGED, NoticeValues, hm

DETAIL_LINK_ACTION = "attendance_history_open"  # 링크 버튼도 action_id가 있어야 한다
PENDING_COLOR = "#E8912D"  # 주황 띠

TITLES: dict[SlackAlertKind, str] = {
    SlackAlertKind.BREAK_OVER_LIMIT: "1회 휴식 제한 초과 알림",
    SlackAlertKind.DAILY_BREAK_OVER: "1일 휴식 제한 초과 알림",
    SlackAlertKind.NON_PARTICIPATION: "1일 휴식 제한 초과로 인한 훈련 불참 발생 알림",
    SlackAlertKind.ABSENCE_TARGET: "훈련 불참 누적으로 인한 결석 처리 대상자 알림",
}
_WATCH_NOTE = "100분의 50미만 출석으로 인한 결석 위험 감시 대상입니다."


def history_url(frontend: str, history: HistoryRecord) -> str:
    """수강생 출결 상세에서 그 날·그 히스토리 패널을 연 주소 (FA-4)."""
    return (
        f"{frontend}/admin/attendance/students/{history.student_id}"
        f"?cohort={history.cohort_id}&date={history.attend_date.isoformat()}"
        f"&history={history.id}"
    )


def alert_delivery_id(history_id: uuid.UUID) -> str:
    """히스토리 즉시 알림의 발송 id (결정적 해시, 히스토리마다 하나).

    DB의 `encode(sha256(convert_to('HISTORY_ALERT:' || id || ':SLACK', 'UTF8')), 'hex')`와 같다.
    """
    key = f"{DeliveryKind.HISTORY_ALERT}:{history_id}:{DeliveryChannel.SLACK}"
    return hashlib.sha256(key.encode()).hexdigest()


def alert_tags(
    kind: SlackAlertKind, assistants: Sequence[str], managers: Sequence[str]
) -> tuple[str, ...]:
    """태그할 Slack 멤버 ID (중복 없이, 조교 먼저, T86 ②)."""
    tagged = [*assistants, *(managers if kind in MANAGER_TAGGED else ())]
    return tuple(dict.fromkeys(tagged))


@dataclass(frozen=True, slots=True)
class AlertContext:
    """알림을 만들 때 필요한 값 (서비스가 모은다)."""

    kind: SlackAlertKind
    history: HistoryRecord
    values: NoticeValues
    target: str  # '대상' 값: 과정 이름 N기 수강생 (예: "AI 헬스케어 7기 홍길동")
    tags: Sequence[str]  # 태그할 Slack 멤버 ID
    detail_url: str  # [상세 보기] 링크 (수강생 출결 상세의 그 히스토리)


@dataclass(frozen=True, slots=True)
class SlackMessage:
    text: str  # 알림·검색용 대체 글
    blocks: list[dict[str, Any]]
    color: str | None = None  # 왼쪽 색 띠 (있으면 블록을 첨부 안에 넣는다)


def _lines(kind: SlackAlertKind, v: NoticeValues) -> tuple[list[str], list[str]]:
    """(• 줄, 작은 글씨 안내)."""
    match kind:
        case SlackAlertKind.BREAK_OVER_LIMIT:
            month = v.day.month
            return [
                f"휴식 시작: {hm(v.break_start)}",
                f"경과 시간: {v.break_minutes}분 (휴식 제한 기준 - {v.break_limit}분)",
                f"{month}월 누적 경고 횟수: {v.monthly_warnings}회",
            ], []
        case SlackAlertKind.DAILY_BREAK_OVER:
            return [
                f"금일 휴식 시간 누계: {v.total_break}분 (일일 휴식 제한 기준 - {v.daily_limit}분)",
            ], [
                "해당 수강생은 현 시간부로 일일 휴식 제한 초과로 이후 휴식시간은 훈련 "
                "불참시간으로 간주됩니다.",
                _WATCH_NOTE,
            ]
        case SlackAlertKind.NON_PARTICIPATION:
            over = v.non_participation
            return [
                f"금일 휴식 시간 누계: {v.total_break}분 "
                f"(일일 휴식 제한 기준 - {v.daily_limit}분, {over}분 초과)",
                f"훈련 불참 간주 시간: {over}분",
            ], [
                "해당 수강생은 이미 일일 휴식 제한을 초과한 상태로 이후 휴식시간은 훈련 "
                "불참시간으로 간주됩니다.",
                _WATCH_NOTE,
            ]
        case SlackAlertKind.ABSENCE_TARGET:
            return [f"훈련 불참 시간: {v.non_participation}분"], [
                "해당 수강생은 금일 훈련 불참 시간이 일일 소정 훈련 시간의 절반을 초과하여 "
                "100분의 50미만 출석으로 인한 결석 처리 대상입니다.",
            ]


def render(context: AlertContext) -> SlackMessage:
    title = TITLES[context.kind]
    head = f"⚠️ *{title}*"
    if context.tags:
        head += "  " + " ".join(f"<@{i}>" for i in context.tags)
    items, notes = _lines(context.kind, context.values)
    lines = [head, f"• 대상: {context.target}", *(f"• {line}" for line in items)]
    blocks: list[dict[str, Any]] = [
        _section("\n".join(lines)),
        {
            "type": "actions",
            "block_id": f"history:{context.history.id}",
            "elements": [_detail_button(context.detail_url)],
        },
    ]
    if notes:
        blocks.append(
            {"type": "context", "elements": [{"type": "mrkdwn", "text": "\n".join(notes)}]}
        )
    return SlackMessage(text=f"{title} | {context.target}", blocks=blocks, color=PENDING_COLOR)


def _section(text: str) -> dict[str, Any]:
    return {"type": "section", "text": {"type": "mrkdwn", "text": text}}


def _detail_button(url: str) -> dict[str, Any]:
    return {
        "type": "button",
        "action_id": DETAIL_LINK_ACTION,
        "text": {"type": "plain_text", "text": "상세 보기 ↗"},
        "url": url,
        "style": "primary",
    }
