"""Slack 운영진 즉시 알림 (재설계 문서 15~18번, decisions T74·T86·T87). 순수 함수만 둔다.

- 종류: 1회 휴식 제한 초과 · 1일 휴식 제한 초과 · 훈련 불참 발생 · 결석 처리 대상
  (`notices.slack_alert_kind`). 기수 설정에서 종류별로 끌 수 있다(T87 ①).
- 모양(T74): 왼쪽 색 띠 안에 `⚠️ *알림 이름*  @태그` → `• 라벨: 값` 줄 → [상세 보기 ↗] →
  작은 글씨 안내(재설계 문서의 `#-` 줄).
- 태그(T86 ②): 휴식 알림은 기수 담당 조교만, 결석 처리 대상은 조교 + 과정 운영 매니저.
- 1회 초과(R-3b, T88): 결정 대기면 [제재 없음](사유 창)·[경고 처리](확인 창) 버튼을 붙인다.
  처리되면 ✅·초록 띠로 바꾸고 버튼 대신 처리 줄(고른 것·처리일시·처리자)을 붙인다. 경고 처리로
  그달 경고가 2회 이상이면 '외출 처리 대상' 안내를 붙인다.
- 보낼 때와 고칠 때 모두 지금 휴식 상태로 다시 만든다.
"""

import hashlib
import json
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from app.contexts.attendance.domain.enums import (
    DeliveryChannel,
    DeliveryKind,
    SlackAlertKind,
    WarningDecision,
)
from app.contexts.attendance.domain.history_record import HistoryRecord
from app.contexts.attendance.domain.notices import MANAGER_TAGGED, NoticeValues, hm
from app.contexts.attendance.domain.state import IntervalRow
from app.contexts.attendance.domain.warning import REASON_MAX_LENGTH, is_outing_target
from app.shared.time import KST

DETAIL_LINK_ACTION = "attendance_history_open"  # 링크 버튼도 action_id가 있어야 한다
NO_SANCTION_ACTION = "attendance_warning_no_sanction"
WARN_ACTION = "attendance_warning_warn"
WARNING_ACTIONS = frozenset({NO_SANCTION_ACTION, WARN_ACTION})
NO_SANCTION_CALLBACK = "attendance_warning_no_sanction"
REASON_BLOCK = "reason"
PENDING_COLOR = "#E8912D"  # 주황 띠
DONE_COLOR = "#2EB67D"  # 초록 띠 (처리 완료, T74)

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
    decided_by: str | None = None  # 처리자 표시 (`<@U…>` 또는 이름). 자동 처리면 None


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
        case _:  # 기수 × 날짜 요약은 `summaries`가 그린다
            return [], []


def decided_break(context: AlertContext) -> IntervalRow | None:
    """처리된 1회 초과 휴식 (처리 전이거나 다른 알림이면 None)."""
    interval = context.history.interval
    if context.kind is not SlackAlertKind.BREAK_OVER_LIMIT or interval is None:
        return None
    if interval.warning_decision not in (WarningDecision.NO_SANCTION, WarningDecision.WARNED):
        return None
    return interval


def _pending_break(context: AlertContext) -> IntervalRow | None:
    interval = context.history.interval
    if context.kind is not SlackAlertKind.BREAK_OVER_LIMIT or interval is None:
        return None
    return interval if interval.warning_decision is WarningDecision.PENDING else None


def _done_lines(interval: IntervalRow, decided_by: str | None) -> list[str]:
    if interval.warning_decision is WarningDecision.WARNED:
        choice = "경고 처리"
    else:
        choice = f"제재 없음 ({interval.warning_reason or ''})"
    when = f"{interval.decided_at.astimezone(KST):%m.%d %H:%M}" if interval.decided_at else ""
    who = decided_by if interval.decided_by_id is not None and decided_by else "자동"
    return [f"처리: {choice}", f"처리일시: {when} ({who})"]


def render(context: AlertContext) -> SlackMessage:
    title = TITLES[context.kind]
    done = decided_break(context)
    head = f"{'✅' if done else '⚠️'} *{title}*"
    if context.tags:
        head += "  " + " ".join(f"<@{i}>" for i in context.tags)
    items, notes = _lines(context.kind, context.values)
    if done is not None:
        items = [*items, *_done_lines(done, context.decided_by)]
        if done.warning_decision is not None and is_outing_target(
            done.warning_decision, context.values.monthly_warnings
        ):
            notes = [
                *notes,
                f"해당 수강생은 월 경고 {context.values.monthly_warnings}회 누적으로 출결 정정"
                "(외출 처리) 대상입니다.",
            ]
    lines = [head, f"• 대상: {context.target}", *(f"• {line}" for line in items)]
    buttons: list[dict[str, Any]] = []
    pending = _pending_break(context)
    if pending is not None:
        buttons = _warning_buttons(context.history.cohort_id, pending.id)
    blocks: list[dict[str, Any]] = [
        _section("\n".join(lines)),
        {
            "type": "actions",
            "block_id": f"history:{context.history.id}",
            "elements": [*buttons, _detail_button(context.detail_url)],
        },
    ]
    if notes:
        blocks.append(
            {"type": "context", "elements": [{"type": "mrkdwn", "text": "\n".join(notes)}]}
        )
    color = DONE_COLOR if done is not None else PENDING_COLOR
    return SlackMessage(text=f"{title} | {context.target}", blocks=blocks, color=color)


def _warning_buttons(cohort_id: uuid.UUID, break_id: uuid.UUID) -> list[dict[str, Any]]:
    value = f"{cohort_id}:{break_id}"
    return [
        {
            "type": "button",
            "action_id": NO_SANCTION_ACTION,
            "text": {"type": "plain_text", "text": "제재 없음"},
            "value": value,
        },
        {
            "type": "button",
            "action_id": WARN_ACTION,
            "text": {"type": "plain_text", "text": "경고 처리"},
            "value": value,
            "style": "danger",
            "confirm": {
                "title": {"type": "plain_text", "text": "경고 처리"},
                "text": {
                    "type": "mrkdwn",
                    "text": "경고 1회를 부여하고 수강생에게 경고 부여 확정 DM을 보냅니다. "
                    "처리는 바꿀 수 없습니다.",
                },
                "confirm": {"type": "plain_text", "text": "경고 처리"},
                "deny": {"type": "plain_text", "text": "취소"},
            },
        },
    ]


def parse_warning_value(value: str) -> tuple[uuid.UUID, uuid.UUID] | None:
    """버튼 값 `기수 id:휴식 id`."""
    cohort, _, break_id = value.partition(":")
    try:
        return uuid.UUID(cohort), uuid.UUID(break_id)
    except ValueError:
        return None


@dataclass(frozen=True, slots=True)
class WarningRequest:
    """[제재 없음] 사유 창에 담아 두는 값."""

    cohort_id: uuid.UUID
    break_id: uuid.UUID
    channel_id: str


def no_sanction_modal(request: WarningRequest, heading: str) -> dict[str, Any]:
    """[제재 없음] 사유 창 (사유 필수)."""
    metadata = {
        "cohort_id": str(request.cohort_id),
        "break_id": str(request.break_id),
        "channel_id": request.channel_id,
    }
    return {
        "type": "modal",
        "callback_id": NO_SANCTION_CALLBACK,
        "private_metadata": json.dumps(metadata),
        "title": {"type": "plain_text", "text": "제재 없음"},
        "submit": {"type": "plain_text", "text": "확인"},
        "close": {"type": "plain_text", "text": "취소"},
        "blocks": [
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": f"{heading}\n경고 없이 처리합니다. 처리는 바꿀 수 없습니다.",
                },
            },
            {
                "type": "input",
                "block_id": REASON_BLOCK,
                "label": {"type": "plain_text", "text": "사유"},
                "element": {
                    "type": "plain_text_input",
                    "action_id": REASON_BLOCK,
                    "multiline": True,
                    "max_length": REASON_MAX_LENGTH,
                },
            },
        ],
    }


def parse_warning_request(metadata: str) -> WarningRequest | None:
    try:
        data = json.loads(metadata)
        return WarningRequest(
            cohort_id=uuid.UUID(data["cohort_id"]),
            break_id=uuid.UUID(data["break_id"]),
            channel_id=str(data["channel_id"]),
        )
    except (ValueError, KeyError, TypeError):
        return None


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
