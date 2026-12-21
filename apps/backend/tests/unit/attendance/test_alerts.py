"""Slack 운영진 즉시 알림 문구 (AT-13a·AT-13c-1, decisions T58 ①②④·T61)."""

import hashlib
import uuid
from datetime import date, datetime, timedelta

import pytest

from app.contexts.attendance.domain.alerts import (
    DONE_COLOR,
    IN_CLASS_ALERT_TYPES,
    PENDING_COLOR,
    AlertContext,
    DayFacts,
    alert_delivery_id,
    day_facts,
    history_url,
    reason,
    render,
    title,
)
from app.contexts.attendance.domain.enums import BreakKind, CheckResult, CheckStatus, HistoryType
from app.contexts.attendance.domain.history_check import HistoryRecord
from app.contexts.attendance.domain.schedule import DaySchedule
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.attendance.domain.state import IntervalRow
from app.contexts.attendance.domain.summary import SummaryContext, render_summary
from app.shared.time import KST

pytestmark = pytest.mark.unit

DAY = date(2026, 12, 10)  # 목요일


def kst(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, 10, hour, minute, tzinfo=KST)


def row(
    start: datetime,
    minutes: int,
    kind: BreakKind = BreakKind.CAMERA_OFF,
    *,
    open_: bool = False,
    seq: int | None = None,
    counted: bool = False,
    canceled: bool = False,
) -> IntervalRow:
    return IntervalRow(
        id=uuid.uuid4(),
        kind=kind,
        started_at=start,
        start=None,
        ended_at=None if open_ else start + timedelta(minutes=minutes),
        minutes=minutes,
        over_limit_seq=seq,
        counted_as_break=counted,
        warning_canceled=canceled,
    )


def history(
    type_: HistoryType, interval: IntervalRow | None = None, /, **values: object
) -> HistoryRecord:
    base: dict[str, object] = {
        "id": uuid.uuid4(),
        "cohort_id": uuid.uuid4(),
        "student_id": uuid.uuid4(),
        "attend_date": DAY,
        "type": type_,
        "occurred_at": kst(14, 5),
        "interval": interval,
        "needs_check": True,
        "check_status": CheckStatus.PENDING,
    }
    return HistoryRecord(**(base | values))  # type: ignore[arg-type]  # 테스트용 키워드


def context(record: HistoryRecord, **values: object) -> AlertContext:
    base: dict[str, object] = {
        "history": record,
        "student_name": "홍길동",
        "cohort_label": "AI 개발 7기",
        "break_limit_minutes": 10,
        "assistant_slack_ids": ["U1", "U2"],
        "detail_url": "https://bo.example/admin/attendance/students/1?history=1",
    }
    return AlertContext(**(base | values))  # type: ignore[arg-type]  # 테스트용 키워드


def test_in_class_types_exclude_day_end_and_reference() -> None:
    assert HistoryType.NO_CHECKOUT not in IN_CLASS_ALERT_TYPES
    assert HistoryType.LATE_CHECKOUT not in IN_CLASS_ALERT_TYPES
    assert HistoryType.NO_PARTICIPATION not in IN_CLASS_ALERT_TYPES
    assert HistoryType.READY not in IN_CLASS_ALERT_TYPES
    assert HistoryType.REENTRY not in IN_CLASS_ALERT_TYPES  # 재입실은 참고 (T61 ②)
    assert HistoryType.MID_EXIT not in IN_CLASS_ALERT_TYPES
    assert {HistoryType.EXIT_OVER_LIMIT, HistoryType.LOW_PARTICIPATION} <= IN_CLASS_ALERT_TYPES
    assert len(IN_CLASS_ALERT_TYPES) == 6


def test_delivery_id_is_deterministic_sha256() -> None:
    history_id = uuid.UUID("00000000-0000-7000-8000-000000000001")
    expected = hashlib.sha256(f"HISTORY_ALERT:{history_id}:SLACK".encode()).hexdigest()
    assert alert_delivery_id(history_id) == expected


def test_title_counts_month_order_for_break_over_limit() -> None:
    record = history(HistoryType.BREAK_OVER_LIMIT, row(kst(14), 15, seq=2))
    assert title(record) == "1회 휴식 초과 (이번 달 2번째)"
    canceled = history(HistoryType.BREAK_OVER_LIMIT, row(kst(14), 15, canceled=True))
    assert title(canceled) == "1회 휴식 초과 (경고 취소)"
    assert title(history(HistoryType.EARLY_EXIT)) == "조기 퇴실"


def lines(record: HistoryRecord, **values: object) -> list[str]:
    message = render(context(record, **values))
    text: str = message.blocks[0]["text"]["text"]
    return text.split("\n")


def test_reason_lines_without_facts() -> None:
    assert reason(history(HistoryType.ZEP_LATE_ENTRY), 10) == (
        "12/10(목) 14:05까지 ZEP 입실·카메라 ON 없음"
    )
    closed = history(HistoryType.BREAK_OVER_LIMIT, row(kst(13, 50), 35, seq=2))
    assert (
        reason(closed, 25) == "12/10(목) 13:50~14:25 카메라 꺼짐 35분 (회당 제한 25분, 10분 초과)"
    )
    still = history(HistoryType.BREAK_OVER_LIMIT, row(kst(13, 50), 15, open_=True, seq=2))
    assert reason(still, 25) == "12/10(목) 13:50부터 카메라 꺼짐 (회당 제한 25분 초과)"
    away = history(HistoryType.EXIT_OVER_LIMIT, row(kst(13, 30), 30, BreakKind.ZEP_EXIT))
    assert reason(away, 20) == "12/10(목) 13:30~14:00 ZEP 이탈 30분 (회당 제한 20분, 10분 초과)"
    assert render(context(away)).text == "ZEP 이탈 시간 초과 알림 | AI 개발 7기 홍길동"
    gone = history(HistoryType.EXIT_OVER_LIMIT, row(kst(13, 30), 0, BreakKind.ZEP_EXIT, open_=True))
    assert reason(gone, 20) == "12/10(목) 13:30 ZEP 퇴장 후 미복귀 (회당 제한 20분 초과)"
    early = history(HistoryType.EARLY_EXIT, row(kst(16), 0, BreakKind.ZEP_EXIT, open_=True))
    assert reason(early, 10) == "12/10(목) 16:00 ZEP 퇴장 후 수업 종료까지 미복귀"


def facts(**values: object) -> DayFacts:
    base: dict[str, object] = {
        "at": kst(15, 20),
        "break_total": 75,
        "break_allowance": 60,
        "absent": 245,
        "training": 480,
        "entry_deadline": kst(10, 10),
        "entry_is_hrd": True,
        "end": kst(18, 50),
    }
    return DayFacts(**(base | values))  # type: ignore[arg-type]  # 테스트용 키워드


def test_reason_lines_with_numbers() -> None:
    late = history(HistoryType.ZEP_LATE_ENTRY)
    assert reason(late, 10, facts()) == (
        "12/10(목) HRD 입실 마감 10:10까지 ZEP 입실·카메라 ON 없음"
    )
    grace = facts(entry_deadline=kst(10, 15), entry_is_hrd=False)
    assert reason(late, 10, grace) == "12/10(목) ZEP 입실 마감 10:15까지 ZEP 입실·카메라 ON 없음"
    assert reason(history(HistoryType.DAILY_BREAK_EXCEEDED), 10, facts()) == (
        "12/10(목) 15:20 기준 휴식 합계 75분 (하루 제한 60분, 15분 초과)"
    )
    assert reason(history(HistoryType.LOW_PARTICIPATION), 10, facts()) == (
        "12/10(목) 15:20 기준 미참여 245분, 소정 훈련 시간 480분의 50% 넘음"
    )
    assert render(context(history(HistoryType.LOW_PARTICIPATION))).text == (
        "결석 처리 필요 알림 | AI 개발 7기 홍길동"
    )
    early = history(HistoryType.EARLY_EXIT, row(kst(16, 15), 0, BreakKind.ZEP_EXIT, open_=True))
    assert reason(early, 10, facts()) == "12/10(목) 16:15 ZEP 퇴장 후 수업 종료 18:50까지 미복귀"


def test_render_pending_is_orange_with_tags_target_and_primary_link() -> None:
    record = history(HistoryType.BREAK_OVER_LIMIT, row(kst(13, 50), 15, seq=3))
    message = render(context(record))
    assert message.color == PENDING_COLOR
    assert message.text == "휴식 시간 초과 알림 | AI 개발 7기 홍길동"
    assert lines(record) == [
        "⚠️ *휴식 시간 초과 알림*  <@U1> <@U2>",
        "*AI 개발 7기 홍길동*",
        "• 12월 경고 누적: 3회",
        "• 사유: 12/10(목) 13:50~14:05 카메라 꺼짐 15분 (회당 제한 10분, 5분 초과)",
    ]
    assert len(message.blocks) == 2  # 한 블록 + 버튼 (Slack '더 보기'로 접히지 않게)
    (link,) = message.blocks[-1]["elements"]  # 처리 버튼 없이 상세 보기 링크만 (T70)
    assert link["text"]["text"] == "상세 보기 ↗"
    assert link["style"] == "primary"
    assert link["url"] == "https://bo.example/admin/attendance/students/1?history=1"


def test_month_count_only_for_break_over_limit() -> None:
    canceled = history(HistoryType.BREAK_OVER_LIMIT, row(kst(13), 25, canceled=True))
    assert lines(canceled)[2] == "• 12월 경고 누적: 경고 취소"
    late = lines(history(HistoryType.ZEP_LATE_ENTRY), assistant_slack_ids=[])
    assert late == [
        "⚠️ *ZEP 미입실 알림*",
        "*AI 개발 7기 홍길동*",
        "• 사유: 12/10(목) 14:05까지 ZEP 입실·카메라 ON 없음",
    ]


def test_history_url_opens_student_day() -> None:
    record = history(HistoryType.EXIT_OVER_LIMIT)
    assert history_url("https://bo.example", record) == (
        f"https://bo.example/admin/attendance/students/{record.student_id}"
        f"?cohort={record.cohort_id}&date=2026-12-10&history={record.id}"
    )


def test_render_processed_is_green_with_processed_at() -> None:
    done = {
        "check_status": CheckStatus.DONE,
        "check_result": CheckResult.NO_CORRECTION,
        "checked_at": kst(15, 30),
    }
    record = history(HistoryType.ZEP_LATE_ENTRY, **done)
    message = render(context(record, checked_by_name="김조교", checked_by_slack_id="U7"))
    assert message.color == DONE_COLOR
    assert message.text == "[처리완료] ZEP 미입실 알림 | AI 개발 7기 홍길동"
    text = lines(record, checked_by_name="김조교", checked_by_slack_id="U7")
    assert text[0] == "✅ *[처리완료] ZEP 미입실 알림*  <@U1> <@U2>"
    assert text[-1] == "• 처리일시: 12/10(목) 15:30 (<@U7>)"
    (link,) = message.blocks[-1]["elements"]
    assert "style" not in link  # 처리 뒤에는 기본색
    assert lines(record, checked_by_name="김조교")[-1] == "• 처리일시: 12/10(목) 15:30 (김조교)"
    followed = history(
        HistoryType.EXIT_OVER_LIMIT,
        row(kst(17), 110, BreakKind.ZEP_EXIT),
        **(done | {"check_result": CheckResult.EARLY_EXIT_FOLLOWED}),
    )
    assert lines(followed)[-1] == "• 처리일시: 12/10(목) 15:30 (조기 퇴실로 이어짐)"


def test_summary_counts_by_type_without_names() -> None:
    day = date(2026, 12, 9)
    student = uuid.uuid4()

    def pending(type_: HistoryType, student_id: uuid.UUID) -> HistoryRecord:
        return HistoryRecord(
            id=uuid.uuid4(),
            cohort_id=uuid.uuid4(),
            student_id=student_id,
            attend_date=day,
            type=type_,
            occurred_at=datetime(2026, 12, 9, 18, 50, tzinfo=KST),
            needs_check=True,
            check_status=CheckStatus.PENDING,
        )

    others = [uuid.uuid4() for _ in range(30)]
    records = [pending(HistoryType.NO_CHECKOUT, s) for s in others] + [
        pending(HistoryType.BREAK_OVER_LIMIT, student),
        pending(HistoryType.EARLY_EXIT, student),
    ]
    message = render_summary(
        SummaryContext(
            day=day,
            cohort_label="AI 개발 7기",
            pending=records,
            student_names={student: "홍길동", **{s: f"학생{i:02d}" for i, s in enumerate(others)}},
            past_pending=0,
            tag_slack_ids=("U1",),
            histories_url="https://bo.example/h",
        )
    )
    assert message.color == PENDING_COLOR
    assert len(message.blocks) == 2  # 수강생이 많아도 길어지지 않는다 (T76)
    assert message.blocks[0]["text"]["text"].split("\n") == [
        "📋 *12/9(수) AI 개발 7기 출결 아침 요약*  <@U1>",
        "• 확인 대기: 32건 (휴식 시간 초과 1건 · 조기 퇴실(미복귀) 1건 · 미퇴실 30건)",
        "• 대상 인원: 31명 (학생00, 학생01, 학생02, 학생03, 학생04 외 26명)",  # 5명까지 (T79)
    ]
    assert message.blocks[1]["elements"][0]["style"] == "primary"


def test_day_facts_counts_breaks_and_absence() -> None:
    schedule = DaySchedule.of(AttendanceSettings(cohort_id=uuid.uuid4()), DAY)  # 10:00~18:50
    camera = row(kst(10, 40), 50)  # 닫힌 카메라 OFF 50분
    away = row(kst(14, 10), 30, BreakKind.ZEP_EXIT)  # 휴식에 넣지 않은 ZEP 이탈 30분
    counted = row(kst(15), 10, BreakKind.ZEP_EXIT, counted=True)  # 휴식으로 본 이탈 10분
    found = day_facts(schedule, kst(10, 5), [camera, away, counted], kst(15, 20), kst(16))
    assert found.at == kst(16)
    assert found.break_total == 60  # 카메라 OFF + 휴식으로 본 이탈
    assert found.absent == 5 + 50 + 30 + 10  # 준비 전 + 모든 구간
    assert found.training == 470  # 10:00~18:50 − 점심 60분
    assert found.entry_is_hrd  # 미입실 유예 0분
    assert found.end == kst(18, 50)
    late = day_facts(schedule, None, [], kst(15, 20), kst(23))
    assert late.at == kst(18, 50)  # 수업 종료로 맞춤
