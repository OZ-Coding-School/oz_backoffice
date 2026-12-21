"""Slack 출결 아침 요약 (decisions T58 ①②⑥, T59, T76, 계획 AT-13b-2). 순수 함수만 둔다.

- 매일 08:00, Slack 운영진 알림을 켠 진행 중 기수 중 전날이 감시일인 기수에 보낸다(T59 ①).
- 전날 확인 대기(수업 중·하루 마감 모두)는 건수·유형별 건수·대상 인원(이름)만, 그 앞 7일의
  확인 대기는 '최근 7일 미확인 N건'으로 센다(T59 ②, T76). 둘 다 없으면 '특이사항 없음'.
  시각·사유는 [확인 필요 항목 보기]에서 본다.
- 버튼 없이 히스토리 화면 링크 하나(T59 ③), 담당 조교 + 운영 매니저는 항상 태그(T59 ④).
- 모양(T74·T76): 왼쪽 색 띠(확인할 것이 있으면 주황·없으면 초록) 안의 한 블록
  `📋 *날짜 과정 이름 N기 출결 아침 요약*  @태그` → `• 확인 대기: N건 (유형 N건 · …)` →
  `• 대상 인원: M명 (이름 5명까지, 넘으면 '외 N명')` → `• 최근 7일 미확인: N건` →
  초록 [확인 필요 항목 보기 ↗].
"""

import hashlib
import uuid
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from app.contexts.attendance.domain.alerts import (
    ALERT_TITLES,
    DONE_COLOR,
    PENDING_COLOR,
    WEEKDAYS,
    SlackMessage,
)
from app.contexts.attendance.domain.enums import DeliveryChannel, DeliveryKind
from app.contexts.attendance.domain.history_check import HistoryRecord

PAST_DAYS = 7  # '지난 미확인'을 세는 날 수 (전날 앞 7일, T59 ②)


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
    tag_slack_ids: Sequence[str]  # 조교 + 매니저 (Slack ID가 있는 사람만)
    histories_url: str


def _day_label(day: date) -> str:
    return f"{day.month}/{day.day}({WEEKDAYS[day.weekday()]})"


def _type_counts(pending: Sequence[HistoryRecord]) -> str:
    """유형별 건수 (유형 순서는 `ALERT_TITLES` 순서)."""
    counts = Counter(h.type for h in pending)
    return " · ".join(f"{label} {counts[t]}건" for t, label in ALERT_TITLES.items() if counts[t])


NAME_LIMIT = 5  # 대상 인원 이름은 5명까지, 나머지는 '외 N명' (T79)


def render_summary(context: SummaryContext) -> SlackMessage:
    head = f"📋 *{_day_label(context.day)} {context.cohort_label} 출결 아침 요약*"
    if context.tag_slack_ids:
        head += "  " + " ".join(f"<@{i}>" for i in context.tag_slack_ids)
    lines = [head]
    pending = context.pending
    if pending:
        students = {h.student_id for h in pending}
        names = sorted(context.student_names.get(s, "(이름 없음)") for s in students)
        shown = ", ".join(names[:NAME_LIMIT])
        if len(names) > NAME_LIMIT:
            shown += f" 외 {len(names) - NAME_LIMIT}명"
        lines.append(f"• 확인 대기: {len(pending)}건 ({_type_counts(pending)})")
        lines.append(f"• 대상 인원: {len(students)}명 ({shown})")
    elif context.past_pending:
        lines.append("• 확인 대기: 없음")
    else:
        lines.append("✅ 특이사항 없음")
    if context.past_pending:
        lines.append(f"• 최근 {PAST_DAYS}일 미확인: {context.past_pending}건")
    blocks: list[dict[str, Any]] = [
        {"type": "section", "text": {"type": "mrkdwn", "text": "\n".join(lines)}},
        {
            "type": "actions",
            "elements": [
                {
                    "type": "button",
                    "action_id": "attendance_histories_open",
                    "text": {"type": "plain_text", "text": "확인 필요 항목 보기 ↗"},
                    "url": context.histories_url,
                    "style": "primary",
                }
            ],
        },
    ]
    if pending:
        result = f"확인 대기 {len(pending)}건"
    elif context.past_pending:
        result = f"최근 {PAST_DAYS}일 미확인 {context.past_pending}건"
    else:
        result = "특이사항 없음"
    text = f"{_day_label(context.day)} {context.cohort_label} 출결 아침 요약 · {result}"
    color = PENDING_COLOR if pending or context.past_pending else DONE_COLOR
    return SlackMessage(text=text, blocks=blocks, color=color)
