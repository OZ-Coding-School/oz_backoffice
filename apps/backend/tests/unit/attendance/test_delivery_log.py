"""출결 발송 이력 규칙 (FA-6, decisions T97)."""

import uuid
from dataclasses import replace
from datetime import datetime

import pytest

from app.contexts.attendance.domain.delivery_log import (
    PREVIEW_MAX,
    DeliveryFilter,
    DeliveryLogEntry,
    ReviewAction,
    check_review,
    decode_cursor,
    encode_cursor,
    filter_of,
    filter_statuses,
    preview,
)
from app.contexts.attendance.domain.enums import DeliveryChannel, DeliveryKind, DeliveryStatus
from app.contexts.attendance.domain.history_record import SlackContent
from app.shared.errors import ConflictError
from app.shared.time import KST

AT = datetime(2026, 12, 23, 11, 22, tzinfo=KST)


def entry(**values: object) -> DeliveryLogEntry:
    base = DeliveryLogEntry(
        id="d-1",
        cohort_id=uuid.uuid4(),
        kind=DeliveryKind.HISTORY_ALERT,
        channel=DeliveryChannel.SLACK,
        notice="DAILY_BREAK_OVER",
        status=DeliveryStatus.FAILED,
        error="http_500",
        created_at=AT,
        sent_at=AT,
        day=AT.date(),
        student_id=None,
        student_ids=None,
        history_id=None,
        attempts=1,
        manual_retries=0,
        slack=None,
        dm_content=None,
        provider_channel_id=None,
    )
    return replace(base, **values)  # type: ignore[arg-type]  # 테스트용 키워드


def test_filters() -> None:
    assert filter_statuses(DeliveryFilter.FAILED) == (
        DeliveryStatus.FAILED,
        DeliveryStatus.UNCERTAIN,
    )
    assert DeliveryStatus.PENDING not in filter_statuses(DeliveryFilter.ALL)
    assert DeliveryStatus.SENDING not in filter_statuses(DeliveryFilter.ALL)
    assert filter_of(DeliveryStatus.UNCERTAIN) is DeliveryFilter.FAILED
    assert filter_of(DeliveryStatus.PENDING) is None


def test_slack_preview_strips_marks_mentions_and_links() -> None:
    slack = SlackContent(
        text="대체",
        blocks=[
            {"type": "section", "text": {"type": "mrkdwn", "text": "⚠️ *1일 휴식 초과*  <@U1>"}},
            {"type": "section", "text": {"type": "mrkdwn", "text": "*김민준*\n• 누계 71분"}},
            {"type": "actions", "elements": []},
            {"type": "context", "fields": [{"type": "mrkdwn", "text": "<https://x|상세 보기>"}]},
        ],
        color=None,
        mention_names={},
    )
    assert preview(entry(slack=slack)) == "1일 휴식 초과 · 김민준 · 누계 71분 · 상세 보기"


def test_slack_preview_drops_leading_emoji_only() -> None:
    """제목 줄 앞 ⚠️·✅·📋는 빼고 줄 가운데 그림 문자는 둔다 (T97)."""
    slack = SlackContent(
        text="대체",
        blocks=[
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": "✅ *1회 휴식 초과*\n• 결정: ✅ 경고 처리"},
            },
            {"type": "section", "text": {"type": "mrkdwn", "text": "📋 *12월 23일 요약*"}},
        ],
        color=None,
        mention_names={},
    )
    assert preview(entry(slack=slack)) == "1회 휴식 초과 · 결정: ✅ 경고 처리 · 12월 23일 요약"


def test_dm_preview_skips_headings_and_clips() -> None:
    content = "## [오즈코딩스쿨 출결 안내]\n\n**김민준** 님, 곧 입실\n\n- 마감 10:10"
    assert preview(entry(dm_content=content)) == "김민준 님, 곧 입실 · 마감 10:10"
    long = preview(entry(dm_content="가" * 500))
    assert len(long) == PREVIEW_MAX
    assert long.endswith("…")
    assert preview(entry()) == ""


def test_preview_keeps_date_range_tilde() -> None:
    """날짜 범위 ` ~ `는 두고 취소선만 뺀다."""
    slack = SlackContent(
        text="대체",
        blocks=[
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": "🌴 *휴가 신청*\n• 휴가 신청일: 12/30(수) ~ 12/31(목) · 2일\n~지움~",
                },
            }
        ],
        color=None,
        mention_names={},
    )
    assert (
        preview(entry(slack=slack)) == "휴가 신청 · 휴가 신청일: 12/30(수) ~ 12/31(목) · 2일 · 지움"
    )
    dm = "## [안내]\n- 휴가 신청일: 1/5(화) ~ 1/6(수) · 2일\n~~지움~~"
    assert preview(entry(dm_content=dm)) == "휴가 신청일: 1/5(화) ~ 1/6(수) · 2일 · 지움"


def test_dm_preview_keeps_subtext_lines() -> None:
    """Discord 작은 글씨 줄(`-# `)은 표시 없이 글만 남긴다."""
    content = "## [안내]\n김오즈 님, 승인되었습니다.\n\n-# - 당일까지 취소할 수 있습니다."
    assert (
        preview(entry(dm_content=content))
        == "김오즈 님, 승인되었습니다. · 당일까지 취소할 수 있습니다."
    )


def test_cursor_round_trip() -> None:
    e = entry()
    assert decode_cursor(encode_cursor(e)) == (AT, "d-1")
    assert decode_cursor("nope") is None
    assert decode_cursor("2026-12-23T11:22:00|x") is None  # 시간대 없음


@pytest.mark.parametrize(
    ("status", "retries", "action", "code"),
    [
        (DeliveryStatus.SENT, 0, ReviewAction.DELIVERED, "attendance_delivery_not_reviewable"),
        (DeliveryStatus.CANCELLED, 0, ReviewAction.RESEND, "attendance_delivery_not_reviewable"),
        (DeliveryStatus.UNCERTAIN, 3, ReviewAction.RESEND, "attendance_delivery_resend_limit"),
        (DeliveryStatus.FAILED, 3, ReviewAction.DELIVERED, None),
        (DeliveryStatus.UNCERTAIN, 2, ReviewAction.RESEND, None),
    ],
)
def test_check_review(
    status: DeliveryStatus, retries: int, action: ReviewAction, code: str | None
) -> None:
    target = entry(status=status, manual_retries=retries)
    if code is None:
        check_review(target, action)
        return
    with pytest.raises(ConflictError) as e:
        check_review(target, action)
    assert e.value.code == code
