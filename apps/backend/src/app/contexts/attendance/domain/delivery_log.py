"""출결 발송 이력 (FA-6, decisions T97). 순수 규칙만 둔다.

- 탭은 Slack 알림(즉시 알림 + 하루 단위 요약)과 수강생 DM 둘이다.
- 목록에는 상태가 정해진 발송만 보인다: 전송 완료 · 전송 실패 · 확인 필요 · 취소됨.
  전송 대기·전송중은 정해질 때까지 보이지 않는다(T97 ②).
- 상태 필터 '전송 실패'에는 확인 필요(UNCERTAIN)도 넣는다.
- 전송 실패·확인 필요 건은 운영진이 확인 처리한다: [전달됨]은 전송 완료로, [다시 보내기]는
  다시 발송(최대 3번, 그날이 지난 건도 가능, T97 ④).
"""

import re
import uuid
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum

from app.contexts.attendance.domain.delivery import MAX_MANUAL_RETRIES
from app.contexts.attendance.domain.enums import (
    DeliveryChannel,
    DeliveryKind,
    DeliveryStatus,
    HistoryType,
)
from app.contexts.attendance.domain.history_record import SlackContent
from app.shared.errors import ConflictError

PREVIEW_MAX = 200


class DeliveryTab(StrEnum):
    SLACK = "SLACK"  # Slack 알림 (즉시 알림 + 종료 요약·전날 미퇴실 공유)
    DM = "DM"  # 수강생 Discord DM

    @property
    def channel(self) -> DeliveryChannel:
        return DeliveryChannel.SLACK if self is DeliveryTab.SLACK else DeliveryChannel.DISCORD


class DeliveryFilter(StrEnum):
    ALL = "ALL"
    SENT = "SENT"  # 전송 완료
    FAILED = "FAILED"  # 전송 실패 + 확인 필요
    CANCELLED = "CANCELLED"  # 취소됨


VISIBLE_STATUSES: tuple[DeliveryStatus, ...] = (
    DeliveryStatus.SENT,
    DeliveryStatus.FAILED,
    DeliveryStatus.UNCERTAIN,
    DeliveryStatus.CANCELLED,
)
REVIEWABLE_STATUSES = frozenset({DeliveryStatus.FAILED, DeliveryStatus.UNCERTAIN})

_FILTER_STATUSES: dict[DeliveryFilter, tuple[DeliveryStatus, ...]] = {
    DeliveryFilter.ALL: VISIBLE_STATUSES,
    DeliveryFilter.SENT: (DeliveryStatus.SENT,),
    DeliveryFilter.FAILED: (DeliveryStatus.FAILED, DeliveryStatus.UNCERTAIN),
    DeliveryFilter.CANCELLED: (DeliveryStatus.CANCELLED,),
}


def filter_statuses(value: DeliveryFilter) -> tuple[DeliveryStatus, ...]:
    return _FILTER_STATUSES[value]


def filter_of(status: DeliveryStatus) -> DeliveryFilter | None:
    """상태가 드는 필터 (전체 빼고). 목록에 보이지 않는 상태면 None."""
    for key in (DeliveryFilter.SENT, DeliveryFilter.FAILED, DeliveryFilter.CANCELLED):
        if status in _FILTER_STATUSES[key]:
            return key
    return None


class ReviewAction(StrEnum):
    DELIVERED = "DELIVERED"  # [전달됨] → 전송 완료
    RESEND = "RESEND"  # [다시 보내기]


@dataclass(frozen=True, slots=True)
class DeliveryTransition:
    at: datetime
    status: DeliveryStatus
    reason: str | None


@dataclass(frozen=True, slots=True)
class HistoryLink:
    """발송의 근거 히스토리 (패널의 관련 히스토리 링크)."""

    id: uuid.UUID
    type: HistoryType
    attend_date: date
    occurred_at: datetime


@dataclass(frozen=True, slots=True)
class DeliveryLogEntry:
    id: str
    cohort_id: uuid.UUID
    kind: DeliveryKind
    channel: DeliveryChannel
    notice: str | None  # 알림 종류 (`SlackAlertKind`·`DmKind` 값)
    status: DeliveryStatus
    error: str | None
    created_at: datetime
    sent_at: datetime | None  # 마지막으로 보내려고 잡은 시각
    day: date | None  # 요약·입실 점검 DM의 날짜 (히스토리가 있으면 히스토리 날짜)
    student_id: uuid.UUID | None
    student_ids: tuple[uuid.UUID, ...] | None  # 요약에 든 수강생 (예전 행은 None)
    history_id: uuid.UUID | None
    attempts: int
    manual_retries: int
    slack: SlackContent | None
    dm_content: str | None
    provider_channel_id: str | None
    reviewed_at: datetime | None = None
    reviewed_by_id: uuid.UUID | None = None
    review_decision: str | None = None
    transitions: tuple[DeliveryTransition, ...] = ()
    history: HistoryLink | None = None

    @property
    def reviewable(self) -> bool:
        return self.status in REVIEWABLE_STATUSES

    @property
    def can_resend(self) -> bool:
        return self.reviewable and self.manual_retries < MAX_MANUAL_RETRIES


@dataclass(frozen=True, slots=True)
class DeliveryLogQuery:
    tab: DeliveryTab
    filter: DeliveryFilter = DeliveryFilter.ALL
    text: str | None = None  # 보낸 문구 검색어
    student_ids: tuple[uuid.UUID, ...] = ()  # 이름이 검색어와 맞는 수강생
    before: tuple[datetime, str] | None = None  # 커서 (만든 시각, id)
    limit: int = 50


@dataclass(frozen=True, slots=True)
class DeliveryCounts:
    all: int = 0
    sent: int = 0
    failed: int = 0
    cancelled: int = 0


def check_review(entry: DeliveryLogEntry, action: ReviewAction) -> None:
    if not entry.reviewable:
        raise ConflictError(
            "전송 실패·확인 필요 발송만 확인 처리할 수 있습니다.",
            code="attendance_delivery_not_reviewable",
        )
    if action is ReviewAction.RESEND and not entry.can_resend:
        raise ConflictError(
            f"다시 보내기는 {MAX_MANUAL_RETRIES}번까지 할 수 있습니다.",
            code="attendance_delivery_resend_limit",
        )


def encode_cursor(entry: DeliveryLogEntry) -> str:
    return f"{entry.created_at.isoformat()}|{entry.id}"


def decode_cursor(value: str) -> tuple[datetime, str] | None:
    """잘못된 커서는 None (처음부터)."""
    at, sep, delivery_id = value.partition("|")
    if not sep or not delivery_id:
        return None
    try:
        parsed = datetime.fromisoformat(at)
    except ValueError:
        return None
    return (parsed, delivery_id) if parsed.tzinfo is not None else None


_LINK = re.compile(r"<(?!@)([^|>]+)\|([^>]+)>")  # <url|글> → 글
_BARE_LINK = re.compile(r"<(?!@)[^>]+>")
_MENTION = re.compile(r"<@([A-Z0-9]+)>")
# 꾸밈 글자. `~`는 취소선(`~글~`·`~~글~~`)일 때만 빼고 날짜 범위의 ` ~ `는 둔다
_MARKS = re.compile(r"[*_`]|~(?=\S)|(?<=\S)~")
_SPACES = re.compile(r"\s+")
# 제목 줄 앞 그림 문자(⚠️·✅·📋): Slack에는 그대로 보내고 목록 한 줄에서만 뺀다 (T97)
_LEAD_EMOJI = re.compile("^[\U0001f000-\U0001faff\u2600-\u27bf\ufe0f\u200d]+\\s*")


def _clip(lines: list[str]) -> str:
    text = " · ".join(line for line in lines if line)
    text = _SPACES.sub(" ", text).strip()
    return text if len(text) <= PREVIEW_MAX else text[: PREVIEW_MAX - 1] + "…"


def _slack_lines(slack: SlackContent) -> list[str]:
    raw: list[str] = []
    for block in slack.blocks:
        text = block.get("text")
        if isinstance(text, dict) and isinstance(text.get("text"), str):
            raw.append(text["text"])
        for f in block.get("fields") or []:
            if isinstance(f, dict) and isinstance(f.get("text"), str):
                raw.append(f["text"])
    if not raw:
        raw = [slack.text]
    lines: list[str] = []
    for chunk in raw:
        chunk = _LINK.sub(r"\2", chunk)
        chunk = _BARE_LINK.sub("", chunk)
        chunk = _MENTION.sub("", chunk)
        chunk = _MARKS.sub("", chunk)
        for line in chunk.split("\n"):
            line = _LEAD_EMOJI.sub("", line.strip())
            lines.append(line.removeprefix("•").strip())
    return lines


def _dm_lines(content: str) -> list[str]:
    lines: list[str] = []
    for line in content.split("\n"):
        line = line.strip().removeprefix("-# ")  # Discord 작은 글씨 줄은 글만
        if not line or line.startswith("#"):
            continue
        line = _MARKS.sub("", line).removeprefix("-").removeprefix(">").strip()
        lines.append(line)
    return lines


def preview(entry: DeliveryLogEntry) -> str:
    """목록 '내용' 칸의 한 줄 (보낸 문구에서 꾸밈·태그·링크를 뺀 줄을 이어 붙임)."""
    if entry.slack is not None:
        return _clip(_slack_lines(entry.slack))
    if entry.dm_content:
        return _clip(_dm_lines(entry.dm_content))
    return ""
