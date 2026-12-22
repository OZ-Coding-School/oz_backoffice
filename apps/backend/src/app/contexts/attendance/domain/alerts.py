"""Slack 운영진 즉시 알림 (decisions T58 ①④·T74·T75·T84 ③). 순수 함수만 둔다.

- 즉시 알리는 유형은 R-3에서 새 문구와 함께 정한다(T81). R-2에서는 비워 둔다(T84 ③).
- 모양(T74·T75): 왼쪽 색 띠 안의 한 블록. `⚠️ *유형 알림*  @조교` → `*과정 이름 N기 수강생*` →
  `• 사유: 날짜 시각 설명` → [상세 보기 ↗].
"""

import hashlib
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.contexts.attendance.domain.enums import DeliveryChannel, DeliveryKind, HistoryType
from app.contexts.attendance.domain.history_record import HistoryRecord
from app.contexts.attendance.domain.state import IntervalRow
from app.shared.time import KST

# 즉시 알리는 유형 (R-3에서 정함, T84 ③)
IN_CLASS_ALERT_TYPES: frozenset[HistoryType] = frozenset()

TYPE_LABELS: dict[HistoryType, str] = {
    HistoryType.ZEP_ENTER: "ZEP 입장",
    HistoryType.ZEP_EXIT: "ZEP 퇴장",
    HistoryType.READY: "수강 준비 완료",
    HistoryType.BREAK_START: "휴식 시작",
    HistoryType.BREAK_END: "휴식 종료",
    HistoryType.QR_MISSING: "QR 미스캔",
    HistoryType.ZEP_ABSENT: "ZEP 미입실",
    HistoryType.CAMERA_OFF: "카메라 OFF",
    HistoryType.BREAK_OVER_LIMIT: "1회 휴식 제한 초과",
    HistoryType.DAILY_BREAK_OVER: "1일 휴식 제한 초과",
    HistoryType.OUTING_TARGET: "외출 처리 대상",
    HistoryType.ABSENCE_TARGET: "결석 처리 대상",
    HistoryType.NO_CHECKOUT: "미퇴실",
}
WEEKDAYS = "월화수목금토일"
DETAIL_LINK_ACTION = "attendance_history_open"  # 링크 버튼도 action_id가 있어야 한다
PENDING_COLOR = "#E8912D"  # 주황 띠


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


@dataclass(frozen=True, slots=True)
class AlertContext:
    """알림을 만들 때 필요한 값 (서비스가 모은다)."""

    history: HistoryRecord
    student_name: str
    cohort_label: str  # 예: "AI 헬스케어 7기"
    break_limit_minutes: int
    assistant_slack_ids: Sequence[str]  # 태그할 조교 (Slack ID가 있는 사람만)
    detail_url: str  # [상세 보기] 링크 (수강생 출결 상세의 그 히스토리)


@dataclass(frozen=True, slots=True)
class SlackMessage:
    text: str  # 알림·검색용 대체 글
    blocks: list[dict[str, Any]]
    color: str | None = None  # 왼쪽 색 띠 (있으면 블록을 첨부 안에 넣는다)


def _hm(value: datetime) -> str:
    return f"{value.astimezone(KST):%H:%M}"


def _span(interval: IntervalRow) -> str:
    if interval.ended_at is None:
        return f"{_hm(interval.started_at)}부터"
    return f"{_hm(interval.started_at)}~{_hm(interval.ended_at)} ({interval.minutes}분)"


def detail(history: HistoryRecord, break_limit_minutes: int) -> str | None:
    """근거에서 시각을 뺀 설명. 없으면 None."""
    interval = history.interval
    match history.type:
        case HistoryType.BREAK_OVER_LIMIT if interval is not None:
            return f"휴식 {_span(interval)} / 1회 제한 {break_limit_minutes}분"
        case HistoryType.BREAK_END if interval is not None and interval.overflow_minutes:
            return f"휴식 {_span(interval)} 중 {interval.overflow_minutes}분 훈련 불참"
        case HistoryType.BREAK_END if interval is not None:
            return f"휴식 {_span(interval)}"
        case HistoryType.DAILY_BREAK_OVER:
            return "오늘 휴식 합계가 1일 제한을 넘음"
        case HistoryType.ABSENCE_TARGET:
            return "훈련 불참이 소정 훈련 시간의 절반 이상"
        case HistoryType.NO_CHECKOUT:
            return "그날 24:00까지 HRD 퇴실 기록 없음"
        case _:
            return None


def _day(value: datetime) -> str:
    local = value.astimezone(KST)
    return f"{local.month}/{local.day}({WEEKDAYS[local.weekday()]})"


def reason(history: HistoryRecord, break_limit_minutes: int) -> str:
    """사유 줄 (날짜 시각 + 설명)."""
    when = f"{_day(history.occurred_at)} {_hm(history.occurred_at)}"
    found = detail(history, break_limit_minutes)
    return f"{when} {found}" if found else when


def render(context: AlertContext) -> SlackMessage:
    history = context.history
    kind = f"{TYPE_LABELS[history.type]} 알림"
    who = f"{context.cohort_label} {context.student_name}"
    head = f"⚠️ *{kind}*"
    if context.assistant_slack_ids:
        head += "  " + " ".join(f"<@{i}>" for i in context.assistant_slack_ids)
    lines = [head, f"*{who}*", f"• 사유: {reason(history, context.break_limit_minutes)}"]
    blocks: list[dict[str, Any]] = [
        _section("\n".join(lines)),
        {
            "type": "actions",
            "block_id": f"history:{history.id}",
            "elements": [_detail_button(context.detail_url, primary=True)],
        },
    ]
    return SlackMessage(text=f"{kind} | {who}", blocks=blocks, color=PENDING_COLOR)


def _section(text: str) -> dict[str, Any]:
    return {"type": "section", "text": {"type": "mrkdwn", "text": text}}


def _detail_button(url: str, *, primary: bool) -> dict[str, Any]:
    button: dict[str, Any] = {
        "type": "button",
        "action_id": DETAIL_LINK_ACTION,
        "text": {"type": "plain_text", "text": "상세 보기 ↗"},
        "url": url,
    }
    if primary:
        button["style"] = "primary"
    return button
