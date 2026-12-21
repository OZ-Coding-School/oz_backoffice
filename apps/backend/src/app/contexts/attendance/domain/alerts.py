"""Slack 운영진 즉시 알림 (decisions T58 ①②④·⑫, 계획 AT-13a). 순수 함수만 둔다.

- 수업 중 생기는 확인 필요 히스토리(ZEP 입실 지연·1회 휴식 초과·하루 휴식 초과·ZEP 퇴실 제한
  초과·훈련 참여 시간 절반 미만·조기 퇴실)만 즉시 보낸다. 하루 마감 항목은 아침 요약(AT-13b)에
  넣는다.
- 모양(T74): 왼쪽 색 띠(확인 대기 주황·처리 완료 초록) 안에 제목 줄(이모지·유형·담당 조교
  태그) → 굵은 '과정 이름 N기 | 수강생' → 흐린 발생 시각 → 굵은 라벨의 근거 → [상세 보기 ↗].
  처리는 Slack에서 하지 않고 수강생 출결 상세의 히스토리 패널에서 한다(T70, T58 ③ 변경).
  처리됐으면 제목에 '✅ … · 처리 완료', 처리 줄(고른 것 + 처리자·시각)을 더하고 버튼은 기본색.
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
DETAIL_LINK_ACTION = "attendance_history_open"  # 링크 버튼도 action_id가 있어야 한다
PENDING_COLOR = "#E8912D"  # 확인 대기 (주황 띠)
DONE_COLOR = "#2EB67D"  # 처리 완료 (초록 띠)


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
    checked_by_name: str | None = None


@dataclass(frozen=True, slots=True)
class SlackMessage:
    text: str  # 알림·검색용 대체 글
    blocks: list[dict[str, Any]]
    color: str | None = None  # 왼쪽 색 띠 (있으면 블록을 첨부 안에 넣는다)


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


def evidence_label(history: HistoryRecord) -> str:
    """근거 줄의 굵은 라벨 (예: '카메라 OFF', 'ZEP 퇴실')."""
    interval = history.interval
    if interval is not None and history.type in (
        HistoryType.BREAK_OVER_LIMIT,
        HistoryType.EXIT_OVER_LIMIT,
    ):
        return "카메라 OFF" if interval.kind is BreakKind.CAMERA_OFF else "ZEP 퇴실"
    return "내용"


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
        return f"📝 출결 정정 완료 · {who} · {when}"
    if history.check_result is CheckResult.EARLY_EXIT_FOLLOWED:
        return f"➡️ 조기 퇴실로 이어짐 · {when}"
    interval = history.interval
    if is_exit_check(history) and interval is not None and interval.ended_at is not None:
        if interval.counted_as_break and interval.over_limit_seq is not None:
            return f"☕ 휴식으로 처리 + 경고 1회 · {who} · {when}"
        if interval.counted_as_break:
            return f"☕ 휴식으로 처리 · {who} · {when}"
        return f"✅ 조치 없음 (휴식에 넣지 않음) · {who} · {when}"
    if history.type is HistoryType.BREAK_OVER_LIMIT and interval is not None:
        if interval.warning_canceled:
            return f"↩️ 경고 취소 · {who} · {when}"
        return f"✅ 조치 없음 (경고 유지) · {who} · {when}"
    return f"✅ 조치 없음 · {who} · {when}"


def is_exit_check(history: HistoryRecord) -> bool:
    """ZEP 퇴실 구간 처리를 고르는 히스토리 (제한 초과·예전 확인 필요 재입실)."""
    interval = history.interval
    return (
        history.type in (HistoryType.EXIT_OVER_LIMIT, HistoryType.REENTRY)
        and interval is not None
        and interval.kind is BreakKind.ZEP_EXIT
    )


def render(context: AlertContext) -> SlackMessage:
    history = context.history
    done = processed_line(history, context.checked_by_name)
    head = f"✅ *{title(history)}* · 처리 완료" if done else f"🟠 *{title(history)}*"
    if context.assistant_slack_ids:
        head += "  " + " ".join(f"<@{i}>" for i in context.assistant_slack_ids)
    blocks: list[dict[str, Any]] = [
        _section(head),
        _section(f"*{context.cohort_label} | {context.student_name}*"),
        {"type": "context", "elements": [{"type": "mrkdwn", "text": _at(history.occurred_at)}]},
    ]
    found = detail(history, context.break_limit_minutes)
    if found:
        blocks.append(_section(f"*{evidence_label(history)}:* {_strip_kind(found)}"))
    if done:
        blocks.append(_section(f"*처리:* {done}"))
    blocks.append(
        {
            "type": "actions",
            "block_id": f"history:{history.id}",
            "elements": [_detail_button(context.detail_url, primary=not done)],
        }
    )
    text = f"{title(history)} · {context.cohort_label} | {context.student_name}"
    return SlackMessage(text=text, blocks=blocks, color=DONE_COLOR if done else PENDING_COLOR)


def _strip_kind(found: str) -> str:
    """근거에서 라벨로 뺀 앞말('카메라 OFF ', 'ZEP 퇴실 ')을 지운다."""
    for kind in ("카메라 OFF ", "ZEP 퇴실 "):
        if found.startswith(kind):
            return found[len(kind) :]
    return found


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
