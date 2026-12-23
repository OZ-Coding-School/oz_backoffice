"""종료 요약·미퇴실 공유 Slack 문구와 다음 감시일 (재설계 R-4, decisions T89)."""

import hashlib
import uuid
from datetime import date, datetime

import pytest

from app.contexts.attendance.domain.alerts import DONE_COLOR, PENDING_COLOR, SlackMessage
from app.contexts.attendance.domain.enums import SlackAlertKind
from app.contexts.attendance.domain.schedule import next_monitoring_day
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.attendance.domain.summaries import (
    AbsenceRow,
    EndSummaryData,
    OutingRow,
    PendingRow,
    SummaryStudent,
    no_checkout_send_at,
    render_end_summary,
    render_no_checkout_share,
    student_day_url,
    summary_delivery_id,
    summary_name,
)
from app.shared.time import KST

pytestmark = pytest.mark.unit

DAY = date(2026, 12, 22)  # 화요일
A, B, C = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
STUDENTS = {
    A: SummaryStudent(name="홍길동", url="https://x/a"),
    B: SummaryStudent(name="김철수A", url="https://x/b"),
    C: SummaryStudent(name="이영희", url="https://x/c"),
}


def section(message: SlackMessage) -> list[str]:
    text: str = message.blocks[0]["text"]["text"]
    return text.split("\n")


def test_empty_end_summary_says_nothing_to_report() -> None:
    m = render_end_summary(
        cohort="헬스케어 7기", day=DAY, data=EndSummaryData(), students={}, tags=["U1", "U2"]
    )
    assert section(m) == [
        "📋 *헬스케어 7기 2026.12.22(화) 출결 특이사항 정리*  <@U1> <@U2>",
        "• 특이사항 없음",
    ]
    assert len(m.blocks) == 1  # 안내 없음
    assert m.color == DONE_COLOR
    assert m.text == "헬스케어 7기 2026.12.22(화) 출결 특이사항 정리"


def test_end_summary_shows_every_group() -> None:
    data = EndSummaryData(
        outing=(OutingRow(student_id=A, over_limit_count=2, monthly_warnings=3),),
        absence=(AbsenceRow(student_id=B, total_break=250, non_participation=170),),
        pending=(
            PendingRow(
                student_id=C, break_start=datetime(2026, 12, 22, 17, 5, tzinfo=KST), minutes=25
            ),
        ),
    )
    m = render_end_summary(cohort="헬스케어 7기", day=DAY, data=data, students=STUDENTS, tags=[])
    assert section(m) == [
        "📋 *헬스케어 7기 2026.12.22(화) 출결 특이사항 정리*",
        "• 1회 휴식 제한 초과 경고 누적으로 인한 외출 처리 대상자",
        "  • <https://x/a|홍길동>",
        "    • 금일 1회 휴식 제한 초과 횟수 : 2회",
        "    • 월 누적 경고 횟수: 3회",
        "• 금일 훈련 불참 시간 누적으로 인한 결석(100분의 50미만 출석)처리 대상자",
        "  • <https://x/b|김철수A>",
        "    • 금일 휴식 시간 누계: 250분",
        "    • 금일 훈련 불참으로 간주된 시간 누계: 170분",
        "• 1회 휴식 제한 초과 경고 처리 대기",
        "  • <https://x/c|이영희>",
        "    • 휴식 시작: 17:05 / 경과 시간: 25분",
    ]
    assert m.blocks[1]["elements"][0]["text"] == (
        "해당 수강생들 개별 면담 후 금일 출결 정정 처리를 확정 및 안내 부탁드립니다."
    )
    assert m.color == PENDING_COLOR


def test_end_summary_shows_only_groups_with_rows() -> None:
    data = EndSummaryData(absence=(AbsenceRow(student_id=A, total_break=0, non_participation=0),))
    lines = section(render_end_summary(cohort="c", day=DAY, data=data, students=STUDENTS, tags=[]))
    assert [line for line in lines if line.startswith("• ")] == [
        "• 금일 훈련 불참 시간 누적으로 인한 결석(100분의 50미만 출석)처리 대상자"
    ]


def test_end_summary_unknown_student_has_placeholder() -> None:
    data = EndSummaryData(
        outing=(OutingRow(student_id=uuid.uuid4(), over_limit_count=1, monthly_warnings=2),)
    )
    lines = section(render_end_summary(cohort="c", day=DAY, data=data, students={}, tags=[]))
    assert lines[2] == "  • (이름 없음)"


def test_no_checkout_share() -> None:
    m = render_no_checkout_share(
        cohort="헬스케어 7기",
        today=date(2026, 12, 23),
        students=[STUDENTS[A], STUDENTS[C]],
        tags=["U1"],
    )
    assert section(m) == [
        "📋 *헬스케어 7기 2026.12.23(수) 미퇴실자 공유*  <@U1>",
        "• <https://x/a|홍길동>",
        "• <https://x/c|이영희>",
    ]
    assert m.blocks[1]["elements"][0]["text"].startswith("해당 수강생들 개별 확인 후 HRD-Net")
    assert m.color == PENDING_COLOR


@pytest.mark.parametrize(
    ("name", "duplicate", "nickname", "expected"),
    [
        ("홍길동", False, "HC_07_홍길동A", "홍길동"),
        ("홍길동", True, "HC_07_홍길동A", "홍길동A"),
        ("홍길동", True, "HC_07_홍길동", "홍길동"),
        ("홍길동", True, None, "홍길동"),
        ("홍길동", True, "수동닉네임", "홍길동"),
        ("홍길동", True, "HC_07_홍길동_x", "홍길동"),
    ],
)
def test_summary_name(name: str, duplicate: bool, nickname: str | None, expected: str) -> None:
    assert summary_name(name, duplicate, nickname) == expected


def test_student_day_url_and_send_time() -> None:
    cid, sid = uuid.uuid4(), uuid.uuid4()
    assert student_day_url("https://f", cid, sid, DAY) == (
        f"https://f/admin/attendance/students/{sid}?cohort={cid}&date=2026-12-22"
    )
    assert no_checkout_send_at(DAY) == datetime(2026, 12, 22, 9, 0, tzinfo=KST)


def test_summary_delivery_id_matches_sql_key() -> None:
    cid = uuid.uuid4()
    key = f"DAILY_SUMMARY:END_SUMMARY:{cid}:2026-12-22:SLACK"
    assert summary_delivery_id(SlackAlertKind.END_SUMMARY, cid, DAY) == (
        hashlib.sha256(key.encode()).hexdigest()
    )
    assert summary_delivery_id(SlackAlertKind.END_SUMMARY, cid, DAY) != summary_delivery_id(
        SlackAlertKind.NO_CHECKOUT_SHARE, cid, DAY
    )


def test_next_monitoring_day_skips_weekend_and_holidays() -> None:
    settings = AttendanceSettings(cohort_id=uuid.uuid4())
    friday = date(2026, 12, 25)
    assert next_monitoring_day(settings, friday, set()) == date(2026, 12, 28)
    assert next_monitoring_day(settings, friday, {date(2026, 12, 28)}) == date(2026, 12, 29)
    assert next_monitoring_day(settings, DAY, set()) == date(2026, 12, 23)
    assert next_monitoring_day(settings, DAY, set(), within=0) is None
