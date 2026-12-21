"""Slack 출결 아침 요약 (decisions T58 ①②⑥, T59, 계획 AT-13b-2). 순수 함수만 둔다.

- 매일 08:00, Slack 운영진 알림을 켠 진행 중 기수 중 전날이 감시일인 기수에 보낸다(T59 ①).
- 전날 확인 대기 히스토리(수업 중·하루 마감 모두)를 수강생별로 자세히 보여 주고, 그 앞 7일의
  확인 대기는 '지난 미확인 N건'으로만 센다(T59 ②). 둘 다 없으면 '특이사항 없음'.
- 버튼 없이 히스토리 화면 링크 하나(T59 ③), 담당 조교 + 운영 매니저는 항상 태그(T59 ④).
- 모양(T74): 즉시 알림과 같이 왼쪽 색 띠(확인할 것이 있으면 주황·특이사항 없음이면 초록) 안에
  제목 줄(📋·날짜·태그) → 굵은 '과정 이름 N기' → 건수 → 수강생별 목록 → 초록 [확인 필요 보기 ↗].
"""

import hashlib
import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from app.contexts.attendance.domain.alerts import (
    DONE_COLOR,
    PENDING_COLOR,
    WEEKDAYS,
    SlackMessage,
    detail,
    title,
)
from app.contexts.attendance.domain.enums import DeliveryChannel, DeliveryKind
from app.contexts.attendance.domain.history_check import HistoryRecord
from app.shared.time import KST

PAST_DAYS = 7  # '지난 미확인'을 세는 날 수 (전날 앞 7일, T59 ②)
MAX_STUDENTS = 40  # 한 메시지에 자세히 보여 줄 수강생 수 (Slack 블록 50개 제한)


def summary_delivery_id(cohort_id: uuid.UUID, day: date) -> str:
    """아침 요약의 발송 id (기수 × 요약할 날마다 하나)."""
    key = f"{DeliveryKind.DAILY_SUMMARY}:{cohort_id}:{day.isoformat()}:{DeliveryChannel.SLACK}"
    return hashlib.sha256(key.encode()).hexdigest()


def past_range(day: date) -> tuple[date, date]:
    """'지난 미확인'을 세는 기간 (요약할 날 앞 7일, 양끝 포함)."""
    return day - timedelta(days=PAST_DAYS), day - timedelta(days=1)


@dataclass(frozen=True, slots=True)
class SummaryContext:
    day: date  # 요약할 날 (전날)
    cohort_label: str  # 예: "AI 헬스케어 7기"
    pending: Sequence[HistoryRecord]  # 그날 확인 대기
    student_names: dict[uuid.UUID, str]
    past_pending: int  # 그 앞 7일의 확인 대기 수
    break_limit_minutes: int
    tag_slack_ids: Sequence[str]  # 조교 + 매니저 (Slack ID가 있는 사람만)
    histories_url: str


def _day_label(day: date) -> str:
    return f"{day.month}/{day.day}({WEEKDAYS[day.weekday()]})"


def _line(history: HistoryRecord, break_limit_minutes: int) -> str:
    at = f"{history.occurred_at.astimezone(KST):%H:%M}"
    found = detail(history, break_limit_minutes)
    return f"• {title(history)} · {at}" + (f" · {found}" if found else "")


def render_summary(context: SummaryContext) -> SlackMessage:
    head = f"📋 *출결 아침 요약* · {_day_label(context.day)}"
    if context.tag_slack_ids:
        head += "  " + " ".join(f"<@{i}>" for i in context.tag_slack_ids)
    blocks: list[dict[str, Any]] = [
        {"type": "section", "text": {"type": "mrkdwn", "text": head}},
        {"type": "section", "text": {"type": "mrkdwn", "text": f"*{context.cohort_label}*"}},
    ]
    by_student: dict[uuid.UUID, list[HistoryRecord]] = defaultdict(list)
    for history in sorted(context.pending, key=lambda h: (h.occurred_at, h.id)):
        by_student[history.student_id].append(history)

    def name(student_id: uuid.UUID) -> str:
        return context.student_names.get(student_id, "(이름 없음)")

    students = sorted(by_student, key=lambda s: (name(s), str(s)))
    pending_count = len(context.pending)
    if students:
        blocks.append(_context(f"전날 확인 대기 {pending_count}건 · 수강생 {len(students)}명"))
        for student_id in students[:MAX_STUDENTS]:
            lines = [_line(h, context.break_limit_minutes) for h in by_student[student_id]]
            text = f"*{name(student_id)}*\n" + "\n".join(lines)
            blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": text}})
        hidden = len(students) - MAX_STUDENTS
        if hidden > 0:
            blocks.append(_context(f"외 {hidden}명은 출결 정정 화면에서 확인하세요."))
    elif context.past_pending == 0:
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": "✅ 특이사항 없음"}})
    else:
        blocks.append(_context("전날 확인 대기 없음"))
    if context.past_pending:
        blocks.append(_context(f"⏳ 지난 미확인 {context.past_pending}건 (최근 {PAST_DAYS}일)"))
    blocks.append(
        {
            "type": "actions",
            "elements": [
                {
                    "type": "button",
                    "action_id": "attendance_histories_open",
                    "text": {"type": "plain_text", "text": "확인 필요 보기 ↗"},
                    "url": context.histories_url,
                    "style": "primary",
                }
            ],
        }
    )
    if students:
        result = f"확인 대기 {pending_count}건"
    elif context.past_pending:
        result = f"지난 미확인 {context.past_pending}건"
    else:
        result = "특이사항 없음"
    text = f"출결 아침 요약 · {context.cohort_label} · {_day_label(context.day)} · {result}"
    color = PENDING_COLOR if students or context.past_pending else DONE_COLOR
    return SlackMessage(text=text, blocks=blocks, color=color)


def _context(text: str) -> dict[str, Any]:
    return {"type": "context", "elements": [{"type": "mrkdwn", "text": text}]}
