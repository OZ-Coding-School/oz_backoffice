"""알림·DM 종류·값·수강생 DM 문구 (재설계 R-3a·R-3b, decisions T85~T88)."""

import uuid
from datetime import date, datetime, timedelta

import pytest

from app.contexts.attendance.domain.enums import (
    BreakEndReason,
    BreakKind,
    DmKind,
    HistoryType,
    SlackAlertKind,
)
from app.contexts.attendance.domain.history_record import HistoryRecord
from app.contexts.attendance.domain.notices import (
    DM_LABELS,
    SLACK_ALERT_LABELS,
    day_label,
    dm_kind,
    notice_values,
    render_dm,
    slack_alert_kind,
)
from app.contexts.attendance.domain.schedule import DaySchedule
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.attendance.domain.state import IntervalRow
from app.shared.time import KST

pytestmark = pytest.mark.unit

DAY = date(2026, 12, 22)  # 화요일
SCHEDULE = DaySchedule.of(AttendanceSettings(cohort_id=uuid.uuid4()), DAY)


def kst(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, 22, hour, minute, tzinfo=KST)


def row(
    start: datetime,
    minutes: int,
    *,
    overflow: int = 0,
    open_: bool = False,
    reason: BreakEndReason | None = BreakEndReason.RETURNED,
) -> IntervalRow:
    return IntervalRow(
        id=uuid.uuid4(),
        kind=BreakKind.CAMERA_OFF,
        started_at=start,
        start=None,
        ended_at=None if open_ else start + timedelta(minutes=minutes),
        end_reason=None if open_ else reason,
        minutes=minutes,
        overflow_minutes=overflow,
    )


def history(type_: HistoryType, interval: IntervalRow | None = None, at: datetime | None = None):  # type: ignore[no-untyped-def]  # 테스트 도우미
    return HistoryRecord(
        id=uuid.uuid4(),
        cohort_id=uuid.uuid4(),
        student_id=uuid.uuid4(),
        attend_date=DAY,
        type=type_,
        occurred_at=at or kst(10, 5),
        interval=interval,
    )


def test_labels_cover_all_kinds() -> None:
    assert set(SLACK_ALERT_LABELS) == set(SlackAlertKind)
    assert set(DM_LABELS) == set(DmKind)


@pytest.mark.parametrize(
    ("record", "slack", "dm"),
    [
        (history(HistoryType.QR_MISSING), None, DmKind.QR_MISSING),
        (history(HistoryType.ZEP_ABSENT), None, DmKind.ZEP_ABSENT),
        (history(HistoryType.CAMERA_OFF), None, DmKind.CAMERA_OFF),
        (
            history(HistoryType.BREAK_OVER_LIMIT),
            SlackAlertKind.BREAK_OVER_LIMIT,
            DmKind.BREAK_OVER_LIMIT,
        ),
        (
            history(HistoryType.DAILY_BREAK_OVER),
            SlackAlertKind.DAILY_BREAK_OVER,
            DmKind.DAILY_BREAK_OVER,
        ),
        (
            history(HistoryType.ABSENCE_TARGET),
            SlackAlertKind.ABSENCE_TARGET,
            DmKind.ABSENCE_TARGET,
        ),
        (history(HistoryType.BREAK_END, row(kst(14), 10)), None, DmKind.BREAK_REMAINING),
        (
            history(HistoryType.BREAK_END, row(kst(14), 10, overflow=3)),
            SlackAlertKind.NON_PARTICIPATION,
            DmKind.BREAK_OVERUSE,
        ),
        (
            history(
                HistoryType.BREAK_END,
                row(kst(14), 10, overflow=3, reason=BreakEndReason.CLASS_END),
            ),
            SlackAlertKind.NON_PARTICIPATION,
            DmKind.BREAK_OVERUSE,
        ),
        # 감시 제외로 닫힌 휴식은 보내지 않는다 (T86 ③)
        (
            history(
                HistoryType.BREAK_END, row(kst(14), 10, overflow=3, reason=BreakEndReason.EXCLUDED)
            ),
            None,
            None,
        ),
        (history(HistoryType.BREAK_START, row(kst(14), 10, open_=True)), None, None),
        (history(HistoryType.ZEP_ENTER), None, None),
        (history(HistoryType.NO_CHECKOUT), None, None),
        # 외출 처리 대상은 Slack 알림 없이 DM만 (1회 초과 알림의 안내로 대신한다, T88)
        (history(HistoryType.OUTING_TARGET), None, DmKind.OUTING_TARGET),
    ],
)
def test_kinds(record: HistoryRecord, slack: SlackAlertKind | None, dm: DmKind | None) -> None:
    assert slack_alert_kind(record) == slack
    assert dm_kind(record) == dm


def test_values_while_break_is_open() -> None:
    """1회 초과: 그 시각까지 센 분, 앞선 휴식과 합친 누계."""
    earlier = row(kst(10, 30), 30)
    current = row(kst(14), 0, open_=True)
    record = history(HistoryType.BREAK_OVER_LIMIT, current, at=kst(14, 20))
    v = notice_values(
        record, SCHEDULE, daily_limit=80, intervals=[earlier, current], monthly_warnings=1
    )
    assert (v.break_start, v.break_end, v.break_minutes) == (kst(14), None, 20)
    assert (v.total_break, v.non_participation, v.overflow) == (50, 0, 0)
    assert (v.break_limit, v.daily_limit, v.half_training) == (20, 80, 235)
    assert v.entry_deadline == kst(10, 10)
    assert v.monthly_warnings == 1


def test_values_open_break_past_daily_limit() -> None:
    earlier = row(kst(10, 30), 70)
    current = row(kst(14), 0, open_=True)
    record = history(HistoryType.DAILY_BREAK_OVER, current, at=kst(14, 15))
    v = notice_values(record, SCHEDULE, daily_limit=80, intervals=[earlier, current])
    assert (v.break_minutes, v.total_break, v.overflow, v.non_participation) == (15, 85, 5, 5)


def test_values_after_break_uses_row_and_counts_earlier_only() -> None:
    first = row(kst(10, 30), 70)
    current = row(kst(14), 25, overflow=15)
    later = row(kst(16), 10, overflow=10)
    record = history(HistoryType.BREAK_END, current, at=kst(14, 25))
    v = notice_values(record, SCHEDULE, daily_limit=80, intervals=[later, first, current])
    assert (v.break_start, v.break_end) == (kst(14), kst(14, 25))
    assert (v.break_minutes, v.overflow, v.total_break, v.non_participation) == (25, 15, 95, 15)
    assert v.remaining == 0
    assert not v.already_over


def test_already_over_and_remaining() -> None:
    first = row(kst(10, 30), 90, overflow=10)
    current = row(kst(14), 10, overflow=10)
    v = notice_values(
        history(HistoryType.BREAK_END, current),
        SCHEDULE,
        daily_limit=80,
        intervals=[first, current],
    )
    assert v.already_over
    assert v.non_participation == 20

    small = row(kst(14), 15)
    v = notice_values(
        history(HistoryType.BREAK_END, small),
        SCHEDULE,
        daily_limit=80,
        intervals=[row(kst(10, 30), 20), small],
    )
    assert (v.remaining, v.already_over) == (45, False)


def test_day_label() -> None:
    assert day_label(DAY) == "2026.12.22(화)"


def values(record: HistoryRecord, intervals: list[IntervalRow] | None = None):  # type: ignore[no-untyped-def]  # 테스트 도우미
    return notice_values(record, SCHEDULE, daily_limit=80, intervals=intervals or [])


def test_qr_missing_text_matches_document() -> None:
    """재설계 문서 7번 + T85 (마감 전에 나가는 문구)."""
    text = render_dm(DmKind.QR_MISSING, "홍길동", values(history(HistoryType.QR_MISSING)))
    assert text == (
        "## [오즈코딩스쿨 2026.12.22(화) 출결 안내]\n"
        "\n"
        "홍길동 님, 곧 금일 정상 입실 마감 시각(10:10)이 됩니다.\n"
        "현재 HRD-Net 앱에서 입실 QR을 스캔하지 않은 상태로 확인되고 있습니다.\n"
        "이 메시지를 확인하시는대로 입실 QR 스캔 후 ZEP에 접속해 카메라를 켜고 수강준비를 "
        "완료해주세요.\n"
        "\n"
        "개인 사정으로 수업에 참여하기 어려운 경우 운영진을 통해 상황을 공유한 후 지각, "
        "결석 처리해주세요.\n"
        "HRD-Net 앱 접속 장애로 입실 QR을 스캔하기 어려운 경우 운영진을 통해 출결 정정 "
        "도움받으실 수 있습니다.\n"
        "\n"
        "-# - 출석 관리 규정에 따라 HRD-Net 입실 QR 스캔 이후 ZEP 접속 후 카메라를 켠 상태가 "
        "확인되어야만 정상 훈련 참석으로 인정합니다.\n"
        "-# - 개인 사정으로 접속이 불가능한 상황이라면 운영진에게 사전에 공유해주세요.\n"
        "-# - 네트워크 장애, 장비 결함 등의 이슈로 부득이하게 ZEP 접속 또는 카메라를 켜기 "
        "어려운 상황이라면 운영진에게 즉시 상황을 공유해주세요."
    )


def lines_of(kind: DmKind, record: HistoryRecord, intervals: list[IntervalRow]) -> list[str]:
    return render_dm(kind, "홍길동", values(record, intervals)).split("\n")


@pytest.mark.parametrize(
    ("kind", "type_", "title", "first"),
    [
        (
            DmKind.ZEP_ABSENT,
            HistoryType.ZEP_ABSENT,
            "출결 안내",
            "홍길동 님, 정규 일정 시작 시간이 지났음에도 ZEP 미입실 상태로 확인되고 있습니다.",
        ),
        (
            DmKind.CAMERA_OFF,
            HistoryType.CAMERA_OFF,
            "출결 안내",
            "홍길동 님, 현재 ZEP에는 접속하셨지만 정규 일정 시작 시간이 지났음에도 카메라가 "
            "꺼진 상태로 확인됩니다.",
        ),
    ],
)
def test_entry_dm_texts(kind: DmKind, type_: HistoryType, title: str, first: str) -> None:
    lines = lines_of(kind, history(type_), [])
    assert lines[0] == f"## [오즈코딩스쿨 2026.12.22(화) {title}]"
    assert lines[2] == first


def test_break_dm_texts() -> None:
    earlier = row(kst(10, 30), 30)
    current = row(kst(14), 0, open_=True)
    over = lines_of(
        DmKind.BREAK_OVER_LIMIT,
        history(HistoryType.BREAK_OVER_LIMIT, current, at=kst(14, 20)),
        [earlier, current],
    )
    assert over[0] == "## [오즈코딩스쿨 2026.12.22(화) 1회 휴식 제한 초과 안내]"
    assert over[2] == (
        "홍길동 님, 금일 14:00에 휴식 후 14:20까지 20분이 지나 휴식 제한 기준(20분)을 초과한 "
        "것으로 확인되었습니다."
    )
    assert "1일 휴식 제한 기준(80분)" not in over[2]
    assert any("일일 휴식 제한 기준(80분)" in line for line in over)

    daily = lines_of(
        DmKind.DAILY_BREAK_OVER,
        history(HistoryType.DAILY_BREAK_OVER, current, at=kst(14, 50)),
        [row(kst(10, 30), 30), current],
    )
    assert daily[2] == (
        "홍길동 님, 금일 정규 일정 시작 이후 현재(14:50)까지 총 80분 휴식 시간 사용으로 "
        "1일 휴식 제한 기준(80분)을 초과한 것으로 확인되었습니다."
    )


def test_return_dm_texts() -> None:
    first = row(kst(10, 30), 20)
    small = row(kst(14), 15)
    remaining = lines_of(
        DmKind.BREAK_REMAINING, history(HistoryType.BREAK_END, small), [first, small]
    )
    assert remaining[0] == "## [오즈코딩스쿨 2026.12.22(화) 잔여 휴식시간 안내]"
    assert remaining[2] == (
        "홍길동 님, 금일 14:00 ~ 14:15 휴식으로 15분이 차감되어 금일 남은 휴식 시간이 45분 "
        "남았습니다."
    )

    partial = row(kst(14), 25, overflow=15)
    overuse = lines_of(
        DmKind.BREAK_OVERUSE, history(HistoryType.BREAK_END, partial), [row(kst(10), 70), partial]
    )
    assert overuse[0] == "## [오즈코딩스쿨 2026.12.22(화) 휴식 초과 사용 안내]"
    assert overuse[2:5] == [
        "홍길동 님, 금일 14:00 ~ 14:25(25분) 휴식 시간 중 1일 휴식 제한 초과분(15분)은 출석 "
        "관리 규정에 따라 훈련 불참 시간으로 처리됩니다.",
        "금일 잔여 휴식 시간은 0분이며, 총 훈련 불참 시간은 15분 입니다.",
        "훈련 불참 시간이 일일 소정 훈련 시간의 절반(235분)을 초과하는 경우 100분의 50미만 "
        "출석으로 운영진 직권으로 결석처리 될 수 있습니다.",
    ]

    all_over = row(kst(14), 10, overflow=10)
    already = lines_of(
        DmKind.BREAK_OVERUSE,
        history(HistoryType.BREAK_END, all_over),
        [row(kst(10), 90, overflow=10), all_over],
    )
    assert already[2:4] == [
        "홍길동 님, 금일 14:00 ~ 14:10 휴식 시간(10분)은 1일 휴식 시간 제한 초과 사용으로 출석 "
        "관리 규정에 따라 훈련 불참 시간으로 처리됩니다.",
        "금일 총 훈련 불참 시간은 20분 입니다.",
    ]


def test_absence_dm_text() -> None:
    current = row(kst(13), 0, open_=True)
    lines = lines_of(
        DmKind.ABSENCE_TARGET,
        history(HistoryType.ABSENCE_TARGET, current, at=kst(17, 25)),
        [row(kst(10, 10), 100), current],
    )
    assert lines[0] == "## [오즈코딩스쿨 2026.12.22(화) 훈련 불참 누적으로 인한 결석처리 예정 안내]"
    # 13:00~17:25 = 265분(점심 끝난 뒤) + 앞선 100분 = 365분 → 불참 285분
    assert lines[2] == (
        "홍길동 님, 금일 훈련 불참 시간이 285분 누적되어 일일 소정 훈련 시간의 절반을 "
        "초과하였습니다."
    )


def test_warning_confirmed_text_matches_document() -> None:
    """재설계 문서 15번 경고 처리 안내 DM: 1회 초과 히스토리 시각 기준 값 + 그달 경고 수."""
    current = row(kst(14), 0, open_=True)
    record = history(HistoryType.BREAK_OVER_LIMIT, current, at=kst(14, 20))
    v = notice_values(record, SCHEDULE, daily_limit=80, intervals=[current], monthly_warnings=1)
    lines = render_dm(DmKind.WARNING_CONFIRMED, "홍길동", v).split("\n")
    assert lines[:12] == [
        "## [오즈코딩스쿨 2026.12.22(화) 출결 경고 부여 확정 안내]",
        "",
        "홍길동 님, 금일 14:00에 휴식 시작 후 미복귀 상태로 20분이 지난 건에 대하여 운영진 검토 "
        "후 조치가 확정되어 안내드립니다.",
        "",
        "- 조치: 출결 경고 1회부여",
        "- 사유: 운영진에게 사전 공유 없이 휴식 제한 기준(20분)을 초과한 것으로 확인됨.",
        "- 이번달 경고 누적 횟수: 1회",
        "",
        "출결 경고가 추가 누적되어 이번달 출결 경고 누적 횟수가 2회 이상 누적되는 경우 출결 관리 "
        "규정에 따라 운영진 직권으로 경고 누적건에 대하여 외출 처리가 가능하니 주의부탁드립니다.",
        "해당 조치와 관련하여 이의 제기 혹은 상담이 필요하신 경우 운영진에게 요청부탁드립니다.",
        "",
        "-# - 출석 관리 규정에 따라 입실 이후 ZEP에서 중도 퇴실해 있거나 카메라가 꺼져 있는 "
        "시간은 휴식시간으로 판별합니다.",
    ]
    assert len(lines) == 15


def test_outing_target_text_matches_document() -> None:
    v = notice_values(
        history(HistoryType.OUTING_TARGET, at=kst(15)),
        SCHEDULE,
        daily_limit=80,
        intervals=[],
        monthly_warnings=2,
    )
    lines = render_dm(DmKind.OUTING_TARGET, "홍길동", v).split("\n")
    assert lines[:5] == [
        "## [오즈코딩스쿨 2026.12.22(화) 출결 정정 처리 예정 안내]",
        "",
        "홍길동 님, 금일 출결 경고 1회 추가 누적으로 월 경고 횟수가 2회 누적되어 금일 출결 규정 "
        "위반사항(휴식 제한 초과)에 대해서 외출로 출결 정정 처리 예정임을 미리 전달드립니다.",
        "해당 조치와 관련하여 이의 제기 혹은 상담이 필요하신 경우 운영진에게 요청부탁드립니다.",
        "",
    ]
    assert len(lines) == 9


def test_no_checkout_text_matches_document() -> None:
    """재설계 문서 21번 (T89): 미퇴실 날짜를 본문에 쓴다."""
    text = render_dm(
        DmKind.NO_CHECKOUT, "홍길동", values(history(HistoryType.NO_CHECKOUT, at=kst(23, 59)))
    )
    assert text == (
        "## [오즈코딩스쿨 2026.12.22(화) HRD-Net 앱 퇴실 QR 스캔 미이행으로 인한 "
        "자동 결석 처리 안내]\n"
        "\n"
        "홍길동 님, 2026.12.22(화)에 HRD-Net 앱에서 퇴실 QR 스캔을 하지않아 HRD-Net "
        "출결행정시스템 규정상 자동으로 결석처리 되었습니다.\n"
        "해당 사항과 관련하여 도움이 필요하신 경우 운영진에게 면담 요청해주세요.\n"
        "\n"
        "-# - HRD-Net 앱 퇴실 QR을 스캔하지 않은 경우 HRD-Net 출결행정시스템 규정상 자동으로 "
        "해당일은 결석처리됩니다."
    )
    # 즉시 DM이 아니라 09:00 큐에서만 보낸다
    assert dm_kind(history(HistoryType.NO_CHECKOUT, at=kst(23, 59))) is None
