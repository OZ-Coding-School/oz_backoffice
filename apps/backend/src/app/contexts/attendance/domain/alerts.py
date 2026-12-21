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
from datetime import datetime, timedelta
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
from app.contexts.attendance.domain.schedule import DaySchedule
from app.contexts.attendance.domain.state import IntervalRow, minutes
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
    facts: "DayFacts | None" = None  # 사유 줄의 숫자 (없으면 숫자 없이)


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


# 즉시 알림 제목의 유형 이름 (T78: 운영진이 바로 알아보게)
ALERT_TITLES: dict[HistoryType, str] = {
    **TYPE_LABELS,
    HistoryType.ZEP_LATE_ENTRY: "ZEP 미입실",
    HistoryType.BREAK_OVER_LIMIT: "휴식 시간 초과",
    HistoryType.EXIT_OVER_LIMIT: "ZEP 이탈 시간 초과",
    HistoryType.DAILY_BREAK_EXCEEDED: "하루 휴식 총량 초과",
    HistoryType.LOW_PARTICIPATION: "결석 처리 필요",
    HistoryType.EARLY_EXIT: "조기 퇴실(미복귀)",
}


@dataclass(frozen=True, slots=True)
class DayFacts:
    """사유 줄에 넣는 그날 숫자 (T78). 발송 서비스가 기수 설정·그날 구간으로 만든다."""

    at: datetime  # 합계를 센 기준 시각
    break_total: int  # 하루 휴식 합계 (카메라 OFF + 휴식으로 본 ZEP 이탈)
    break_allowance: int  # 하루 휴식 총량
    absent: int  # 미참여 시간 (시작 ~ 준비 전 + 모든 구간)
    training: int  # 소정 훈련 시간
    entry_deadline: datetime  # ZEP 입실 마감 (이 분까지 정상)
    entry_is_hrd: bool  # ZEP 입실 마감이 HRD 입실 마감과 같은지 (미입실 유예 0분)
    end: datetime  # 수업 종료


def _until(row: IntervalRow, at: datetime, schedule: DaySchedule) -> int:
    if row.started_at >= at:
        return 0
    if row.ended_at is not None and row.ended_at <= at:
        return row.minutes
    return minutes(schedule.counted(row.started_at, at))


def day_facts(
    schedule: DaySchedule,
    ready_at: datetime | None,
    intervals: Sequence[IntervalRow],
    occurred_at: datetime,
    now: datetime,
) -> DayFacts:
    """기준 시각은 지금(일이 생긴 뒤 ~ 수업 종료 사이로 맞춤). 계산은 수강생 DM과 같다."""
    at = max(occurred_at, min(now, schedule.end))
    breaks = sum(
        _until(r, at, schedule)
        for r in intervals
        if r.kind is BreakKind.CAMERA_OFF or r.counted_as_break
    )
    late_until = at if ready_at is None else min(ready_at, at)
    absent = minutes(schedule.counted(schedule.start, late_until)) + sum(
        _until(r, at, schedule) for r in intervals
    )
    deadline = schedule.zep_grace_deadline
    return DayFacts(
        at=at,
        break_total=breaks,
        break_allowance=minutes(schedule.daily_break_allowance(ready_at)),
        absent=absent,
        training=minutes(schedule.training_time),
        entry_deadline=deadline,
        entry_is_hrd=deadline + timedelta(minutes=1) == schedule.late_entry_from,
        end=schedule.end,
    )


def _day(value: datetime) -> str:
    local = value.astimezone(KST)
    return f"{local.month}/{local.day}({WEEKDAYS[local.weekday()]})"


def _range(interval: IntervalRow) -> str:
    if interval.ended_at is None:
        return f"{_hm(interval.started_at)}부터"
    return f"{_hm(interval.started_at)}~{_hm(interval.ended_at)}"


def reason(history: HistoryRecord, break_limit_minutes: int, facts: DayFacts | None = None) -> str:
    """사유 줄 (날짜 + 무엇이 있었는지 + 숫자, T78)."""
    interval = history.interval
    day = _day(history.occurred_at)
    at = _hm(history.occurred_at)
    limit = break_limit_minutes
    match history.type:
        case HistoryType.BREAK_OVER_LIMIT | HistoryType.EXIT_OVER_LIMIT if interval is not None:
            camera = interval.kind is BreakKind.CAMERA_OFF
            if interval.ended_at is None:
                start = _hm(interval.started_at)
                what = f"{start}부터 카메라 꺼짐" if camera else f"{start} ZEP 퇴장 후 미복귀"
                return f"{day} {what} (회당 제한 {limit}분 초과)"
            what = "카메라 꺼짐" if camera else "ZEP 이탈"
            over = max(0, interval.minutes - limit)
            return (
                f"{day} {_range(interval)} {what} {interval.minutes}분 "
                f"(회당 제한 {limit}분, {over}분 초과)"
            )
        case HistoryType.ZEP_LATE_ENTRY if facts is not None:
            which = "HRD 입실 마감" if facts.entry_is_hrd else "ZEP 입실 마감"
            return f"{day} {which} {_hm(facts.entry_deadline)}까지 ZEP 입실·카메라 ON 없음"
        case HistoryType.ZEP_LATE_ENTRY:
            return f"{day} {at}까지 ZEP 입실·카메라 ON 없음"
        case HistoryType.DAILY_BREAK_EXCEEDED if facts is not None:
            over = max(0, facts.break_total - facts.break_allowance)
            return (
                f"{day} {_hm(facts.at)} 기준 휴식 합계 {facts.break_total}분 "
                f"(하루 제한 {facts.break_allowance}분, {over}분 초과)"
            )
        case HistoryType.LOW_PARTICIPATION if facts is not None:
            return (
                f"{day} {_hm(facts.at)} 기준 미참여 {facts.absent}분, "
                f"소정 훈련 시간 {facts.training}분의 50% 넘음"
            )
        case HistoryType.EARLY_EXIT if interval is not None:
            until = f"수업 종료 {_hm(facts.end)}" if facts is not None else "수업 종료"
            return f"{day} {_hm(interval.started_at)} ZEP 퇴장 후 {until}까지 미복귀"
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
    lines.append(f"• 사유: {reason(history, context.break_limit_minutes, context.facts)}")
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
