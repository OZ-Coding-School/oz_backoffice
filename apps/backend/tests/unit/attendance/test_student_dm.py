"""수강생 Discord DM 문구·값 (decisions T58 ⑦⑧·T60·T62, 계획 AT-13c-2a)."""

import uuid
from datetime import date, datetime, timedelta

import pytest

from app.contexts.attendance.domain.enums import (
    BreakKind,
    CheckResult,
    CheckStatus,
    DmKind,
    DmTemplate,
    HistoryType,
)
from app.contexts.attendance.domain.history_check import HistoryRecord
from app.contexts.attendance.domain.schedule import DaySchedule
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.attendance.domain.state import HistoryDraft, IntervalRow, SlackRef
from app.contexts.attendance.domain.student_dm import (
    TEMPLATES,
    BuiltDm,
    DmContext,
    DmTrigger,
    build,
    evidence,
    exit_result,
    history_triggers,
    no_entry_trigger,
    render,
    sample_values,
)
from app.shared.time import KST

pytestmark = pytest.mark.unit

DAY = date(2026, 12, 16)  # 수요일, 기본 일정 10:00~18:50 · 점심 11:50~12:50
SCHEDULE = DaySchedule.of(AttendanceSettings(cohort_id=uuid.uuid4()), DAY)
COHORT, STUDENT = uuid.uuid4(), uuid.uuid4()
ON_TIME = datetime(2026, 12, 16, 9, 55, tzinfo=KST)
END_REF = SlackRef("9.9", "카메라 ON")


def kst(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, 16, hour, minute, tzinfo=KST)


def row(
    kind: BreakKind,
    start: datetime,
    end: datetime | None = None,
    *,
    minutes: int = 0,
    returned: bool = True,
    counted: bool = False,
    seq: int | None = None,
) -> IntervalRow:
    return IntervalRow(
        id=uuid.uuid4(),
        kind=kind,
        started_at=start,
        start=SlackRef("1.1", "시작"),
        ended_at=end,
        end=END_REF if end is not None and returned else None,
        minutes=minutes,
        over_limit_seq=seq,
        counted_as_break=counted,
    )


def record(
    type: HistoryType,
    at: datetime,
    interval: IntervalRow | None = None,
    *,
    status: CheckStatus | None = None,
    result: CheckResult | None = None,
) -> HistoryRecord:
    return HistoryRecord(
        id=uuid.uuid4(),
        cohort_id=COHORT,
        student_id=STUDENT,
        attend_date=DAY,
        type=type,
        occurred_at=at,
        interval=interval,
        needs_check=status is not None,
        check_status=status,
        check_result=result,
    )


def ctx(kind: DmKind, at: datetime, **kwargs: object) -> DmContext:
    values: dict[str, object] = {"schedule": SCHEDULE, "ready_at": ON_TIME} | kwargs
    return DmContext(kind=kind, at=at, **values)  # type: ignore[arg-type]  # 테스트 편의


def built(value: BuiltDm | str) -> BuiltDm:
    assert isinstance(value, BuiltDm), value
    return value


# ---------------------------------------------------------------- 문구
def test_render_replaces_known_variables_only() -> None:
    text = render(DmTemplate.MID_EXIT, {"이름": "김오즈", "퇴실 시각": "15:03"})
    assert "김오즈 님, 금일 15:03에 ZEP에서 퇴실한" in text
    assert "{1회 휴식 제한}" in text  # 값이 없으면 그대로


@pytest.mark.parametrize("template", list(DmTemplate))
def test_every_template_is_filled_by_sample_values(template: DmTemplate) -> None:
    assert template in TEMPLATES
    text = render(template, {**sample_values(template, SCHEDULE), "이름": "김오즈"})
    assert "{" not in text


def test_sample_values_follow_settings() -> None:
    values = sample_values(DmTemplate.LATE_ENTRY, SCHEDULE)
    assert (values["날짜"], values["요일"], values["1회 휴식 제한"]) == ("2026.12.16", "(수)", "20")
    assert values["시각"] == "10:10"  # 시작 + ZEP 미입실 유예
    assert sample_values(DmTemplate.BREAK_OVER_FIRST, SCHEDULE)["이번달 경고 횟수 합계"] == "1"


# ---------------------------------------------------------------- 만들 일
def test_trigger_key_is_stable_per_ground() -> None:
    history, brk = uuid.uuid4(), uuid.uuid4()
    by_history = DmTrigger(DmKind.LATE_ENTRY, kst(10, 30), history_id=history)
    assert by_history.key == str(history)
    later = DmTrigger(DmKind.LATE_ENTRY, kst(11), history_id=history)
    assert by_history.delivery_id == later.delivery_id
    assert DmTrigger(DmKind.BREAK_RETURN, kst(14), break_id=brk).key == f"BREAK_RETURN:{brk}"
    no_entry = DmTrigger(DmKind.NO_ENTRY, kst(10, 11), student_id=STUDENT)
    assert no_entry.key == f"NO_ENTRY:{STUDENT}:2026-12-16"
    assert len({by_history.delivery_id, no_entry.delivery_id}) == 2


def test_history_triggers_only_for_inserted_dm_types() -> None:
    late = HistoryDraft(HistoryType.ZEP_LATE_ENTRY, kst(10, 30), True)
    ready = HistoryDraft(HistoryType.READY, kst(10, 30), False)
    duplicate = HistoryDraft(HistoryType.MID_EXIT, kst(10, 30), False)  # 유일 제약에 걸림
    brk = uuid.uuid4()
    found = history_triggers([late, ready, duplicate], {late.id, ready.id}, [brk], kst(10, 30))
    assert found == [
        DmTrigger(DmKind.LATE_ENTRY, kst(10, 30), history_id=late.id),
        DmTrigger(DmKind.BREAK_RETURN, kst(10, 30), break_id=brk),
    ]


def test_no_entry_trigger_window() -> None:
    assert no_entry_trigger(STUDENT, SCHEDULE, kst(10, 10)) is None  # 아직 유예 안
    trigger = no_entry_trigger(STUDENT, SCHEDULE, kst(10, 11))
    assert trigger == DmTrigger(
        DmKind.NO_ENTRY, kst(10, 11), student_id=STUDENT, expires_at=kst(10, 16)
    )
    assert no_entry_trigger(STUDENT, SCHEDULE, kst(10, 15)) == trigger  # 같은 일
    assert no_entry_trigger(STUDENT, SCHEDULE, kst(10, 16)) is None  # 5분 넘게 늦음


# ---------------------------------------------------------------- 값
def test_no_entry_time_is_grace_deadline() -> None:
    dm = built(build(ctx(DmKind.NO_ENTRY, kst(10, 11), ready_at=None)))
    assert dm.template is DmTemplate.NO_ENTRY
    assert dm.values["시각"] == "10:10"


def test_break_return_values() -> None:
    earlier = row(BreakKind.CAMERA_OFF, kst(10, 30), kst(11), minutes=30)
    back = row(BreakKind.CAMERA_OFF, kst(14), kst(14, 10), minutes=10)
    context = ctx(DmKind.BREAK_RETURN, kst(14, 10), intervals=[earlier, back], break_id=back.id)
    dm = built(build(context))
    assert dm.template is DmTemplate.BREAK_RETURN
    assert (dm.values["휴식 시작 시각"], dm.values["휴식 종료 시각"]) == ("14:00", "14:10")
    assert dm.values["남은 휴식 시간"] == "40"  # 하루 80분 − 40분
    missing = ctx(DmKind.BREAK_RETURN, kst(14, 10), intervals=[earlier], break_id=back.id)
    assert build(missing) == "break_missing"


def test_history_dm_without_history_is_canceled() -> None:
    assert build(ctx(DmKind.LATE_ENTRY, kst(10, 30))) == "history_missing"


def test_late_entry_uses_remaining_allowance() -> None:
    history = record(HistoryType.ZEP_LATE_ENTRY, kst(10, 30), status=CheckStatus.PENDING)
    dm = built(build(ctx(DmKind.LATE_ENTRY, kst(10, 30), history=history, ready_at=kst(10, 30))))
    assert dm.template is DmTemplate.LATE_ENTRY
    assert dm.values["ZEP 입실 시각"] == "10:30"
    assert dm.values["남은 휴식 시간"] == "70"  # 남은 7시간 20분 → 7시간(버림) × 10분
    assert dm.values["1일 휴식 제한"] == "70"


@pytest.mark.parametrize(
    ("seq", "template", "before", "total"),
    [
        (1, DmTemplate.BREAK_OVER_FIRST, "0", "1"),
        (3, DmTemplate.BREAK_OVER_REPEAT, "2", "3"),
    ],
)
def test_break_over_picks_template_by_month_seq(
    seq: int, template: DmTemplate, before: str, total: str
) -> None:
    open_row = row(BreakKind.CAMERA_OFF, kst(14), seq=seq)
    history = record(
        HistoryType.BREAK_OVER_LIMIT, kst(14, 20), open_row, status=CheckStatus.PENDING
    )
    dm = built(build(ctx(DmKind.BREAK_OVER, kst(14, 21), history=history)))
    assert dm.template is template
    assert dm.values["시각"] == "14:00"
    assert dm.values["경과 시간"] == "21"
    assert (dm.values["이번달 기존 경고 횟수"], dm.values["이번달 경고 횟수 합계"]) == (
        before,
        total,
    )


def test_break_over_with_canceled_warning_is_not_sent() -> None:
    history = record(HistoryType.BREAK_OVER_LIMIT, kst(14, 20), row(BreakKind.CAMERA_OFF, kst(14)))
    assert build(ctx(DmKind.BREAK_OVER, kst(14, 21), history=history)) == "warning_canceled"


def test_daily_break_total_counts_breaks_until_at() -> None:
    rows = [
        row(BreakKind.CAMERA_OFF, kst(10, 30), kst(11, 30), minutes=60),
        row(BreakKind.ZEP_EXIT, kst(14), kst(14, 15), minutes=15, counted=True),
        row(BreakKind.ZEP_EXIT, kst(15), kst(15, 30), minutes=30),  # 휴식에 넣지 않음
        row(BreakKind.CAMERA_OFF, kst(16)),  # 진행 중
    ]
    history = record(HistoryType.DAILY_BREAK_EXCEEDED, kst(16, 10), status=CheckStatus.PENDING)
    context = ctx(DmKind.DAILY_BREAK_OVER, kst(16, 10), history=history, intervals=rows)
    dm = built(build(context))
    assert dm.template is DmTemplate.DAILY_BREAK_OVER
    assert dm.values["휴식 시간 합계"] == "85"


def test_low_participation_values_and_grouped_evidence() -> None:
    over = row(BreakKind.ZEP_EXIT, kst(14), kst(16), minutes=120)
    rows = [
        row(BreakKind.CAMERA_OFF, kst(11), kst(11, 20), minutes=20),
        row(BreakKind.ZEP_EXIT, kst(13), kst(13, 10), minutes=10, counted=True),
        over,
        row(BreakKind.ZEP_EXIT, kst(17)),  # 아직 돌아오지 않음
    ]
    check = record(HistoryType.EXIT_OVER_LIMIT, kst(14, 20), over, status=CheckStatus.PENDING)
    history = record(HistoryType.LOW_PARTICIPATION, kst(18), status=CheckStatus.PENDING)
    context = ctx(
        DmKind.LOW_PARTICIPATION,
        kst(18),
        history=history,
        ready_at=kst(10, 35),
        intervals=rows,
        exit_checks={over.id: check},
    )
    dm = built(build(context))
    assert dm.template is DmTemplate.LOW_PARTICIPATION
    assert (dm.values["미참여 시간"], dm.values["참여 시간"], dm.values["소정 훈련 시간"]) == (
        "245",
        "225",
        "470",
    )
    assert dm.values["근거목록"] == (
        "- 지각 입실 내역\n  - 10:35 입실 완료 (35분)\n\n"
        "- 휴식 내역\n  - 11:00 ~ 11:20 휴식 (20분)\n  - 13:00 ~ 13:10 휴식 (10분, ZEP 퇴실)\n\n"
        "- ZEP 중도 퇴실 후 재입실 내역 (운영진 확인 후 휴식 또는 외출 처리)\n"
        "  - 14:00(퇴실) ~ 16:00(복귀) (120분, 확인 대기)\n\n"
        "- ZEP 중도 퇴실 후 미입실 내역\n  - 17:00 퇴실 ~ 현재 (60분)"
    )


def test_evidence_hides_empty_groups_and_shows_closed_exit() -> None:
    gone = row(BreakKind.ZEP_EXIT, kst(17), kst(18, 50), minutes=110, returned=False)
    context = ctx(DmKind.LOW_PARTICIPATION, kst(18, 51), intervals=[gone])
    assert (
        evidence(context, kst(18, 51)) == "- ZEP 중도 퇴실 후 미입실 내역\n  - 17:00 퇴실 (110분)"
    )


@pytest.mark.parametrize(
    ("status", "result", "counted", "seq", "text"),
    [
        (CheckStatus.PENDING, None, False, None, "확인 대기"),
        (CheckStatus.DONE, CheckResult.CORRECTION_REQUESTED, False, None, "정정 요청함"),
        (CheckStatus.DONE, CheckResult.NO_CORRECTION, True, None, "휴식 처리"),
        (CheckStatus.DONE, CheckResult.NO_CORRECTION, True, 2, "휴식 처리 + 경고"),
        (CheckStatus.DONE, CheckResult.NO_CORRECTION, False, None, "휴식에 넣지 않음"),
    ],
)
def test_exit_result(
    status: CheckStatus, result: CheckResult | None, counted: bool, seq: int | None, text: str
) -> None:
    interval = row(BreakKind.ZEP_EXIT, kst(14), kst(16), minutes=120, counted=counted, seq=seq)
    check = record(HistoryType.EXIT_OVER_LIMIT, kst(14, 20), interval, status=status, result=result)
    assert exit_result(check, interval) == text


def test_early_exit_leave_or_absent() -> None:
    leave_row = row(BreakKind.ZEP_EXIT, kst(17), kst(18, 50), minutes=110, returned=False)
    history = record(HistoryType.EARLY_EXIT, kst(18, 50), leave_row, status=CheckStatus.PENDING)
    context = ctx(DmKind.EARLY_EXIT, kst(18, 51), history=history, intervals=[leave_row])
    dm = built(build(context))
    assert dm.template is DmTemplate.EARLY_LEAVE
    assert (dm.values["퇴실 시각"], dm.values["참여 시간"]) == ("17:00", "360")

    absent_row = row(BreakKind.ZEP_EXIT, kst(13), kst(18, 50), minutes=350, returned=False)
    history = record(HistoryType.EARLY_EXIT, kst(18, 50), absent_row, status=CheckStatus.PENDING)
    context = ctx(DmKind.EARLY_EXIT, kst(18, 51), history=history, intervals=[absent_row])
    dm = built(build(context))
    assert dm.template is DmTemplate.EARLY_ABSENT
    assert (dm.values["퇴실 시각"], dm.values["참여 시간"]) == ("13:00", "120")

    already = ctx(
        DmKind.EARLY_EXIT,
        kst(18, 51),
        history=history,
        intervals=[absent_row],
        low_participation_sent=True,
    )
    assert build(already) == "low_participation_sent"


def test_mid_exit_time() -> None:
    history = record(HistoryType.MID_EXIT, kst(15, 3))
    dm = built(build(ctx(DmKind.MID_EXIT, kst(15, 3), history=history)))
    assert dm.template is DmTemplate.MID_EXIT
    assert (dm.values["퇴실 시각"], dm.values["1회 휴식 제한"]) == ("15:03", "20")
    assert dm.values["날짜"] == "2026.12.16"
    assert dm.values["요일"] == "(수)"
    assert timedelta(minutes=20) == SCHEDULE.break_limit
