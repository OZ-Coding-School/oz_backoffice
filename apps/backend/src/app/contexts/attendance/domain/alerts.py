"""Slack 운영진 즉시 알림 (decisions T58 ①②④·⑫, 계획 AT-13a). 순수 함수만 둔다.

- 수업 중 생기는 확인 필요 히스토리(ZEP 입실 지연·1회 휴식 초과·하루 휴식 초과·ZEP 퇴실 제한
  초과·훈련 참여 시간 절반 미만·조기 퇴실)만 즉시 보낸다. 하루 마감 항목은 아침 요약(AT-13b)에
  넣는다.
- 모양(T74·T75): 왼쪽 색 띠(확인 대기 주황·처리 완료 초록) 안의 한 블록.
  `⚠️ *유형 알림*  @조교` → `*과정 이름 N기 수강생*` → `• N월 경고 누적: 3회`(1회 휴식 초과만) →
  `• 사유: 날짜 근거` → (처리 뒤) `• 처리일시: 날짜 시각 (@처리자)` → [상세 보기 ↗].
  처리 뒤 제목은 `✅ *[처리완료] 유형 알림*`, 버튼은 기본색. 처리는 Slack에서 하지 않고 수강생
  출결 상세의 히스토리 패널에서 한다(T70, T58 ③ 변경).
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
    checked_by_slack_id: str | None = None  # 처리자 태그 (없으면 이름)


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


# 즉시 알림 제목의 유형 이름 (T75: 1회 휴식 초과는 '휴식 초과', T77: ZEP 퇴실 제한 초과는
# 'ZEP 중도 퇴실 후 재입실', 훈련 참여 시간 절반 미만은 '결석 처리 필요 대상자(…)')
ALERT_TITLES: dict[HistoryType, str] = {
    **TYPE_LABELS,
    HistoryType.BREAK_OVER_LIMIT: "휴식 초과",
    HistoryType.EXIT_OVER_LIMIT: "ZEP 중도 퇴실 후 재입실",
    HistoryType.LOW_PARTICIPATION: "결석 처리 필요 대상자(100분의 50미만 출석)",
}


def _day(value: datetime) -> str:
    local = value.astimezone(KST)
    return f"{local.month}/{local.day}({WEEKDAYS[local.weekday()]})"


def _range(interval: IntervalRow) -> str:
    if interval.ended_at is None:
        return f"{_hm(interval.started_at)}부터"
    return f"{_hm(interval.started_at)}~{_hm(interval.ended_at)}"


def reason(history: HistoryRecord, break_limit_minutes: int) -> str:
    """사유 줄 (날짜 + 무엇이 있었는지, T75)."""
    interval = history.interval
    day = _day(history.occurred_at)
    at = _hm(history.occurred_at)
    limit = f"(회당 휴식 제한 {break_limit_minutes}분)"
    match history.type:
        case HistoryType.EXIT_OVER_LIMIT if interval is not None:
            return (
                f"{day} {_range(interval)} ZEP 퇴장 (회당 휴식 제한 {break_limit_minutes}분 초과)"
            )
        case HistoryType.BREAK_OVER_LIMIT if interval is not None:
            what = "카메라 꺼짐" if interval.kind is BreakKind.CAMERA_OFF else "ZEP 퇴장"
            return f"{day} {_range(interval)} {what} {limit}"
        case HistoryType.ZEP_LATE_ENTRY:
            return f"{day} {at}까지 ZEP 입실·카메라 ON 없음"
        case HistoryType.EARLY_EXIT if interval is not None:
            return f"{day} {_hm(interval.started_at)} ZEP 퇴장 후 돌아오지 않음"
    found = detail(history, break_limit_minutes)
    return f"{day} {at} {found}" if found else f"{day} {at}"


def _month_count(history: HistoryRecord) -> str | None:
    """'N월 경고 누적' 줄 값 (1회 휴식 초과만)."""
    interval = history.interval
    if history.type is not HistoryType.BREAK_OVER_LIMIT or interval is None:
        return None
    month = f"{history.attend_date.month}월 경고 누적"
    if interval.warning_canceled:
        return f"{month}: 경고 취소"
    if interval.over_limit_seq:
        return f"{month}: {interval.over_limit_seq}회"
    return None


def _processed_at(context: AlertContext) -> str | None:
    """처리일시 줄 값. 확인 대기면 None."""
    history = context.history
    if history.check_status is not CheckStatus.DONE or history.checked_at is None:
        return None
    when = _at(history.checked_at)
    if history.check_result is CheckResult.EARLY_EXIT_FOLLOWED:
        return f"{when} (조기 퇴실로 이어짐)"
    if context.checked_by_slack_id:
        return f"{when} (<@{context.checked_by_slack_id}>)"
    return f"{when} ({context.checked_by_name or '운영진'})"


def render(context: AlertContext) -> SlackMessage:
    history = context.history
    processed = _processed_at(context)
    kind = f"{ALERT_TITLES[history.type]} 알림"
    who = f"{context.cohort_label} {context.student_name}"
    head = f"✅ *[처리완료] {kind}*" if processed else f"⚠️ *{kind}*"
    if context.assistant_slack_ids:
        head += "  " + " ".join(f"<@{i}>" for i in context.assistant_slack_ids)
    lines = [head, f"*{who}*"]
    count = _month_count(history)
    if count:
        lines.append(f"• {count}")
    lines.append(f"• 사유: {reason(history, context.break_limit_minutes)}")
    if processed:
        lines.append(f"• 처리일시: {processed}")
    blocks: list[dict[str, Any]] = [
        _section("\n".join(lines)),
        {
            "type": "actions",
            "block_id": f"history:{history.id}",
            "elements": [_detail_button(context.detail_url, primary=not processed)],
        },
    ]
    text = f"{'[처리완료] ' if processed else ''}{kind} | {who}"
    return SlackMessage(text=text, blocks=blocks, color=DONE_COLOR if processed else PENDING_COLOR)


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
