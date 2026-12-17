"""Slack 운영진 즉시 알림 (decisions T58 ①②④·⑫, 계획 AT-13a). 순수 함수만 둔다.

- 수업 중 생기는 확인 필요 히스토리(ZEP 입실 지연·1회 휴식 초과·하루 휴식 초과·ZEP 퇴실 제한
  초과·훈련 참여 시간 절반 미만·조기 퇴실)만 즉시 보낸다. 하루 마감 항목은 아침 요약(AT-13b)에
  넣는다.
- 모양: 한 줄 제목(유형·수강생·기수) + 근거 줄 + 담당 조교 태그 + 버튼.
  확인 대기면 유형별 버튼(T61 ⑧) — 1회 휴식 초과 [경고 유지]·[경고 취소], ZEP 퇴실 구간이
  있는 제한 초과·재입실 [휴식 처리]·[휴식 + 경고]·[휴식 아님], 그 밖 [정정 불필요] — 과
  [정정 처리 ↗](링크).
  링크가 아닌 버튼은 사유 창을 열고 확인 완료로 처리한다(AT-13b, T58 ③).
  처리됐으면 버튼 없이 처리 줄(고른 것 + 처리자·시각)을 붙인다.
- 보낼 때와 고칠 때 모두 지금 히스토리 상태로 다시 만든다(보내기 전에 처리됐으면 처리 줄과 함께).
"""

import hashlib
import json
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.contexts.attendance.domain.enums import (
    BreakKind,
    BreakTreatment,
    CheckResult,
    CheckStatus,
    DeliveryChannel,
    DeliveryKind,
    HistoryType,
    WarningDecision,
)
from app.contexts.attendance.domain.history_check import HistoryRecord, can_warn
from app.contexts.attendance.domain.state import IntervalRow
from app.shared.time import KST

# 수업 중 생겨 즉시 알리는 확인 필요 유형 (T58 ①)
IN_CLASS_ALERT_TYPES = frozenset(
    {
        HistoryType.ZEP_LATE_ENTRY,
        HistoryType.BREAK_OVER_LIMIT,
        HistoryType.DAILY_BREAK_EXCEEDED,
        HistoryType.EXIT_OVER_LIMIT,
        HistoryType.LOW_PARTICIPATION,
        HistoryType.EARLY_EXIT,
    }
)

TYPE_LABELS: dict[HistoryType, str] = {
    HistoryType.FIRST_ENTRY: "최초 입실",
    HistoryType.READY: "수강 준비 완료",
    HistoryType.EXIT: "퇴실",
    HistoryType.MID_EXIT: "중도 퇴실",
    HistoryType.REENTRY: "재입실",
    HistoryType.EXIT_OVER_LIMIT: "ZEP 퇴실 제한 초과",
    HistoryType.ZEP_LATE_ENTRY: "ZEP 입실 지연",
    HistoryType.BREAK_OVER_LIMIT: "1회 휴식 초과",
    HistoryType.DAILY_BREAK_EXCEEDED: "하루 휴식 초과",
    HistoryType.LOW_PARTICIPATION: "훈련 참여 시간 절반 미만",
    HistoryType.EARLY_EXIT: "조기 퇴실",
    HistoryType.LATE_CHECKOUT: "늦은 퇴실",
    HistoryType.NO_CHECKOUT: "미퇴실",
    HistoryType.NO_PARTICIPATION: "종일 미참여",
}
WEEKDAYS = "월화수목금토일"

# Slack 버튼·사유 창 (AT-13b, T58 ③·T61 ⑧)
ACTION_NO_CORRECTION = "attendance_no_correction"
ACTION_BREAK = "attendance_break"
ACTION_BREAK_WARNING = "attendance_break_warning"
ACTION_NOT_BREAK = "attendance_not_break"
ACTION_KEEP_WARNING = "attendance_keep_warning"
ACTION_CANCEL_WARNING = "attendance_cancel_warning"
ACTION_CORRECTION_LINK = "attendance_correction_open"
CHECK_CALLBACK = "attendance_history_check"
MEMO_BLOCK = "memo"
MEMO_MAX_LENGTH = 1000


@dataclass(frozen=True, slots=True)
class CheckAction:
    title: str  # 버튼·사유 창 제목
    note: str  # 사유 창 안내
    treatment: BreakTreatment | None = None
    warning: WarningDecision | None = None


CHECK_ACTIONS: dict[str, CheckAction] = {
    ACTION_NO_CORRECTION: CheckAction("정정 불필요", "출결 정정 없이 확인 완료로 둡니다."),
    ACTION_BREAK: CheckAction(
        "휴식 처리",
        "이 퇴실 구간을 경고 없이 하루 휴식에 넣고 하루 휴식 총량을 다시 봅니다(장애 등).",
        treatment=BreakTreatment.BREAK,
    ),
    ACTION_BREAK_WARNING: CheckAction(
        "휴식 + 경고",
        "이 퇴실 구간을 하루 휴식에 넣고 그달 경고 1회를 더합니다(단순 휴식).",
        treatment=BreakTreatment.BREAK_WITH_WARNING,
    ),
    ACTION_NOT_BREAK: CheckAction(
        "휴식 아님",
        "이 퇴실 구간을 휴식에 넣지 않습니다. 출결 영향이 있으면 정정 기록을 따로 만드세요.",
        treatment=BreakTreatment.NOT_BREAK,
    ),
    ACTION_KEEP_WARNING: CheckAction(
        "경고 유지", "이 1회 휴식 초과 경고를 그대로 둡니다.", warning=WarningDecision.KEEP
    ),
    ACTION_CANCEL_WARNING: CheckAction(
        "경고 취소",
        "이 1회 휴식 초과 경고를 취소하고 그달 경고 순번을 다시 매깁니다(장애 등).",
        warning=WarningDecision.CANCEL,
    ),
}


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
    if history.type is HistoryType.BREAK_OVER_LIMIT and interval is not None:
        if interval.warning_canceled:
            return f"{label} (경고 취소)"
        if interval.over_limit_seq:
            return f"{label} (이번 달 {interval.over_limit_seq}번째)"
    return label


def _span(interval: IntervalRow) -> str:
    if interval.ended_at is None:
        return f"{_hm(interval.started_at)}부터"
    return f"{_hm(interval.started_at)}~{_hm(interval.ended_at)} ({interval.minutes}분)"


def evidence(history: HistoryRecord, break_limit_minutes: int) -> str:
    """근거 줄 (시각 · 무엇이 있었는지)."""
    at = _at(history.occurred_at)
    found = detail(history, break_limit_minutes)
    return f"{at} · {found}" if found else at


def detail(history: HistoryRecord, break_limit_minutes: int) -> str | None:
    """근거에서 시각을 뺀 설명. 없으면 None."""
    interval = history.interval
    match history.type:
        case HistoryType.ZEP_LATE_ENTRY:
            return "이 시각까지 ZEP 입실·카메라 ON이 없음"
        case HistoryType.BREAK_OVER_LIMIT if interval is not None:
            what = "카메라 OFF" if interval.kind is BreakKind.CAMERA_OFF else "ZEP 퇴실"
            return f"{what} {_span(interval)} / 제한 {break_limit_minutes}분"
        case HistoryType.EXIT_OVER_LIMIT if interval is not None:
            return f"ZEP 퇴실 {_span(interval)} / 제한 {break_limit_minutes}분"
        case HistoryType.DAILY_BREAK_EXCEEDED:
            return "오늘 휴식 합계가 하루 총량을 넘음"
        case HistoryType.LOW_PARTICIPATION:
            return "미참여 시간이 소정 훈련 시간의 절반을 넘음"
        case HistoryType.EARLY_EXIT if interval is not None:
            return f"{_hm(interval.started_at)} ZEP 퇴장 후 돌아오지 않음"
        case HistoryType.REENTRY if interval is not None and interval.ended_at is not None:
            return (
                f"ZEP 퇴장 {_hm(interval.started_at)} → 재입장 "
                f"{_hm(interval.ended_at)} ({interval.minutes}분)"
            )
        case HistoryType.LATE_CHECKOUT:
            return "퇴실 마감 뒤 HRD 퇴실"
        case HistoryType.NO_CHECKOUT:
            return "퇴실 마감까지 HRD 퇴실 기록 없음"
        case HistoryType.NO_PARTICIPATION:
            return "그날 ZEP 입실 + 카메라 ON이 한 번도 없음"
        case _:
            return None


def processed_line(history: HistoryRecord, checked_by_name: str | None) -> str | None:
    """처리 줄. 확인 대기면 None."""
    if history.check_status is not CheckStatus.DONE or history.checked_at is None:
        return None
    who = checked_by_name or "운영진"
    when = _at(history.checked_at)
    if history.check_result is CheckResult.CORRECTION_REQUESTED:
        return f"📝 정정 요청함 · {who} · {when}"
    if history.check_result is CheckResult.EARLY_EXIT_FOLLOWED:
        return f"➡️ 조기 퇴실로 이어짐 · {when}"
    interval = history.interval
    if is_exit_check(history) and interval is not None and interval.ended_at is not None:
        if interval.counted_as_break and interval.over_limit_seq is not None:
            return f"☕ 휴식 처리 + 경고 · {who} · {when}"
        if interval.counted_as_break:
            return f"☕ 휴식 처리 · {who} · {when}"
        return f"🚫 휴식에 넣지 않음 · {who} · {when}"
    if history.type is HistoryType.BREAK_OVER_LIMIT and interval is not None:
        if interval.warning_canceled:
            return f"↩️ 경고 취소 · {who} · {when}"
        return f"⚠️ 경고 유지 · {who} · {when}"
    return f"✅ 정정 불필요 · {who} · {when}"


def is_exit_check(history: HistoryRecord) -> bool:
    """ZEP 퇴실 구간 처리를 고르는 히스토리 (제한 초과·예전 확인 필요 재입실)."""
    interval = history.interval
    return (
        history.type in (HistoryType.EXIT_OVER_LIMIT, HistoryType.REENTRY)
        and interval is not None
        and interval.kind is BreakKind.ZEP_EXIT
    )


def check_actions(history: HistoryRecord) -> tuple[str, ...]:
    """이 히스토리에 보일 확인 버튼 (T61 ⑧)."""
    if is_exit_check(history):
        return (ACTION_BREAK, ACTION_BREAK_WARNING, ACTION_NOT_BREAK)
    if history.type is HistoryType.BREAK_OVER_LIMIT and history.interval is not None:
        if not can_warn(history.interval):  # 휴식에 넣지 않은 ZEP 퇴실 구간은 취소만
            return (ACTION_CANCEL_WARNING,)
        return (ACTION_KEEP_WARNING, ACTION_CANCEL_WARNING)
    return (ACTION_NO_CORRECTION,)


def action_value(history: HistoryRecord) -> str:
    return f"{history.cohort_id}:{history.id}"


def parse_action_value(value: str) -> tuple[uuid.UUID, uuid.UUID] | None:
    """버튼 값 → (기수 id, 히스토리 id). 형식이 아니면 None."""
    cohort, _, history = value.partition(":")
    try:
        return uuid.UUID(cohort), uuid.UUID(history)
    except ValueError:
        return None


@dataclass(frozen=True, slots=True)
class CheckRequest:
    """사유 창에 담아 두는 값 (`private_metadata`)."""

    action: str
    cohort_id: uuid.UUID
    history_id: uuid.UUID
    channel_id: str  # 안내를 보낼 채널 (누른 메시지의 채널)


def check_modal(request: CheckRequest, heading: str) -> dict[str, Any]:
    """확인 버튼의 사유 창."""
    action = CHECK_ACTIONS[request.action]
    note = action.note
    metadata = {
        "action": request.action,
        "cohort_id": str(request.cohort_id),
        "history_id": str(request.history_id),
        "channel_id": request.channel_id,
    }
    return {
        "type": "modal",
        "callback_id": CHECK_CALLBACK,
        "private_metadata": json.dumps(metadata),
        "title": {"type": "plain_text", "text": action.title},
        "submit": {"type": "plain_text", "text": "확인"},
        "close": {"type": "plain_text", "text": "취소"},
        "blocks": [
            {"type": "section", "text": {"type": "mrkdwn", "text": f"{heading}\n{note}"}},
            {
                "type": "input",
                "block_id": MEMO_BLOCK,
                "label": {"type": "plain_text", "text": "사유"},
                "element": {
                    "type": "plain_text_input",
                    "action_id": MEMO_BLOCK,
                    "multiline": True,
                    "max_length": MEMO_MAX_LENGTH,
                },
            },
        ],
    }


def parse_check_request(metadata: str) -> CheckRequest | None:
    try:
        data = json.loads(metadata)
        request = CheckRequest(
            action=str(data["action"]),
            cohort_id=uuid.UUID(str(data["cohort_id"])),
            history_id=uuid.UUID(str(data["history_id"])),
            channel_id=str(data.get("channel_id") or ""),
        )
    except (ValueError, KeyError, TypeError):
        return None
    return request if request.action in CHECK_ACTIONS else None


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
                "elements": _buttons(context),
            }
        )
    text = f"{title(history)} · {context.student_name} ({context.cohort_label})"
    return SlackMessage(text=text, blocks=blocks)


def _buttons(context: AlertContext) -> list[dict[str, Any]]:
    value = action_value(context.history)
    buttons: list[dict[str, Any]] = []
    for i, action_id in enumerate(check_actions(context.history)):
        button: dict[str, Any] = {
            "type": "button",
            "action_id": action_id,
            "text": {"type": "plain_text", "text": CHECK_ACTIONS[action_id].title},
            "value": value,
        }
        if i == 0:
            button["style"] = "primary"
        buttons.append(button)
    buttons.append(
        {
            "type": "button",
            "action_id": ACTION_CORRECTION_LINK,
            "text": {"type": "plain_text", "text": "정정 처리 ↗"},
            "url": context.correction_url,
        }
    )
    return buttons
