"""기수 × 날짜 Slack 요약: 종료 요약·미퇴실 공유 (재설계 문서 19·21번, decisions T86 ②·T89).

순수 함수만 둔다.
- 종료 요약(출결 특이사항 정리): 정규 일정 종료 1분 뒤. 외출 처리 대상 · 결석 처리 대상 ·
  경고 처리 대기 중 대상이 있는 묶음만 보이고, 하나도 없으면 '특이사항 없음'(T89 ⑤).
- 미퇴실 공유: 미퇴실 날 다음 감시일 09:00. 0시 ~ 0시 10분 조회에서 만든 미퇴실만(T89 ③⑥).
- 둘 다 조교 + 과정 운영 매니저를 태그한다(T86 ②). 보낸 뒤 고치지 않는다(T89 ④).
- 수강생 이름은 출결 상세 링크다. 동명이인은 자동 닉네임의 구분자(A·B·C)를 붙인다.
"""

import hashlib
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any

from app.contexts.attendance.domain.alerts import DONE_COLOR, PENDING_COLOR, SlackMessage
from app.contexts.attendance.domain.enums import DeliveryChannel, DeliveryKind, SlackAlertKind
from app.contexts.attendance.domain.notices import day_label, hm
from app.shared.time import KST

END_SUMMARY_DELAY = timedelta(minutes=1)  # 정규 일정 종료 1분 뒤
NO_CHECKOUT_SEND_TIME = time(9, 0)  # 미퇴실 날 다음 감시일 09:00
SUMMARY_KINDS = frozenset({SlackAlertKind.END_SUMMARY, SlackAlertKind.NO_CHECKOUT_SHARE})


def summary_delivery_id(kind: SlackAlertKind, cohort_id: uuid.UUID, day: date) -> str:
    """기수 × 날짜 요약의 발송 id (요약마다 하나).

    DB의 `encode(sha256(convert_to('DAILY_SUMMARY:' || 종류 || ':' || 기수 || ':' || 날짜
    || ':SLACK', 'UTF8')), 'hex')`와 같다.
    """
    key = (
        f"{DeliveryKind.DAILY_SUMMARY}:{kind}:{cohort_id}:{day.isoformat()}:{DeliveryChannel.SLACK}"
    )
    return hashlib.sha256(key.encode()).hexdigest()


def student_day_url(frontend: str, cohort_id: uuid.UUID, student_id: uuid.UUID, day: date) -> str:
    """수강생 출결 상세에서 그 날을 연 주소 (FA-4)."""
    return (
        f"{frontend}/admin/attendance/students/{student_id}"
        f"?cohort={cohort_id}&date={day.isoformat()}"
    )


def no_checkout_send_at(send_day: date) -> datetime:
    return datetime.combine(send_day, NO_CHECKOUT_SEND_TIME, tzinfo=KST)


@dataclass(frozen=True, slots=True)
class SummaryStudent:
    """요약의 수강생 한 명 (이름은 동명이인 구분자 포함, 링크는 그날 출결 상세)."""

    name: str
    url: str


@dataclass(frozen=True, slots=True)
class OutingRow:
    student_id: uuid.UUID
    over_limit_count: int  # 그날 1회 휴식 제한 초과 횟수
    monthly_warnings: int  # 그달 경고 처리 수


@dataclass(frozen=True, slots=True)
class AbsenceRow:
    student_id: uuid.UUID
    total_break: int  # 그날 휴식 누계(분)
    non_participation: int  # 그날 훈련 불참 누계(분)


@dataclass(frozen=True, slots=True)
class PendingRow:
    student_id: uuid.UUID
    break_start: datetime
    minutes: int  # 휴식 경과 시간(분)


@dataclass(frozen=True, slots=True)
class EndSummaryData:
    outing: tuple[OutingRow, ...] = ()
    absence: tuple[AbsenceRow, ...] = ()
    pending: tuple[PendingRow, ...] = ()

    @property
    def empty(self) -> bool:
        return not (self.outing or self.absence or self.pending)


def _head(cohort: str, today: date, title: str, tags: Sequence[str]) -> str:
    head = f"📋 *{cohort} {day_label(today)} {title}*"
    if tags:
        head += "  " + " ".join(f"<@{i}>" for i in tags)
    return head


def _link(student: SummaryStudent) -> str:
    return f"<{student.url}|{student.name}>"


def _message(text: str, lines: list[str], notes: list[str], color: str) -> SlackMessage:
    blocks: list[dict[str, Any]] = [
        {"type": "section", "text": {"type": "mrkdwn", "text": "\n".join(lines)}}
    ]
    if notes:
        blocks.append(
            {"type": "context", "elements": [{"type": "mrkdwn", "text": "\n".join(notes)}]}
        )
    return SlackMessage(text=text, blocks=blocks, color=color)


def render_end_summary(
    *,
    cohort: str,
    day: date,
    data: EndSummaryData,
    students: dict[uuid.UUID, SummaryStudent],
    tags: Sequence[str],
) -> SlackMessage:
    """출결 특이사항 정리 (재설계 문서 19번)."""
    title = "출결 특이사항 정리"
    lines = [_head(cohort, day, title, tags)]
    text = f"{cohort} {day_label(day)} {title}"
    if data.empty:
        lines.append("• 특이사항 없음")
        return _message(text, lines, [], DONE_COLOR)

    def who(student_id: uuid.UUID) -> str:
        student = students.get(student_id)
        return f"  • {_link(student)}" if student else "  • (이름 없음)"

    if data.outing:
        lines.append("• 1회 휴식 제한 초과 경고 누적으로 인한 외출 처리 대상자")
        for o in data.outing:
            lines += [
                who(o.student_id),
                f"    • 금일 1회 휴식 제한 초과 횟수 : {o.over_limit_count}회",
                f"    • 월 누적 경고 횟수: {o.monthly_warnings}회",
            ]
    if data.absence:
        lines.append("• 금일 훈련 불참 시간 누적으로 인한 결석(100분의 50미만 출석)처리 대상자")
        for a in data.absence:
            lines += [
                who(a.student_id),
                f"    • 금일 휴식 시간 누계: {a.total_break}분",
                f"    • 금일 훈련 불참으로 간주된 시간 누계: {a.non_participation}분",
            ]
    if data.pending:
        lines.append("• 1회 휴식 제한 초과 경고 처리 대기")
        for p in data.pending:
            lines += [
                who(p.student_id),
                f"    • 휴식 시작: {hm(p.break_start)} / 경과 시간: {p.minutes}분",
            ]
    notes = ["해당 수강생들 개별 면담 후 금일 출결 정정 처리를 확정 및 안내 부탁드립니다."]
    return _message(text, lines, notes, PENDING_COLOR)


def render_no_checkout_share(
    *,
    cohort: str,
    today: date,
    students: Sequence[SummaryStudent],
    tags: Sequence[str],
) -> SlackMessage:
    """미퇴실자 공유 (재설계 문서 21번). 제목 날짜는 보내는 날."""
    title = "미퇴실자 공유"
    lines = [_head(cohort, today, title, tags), *(f"• {_link(s)}" for s in students)]
    notes = [
        "해당 수강생들 개별 확인 후 HRD-Net 시스템 장애로 인해 퇴실 QR 스캔을 하지 못한 경우 "
        "전일 퇴실 증빙사진을 활용하여 금일 출결 정정 처리 부탁드립니다.",
    ]
    return _message(f"{cohort} {day_label(today)} {title}", lines, notes, PENDING_COLOR)


def summary_name(name: str, duplicate: bool, nickname: str | None) -> str:
    """동명이인이면 자동 닉네임에서 이름 뒤의 구분자(A·B·C)를 붙인다."""
    if not duplicate or not nickname:
        return name
    at = nickname.rfind(name)
    if at < 0:
        return name
    rest = nickname[at + len(name) :]
    return name + rest if rest.isalpha() and rest.isupper() else name
