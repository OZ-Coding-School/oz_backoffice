"""휴가 신청 알림 문구 (decisions V10·V15, 계획 VA-3b). 순수 함수만 둔다.

문구는 사용자가 쓴 `docs/vacation_notification_messages.md`를 따른다.
- Slack(과정 출결 알림 채널, 조교 + 매니저 태그): 새 휴가 신청 · 수강생 휴가 취소.
  새 휴가 신청은 처음 처리될 때(승인·반려, 승인 전 모두 취소) 한 번만 결과 줄로 고친다.
- 수강생 DM: 승인 · 반려 · 운영진 직권 취소 · 취소 처리 완료(반납).
- 날짜 줄: 신청의 훈련일 안에서 이어진 날은 `처음 ~ 끝`으로 묶고 끊기면 쉼표, 끝에 `· N일`.
- '휴가 잔여일수'는 지금 쓸 수 있는 휴가 = 오늘까지 생긴 휴가 − 사용 중 − 반납 대기(0 아래는 0).
- 알림의 값은 일이 생긴 때 정해 발송 행에 넣는다. 고칠 때도 그 값을 다시 쓴다.
"""

import hashlib
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from typing import Any

from app.contexts.attendance.domain.enums import DeliveryChannel, DeliveryKind
from app.contexts.attendance.domain.notices import WEEKDAYS

PENDING_COLOR = "#E8912D"  # 주황 띠 (출결 알림과 같음, T74)
DONE_COLOR = "#2EB67D"  # 초록 띠 (처리됨)
DETAIL_LINK_ACTION = "attendance_vacation_open"  # 링크 버튼도 action_id가 있어야 한다
HRD_CANCEL_NOTE = "HRD-Net 출결행정시스템에서 기승인된 휴가 혹은 휴가신청이 있다면 취소해야합니다."
_INQUIRY = "-# - 해당사항과 관련된 문의는 운영진에게 요청해주세요."


class VacationOutcome(StrEnum):
    """새 휴가 신청 Slack 알림을 고칠 결과 (처음 처리 결과만, V15)."""

    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    CANCELED = "CANCELED"


_OUTCOME_LINES = {
    VacationOutcome.APPROVED: "✅ *승인완료*",
    VacationOutcome.REJECTED: "❌ *반려됨*",
    VacationOutcome.CANCELED: "❌ *취소됨*",
}


def short_day(day: date) -> str:
    """'1/5(화)'."""
    return f"{day.month}/{day.day}({WEEKDAYS[day.weekday()]})"


def day_ranges(selected: Sequence[date], all_days: Sequence[date]) -> str:
    """고른 날을 신청의 훈련일(`all_days`) 기준으로 묶는다. '1/5(화) ~ 1/6(수), 1/8(금) · 3일'."""
    order = sorted(set(all_days) | set(selected))
    index = {d: i for i, d in enumerate(order)}
    days = sorted(set(selected))
    groups: list[list[date]] = []
    for day in days:
        if groups and index[day] == index[groups[-1][-1]] + 1:
            groups[-1].append(day)
        else:
            groups.append([day])
    text = ", ".join(
        short_day(g[0]) if len(g) == 1 else f"{short_day(g[0])} ~ {short_day(g[-1])}"
        for g in groups
    )
    return f"{text} · {len(days)}일"


def plain_ranges(selected: Sequence[date], all_days: Sequence[date]) -> str:
    """'1/5(화) ~ 1/6(수)' (일수 없이, 반납 DM 본문)."""
    return day_ranges(selected, all_days).rsplit(" · ", 1)[0]


def vacation_url(frontend: str, cohort_id: uuid.UUID, request_id: uuid.UUID) -> str:
    """운영진 휴가 신청 화면에서 그 신청을 연 주소 (FV-2)."""
    return f"{frontend}/admin/attendance/vacations?cohort={cohort_id}&request={request_id}"


def delivery_id(kind: DeliveryKind, source_id: uuid.UUID, notice: str) -> str:
    """휴가 알림 발송 id: sha256({발송 종류}:{신청 또는 취소 묶음}:{알림 종류}:{채널}).

    새 신청·승인·반려는 신청 묶음, 취소·반납은 취소 묶음마다 한 번이다.
    """
    channel = DeliveryChannel.SLACK if kind is DeliveryKind.VACATION_ALERT else "DISCORD"
    raw = f"{kind}:{source_id}:{notice}:{channel}"
    return hashlib.sha256(raw.encode()).hexdigest()


@dataclass(frozen=True, slots=True)
class SlackDraft:
    """보낼 Slack 메시지 (`history_record.SlackContent`와 같은 모양으로 발송 행에 저장)."""

    text: str
    blocks: list[dict[str, Any]]
    color: str
    mention_names: dict[str, str]


@dataclass(frozen=True, slots=True)
class RequestAlertValues:
    """새 휴가 신청 Slack 알림의 값 (보낼 때 정해 발송 행에 둔다, 고칠 때 다시 쓴다)."""

    target: str  # '과정 이름 N기 이름'
    days: str  # 날짜 줄
    reason: str
    available: int
    tags: tuple[str, ...]
    mention_names: dict[str, str]
    url: str

    def to_json(self) -> dict[str, Any]:
        return {
            "target": self.target,
            "days": self.days,
            "reason": self.reason,
            "available": self.available,
            "tags": list(self.tags),
            "mention_names": self.mention_names,
            "url": self.url,
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> "RequestAlertValues":
        return cls(
            target=str(data["target"]),
            days=str(data["days"]),
            reason=str(data["reason"]),
            available=int(data["available"]),
            tags=tuple(str(t) for t in data.get("tags", [])),
            mention_names={str(k): str(v) for k, v in data.get("mention_names", {}).items()},
            url=str(data["url"]),
        )


@dataclass(frozen=True, slots=True)
class VacationJob:
    """보내려고 잡은 휴가 알림 한 건. `claimed_at`(= sending_at)으로 결과를 기록한다."""

    id: str
    cohort_id: uuid.UUID
    kind: DeliveryKind  # VACATION_ALERT | VACATION_DM
    student_id: uuid.UUID | None  # DM을 받는 수강생
    notice: str  # `SlackAlertKind`·`DmKind` 값
    draft: SlackDraft | None  # Slack 문구
    content: str | None  # DM 문구
    attempts: int
    claimed_at: datetime
    manual: bool = False  # 운영진 [다시 보내기]


@dataclass(frozen=True, slots=True)
class VacationUpdateJob:
    """처리 결과 줄로 고치려고 잡은 보낸 새 휴가 신청 알림."""

    id: str
    cohort_id: uuid.UUID
    draft: SlackDraft
    channel_id: str
    ts: str
    attempts: int
    claimed_until: datetime


def _head(title: str, tags: Sequence[str]) -> str:
    head = f"🌴 *{title}*"
    if tags:
        head += "  " + " ".join(f"<@{t}>" for t in tags)
    return head


def _section(text: str) -> dict[str, Any]:
    return {"type": "section", "text": {"type": "mrkdwn", "text": text}}


def _detail(url: str, block_id: str) -> dict[str, Any]:
    return {
        "type": "actions",
        "block_id": block_id,
        "elements": [
            {
                "type": "button",
                "action_id": DETAIL_LINK_ACTION,
                "text": {"type": "plain_text", "text": "상세 보기 ↗"},
                "url": url,
                "style": "primary",
            }
        ],
    }


def request_alert(values: RequestAlertValues, outcome: VacationOutcome | None = None) -> SlackDraft:
    """새 휴가 신청. 처리되면(`outcome`) 결과 줄을 붙이고 버튼을 뺀다."""
    lines = [
        _head("휴가 신청", values.tags),
        f"*{values.target}*",
        f"• 휴가 신청일: {values.days}",
        f"• 사유: {values.reason}",
        f"• 휴가 잔여일수: {values.available}일",
    ]
    if outcome is not None:
        lines.append(_OUTCOME_LINES[outcome])
    blocks = [_section("\n".join(lines))]
    if outcome is None:
        blocks.append(_detail(values.url, "vacation_request"))
    return SlackDraft(
        text=f"휴가 신청 | {values.target}",
        blocks=blocks,
        color=PENDING_COLOR if outcome is None else DONE_COLOR,
        mention_names=values.mention_names,
    )


def cancel_alert(
    *,
    target: str,
    days: str,
    available: int,
    tags: tuple[str, ...],
    mention_names: dict[str, str],
    url: str,
) -> SlackDraft:
    """수강생 휴가 취소. HRD 안내는 항상 붙인다 (V15)."""
    lines = [
        _head("휴가 취소", tags),
        f"*{target}*",
        f"• 취소일: {days}",
        f"• 휴가 잔여일수: {available}일",
    ]
    blocks = [
        _section("\n".join(lines)),
        {"type": "context", "elements": [{"type": "mrkdwn", "text": HRD_CANCEL_NOTE}]},
        _detail(url, "vacation_cancel"),
    ]
    return SlackDraft(
        text=f"휴가 취소 | {target}",
        blocks=blocks,
        color=PENDING_COLOR,
        mention_names=mention_names,
    )


def approved_dm(name: str, days: str) -> str:
    return "\n".join(
        [
            "## [오즈코딩스쿨 휴가 승인 안내]",
            f"{name} 님, 휴가 신청이 승인되었습니다.",
            "",
            f"- 휴가 신청일: {days}",
            "",
            "-# - 신청하신 휴가는 휴가 당일까지 운영 행정 플랫폼 혹은 운영진을 통해 취소할 수 "
            "있습니다.",
        ]
    )


def rejected_dm(name: str, days: str, count: int, reason: str) -> str:
    return "\n".join(
        [
            "## [오즈코딩스쿨 휴가 반려 안내]",
            f"{name} 님, 휴가 신청이 아래 사유로 반려되었습니다.",
            "",
            f"- 휴가 신청일: {days}",
            f"- 반려 사유: {reason}",
            "",
            f"-# - 휴가신청으로 선차감되었던 휴가일수({count}일)는 휴가신청이 반려됨에 따라 "
            "자동으로 복구되었습니다.",
            _INQUIRY,
        ]
    )


def staff_canceled_dm(name: str, days: str, count: int, reason: str, *, hrd: bool) -> str:
    """`hrd`: HRD 처리가 필요한 취소(반납은 운영진 행정 처리 뒤)."""
    restore = (
        f"-# - 휴가신청으로 선차감되었던 휴가일수({count}일)는 휴가신청이 취소됨에 따라 "
        "운영진의 행정 처리 이후 복구될 예정입니다."
        if hrd
        else f"-# - 휴가신청으로 선차감되었던 휴가일수({count}일)는 휴가신청이 취소됨에 따라 "
        "복구되었습니다."
    )
    return "\n".join(
        [
            "## [오즈코딩스쿨 휴가 취소 안내]",
            f"{name} 님, 신청하셨던 휴가를 아래 사유로 운영진이 직접 취소했습니다.",
            "",
            f"- 휴가 취소일: {days}",
            f"- 사유: {reason}",
            "",
            restore,
            _INQUIRY,
        ]
    )


def refunded_dm(name: str, days: str, before: int, after: int) -> str:
    """`days`는 일수 없는 날짜 줄 (`plain_ranges`)."""
    return "\n".join(
        [
            "## [오즈코딩스쿨 휴가 취소 처리 완료 안내]",
            f"{name} 님, 취소된 휴가({days})에 대한 행정 처리가 완료되어 잔여 휴가일수가 "
            "복구되었습니다.",
            "",
            f"- 복구 전 잔여 휴가일수: {before}일",
            f"- 복구 후 잔여 휴가일수: {after}일",
            "",
            "-# - 복구된 잔여 휴가일수는 즉시 사용가능합니다.",
            _INQUIRY,
        ]
    )
