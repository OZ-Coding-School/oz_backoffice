"""수강생 Discord DM 문구·값 (decisions T58 ⑦⑧·T60·T62, 계획 AT-13c-2a)."""

import dataclasses
import uuid
from datetime import date, datetime, timedelta

import pytest

from app.contexts.attendance.domain.correction import (
    Correction,
    CorrectionRequest,
    CorrectionStatus,
    request_label,
)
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
    PREDICTED,
    PREDICTED_KEY,
    RELEASED_KEY,
    TEMPLATES,
    BuiltDm,
    DmContext,
    DmTrigger,
    build,
    evidence,
    exit_result,
    history_triggers,
    no_entry_trigger,
    released_notice,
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
        (CheckStatus.DONE, CheckResult.CORRECTION_REQUESTED, False, None, "출결 정정 완료"),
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


# ---------------------------------------------------------------- 처리 결과 (T63)
NEXT_DAY = datetime(2026, 12, 17, 10, tzinfo=KST)  # 다음 날 처리


def checked(
    type: HistoryType, interval: IntervalRow | None = None, *, memo: str = "장애"
) -> HistoryRecord:
    base = record(
        type,
        kst(14, 20),
        interval,
        status=CheckStatus.DONE,
        result=CheckResult.NO_CORRECTION,
    )
    return dataclasses.replace(base, memo=memo)


def exit_row(*, counted: bool = True, seq: int | None = None) -> IntervalRow:
    return row(BreakKind.ZEP_EXIT, kst(14), kst(14, 30), minutes=30, counted=counted, seq=seq)


def test_break_treated_values() -> None:
    history = checked(HistoryType.EXIT_OVER_LIMIT, exit_row())
    camera = row(BreakKind.CAMERA_OFF, kst(10, 30), kst(11), minutes=30)
    context = ctx(
        DmKind.BREAK_TREATED, NEXT_DAY, history=history, intervals=[camera, history.interval]
    )
    dm = built(build(context))
    assert dm.template is DmTemplate.BREAK_TREATED
    assert (dm.values["날짜"], dm.values["요일"]) == ("2026.12.17", "(목)")  # 처리한 날
    assert dm.values["사유 발생일"] == "2026.12.16 (수)"
    assert (dm.values["퇴실 시각"], dm.values["재입실 시각"]) == ("14:00", "14:30")
    assert (dm.values["재입실 소요 시간"], dm.values["남은 휴식 시간"]) == ("30", "20")
    assert dm.predicted is None
    text = render(dm.template, {**dm.values, "이름": "김오즈"})
    assert "2026.12.16 (수) 14:00 ~ 14:30에 ZEP 퇴실" in text
    assert "{" not in text


@pytest.mark.parametrize(
    ("seq", "predicted"),
    [(1, None), (2, "외출")],
)
def test_break_warned_outing_line(seq: int, predicted: str | None) -> None:
    history = checked(HistoryType.EXIT_OVER_LIMIT, exit_row(seq=seq))
    dm = built(build(ctx(DmKind.BREAK_WARNED, NEXT_DAY, history=history)))
    assert dm.template is DmTemplate.BREAK_WARNED
    assert dm.values["이번달 경고 횟수 합계"] == str(seq)
    assert dm.predicted == predicted
    text = render(dm.template, {**dm.values, "이름": "김오즈"})
    assert ("2026.12.16 (수) 출석이 외출로 처리될 예정입니다." in text) is (seq == 2)
    assert "{" not in text


@pytest.mark.parametrize(
    ("kind", "interval", "reason"),
    [
        (DmKind.BREAK_TREATED, exit_row(counted=False), "treatment_changed"),
        (DmKind.BREAK_TREATED, exit_row(seq=1), "treatment_changed"),
        (DmKind.BREAK_WARNED, exit_row(), "treatment_changed"),
        (DmKind.WARNING_CANCELED, exit_row(seq=1), "warning_restored"),
        (DmKind.BREAK_TREATED, None, "break_missing"),
    ],
)
def test_result_changed_before_sending_is_canceled(
    kind: DmKind, interval: IntervalRow | None, reason: str
) -> None:
    history = checked(HistoryType.EXIT_OVER_LIMIT, interval)
    assert build(ctx(kind, NEXT_DAY, history=history)) == reason


def test_warning_canceled_values_and_released_notice() -> None:
    camera = row(BreakKind.CAMERA_OFF, kst(10, 30), kst(11), minutes=30)
    history = checked(HistoryType.BREAK_OVER_LIMIT, camera, memo="네트워크 장애")
    notice = released_notice([exit_row(seq=1)])
    context = ctx(
        DmKind.WARNING_CANCELED,
        NEXT_DAY,
        history=history,
        month_warnings=1,
        preset={RELEASED_KEY: notice},
    )
    dm = built(build(context))
    assert dm.template is DmTemplate.WARNING_CANCELED
    assert (dm.values["휴식 시작 시각"], dm.values["휴식 종료 시각"]) == ("10:30", "11:00")
    assert (dm.values["사유"], dm.values["이번달 경고 횟수 합계"]) == ("네트워크 장애", "1")
    text = render(dm.template, {**dm.values, "이름": "김오즈"})
    assert "- 12.16 (수) 14:00 ~ 14:30 (30분)\n\n해당사항과" in text
    assert "{" not in text

    plain = built(build(ctx(DmKind.WARNING_CANCELED, NEXT_DAY, history=history)))
    assert "외출 처리 예정이 취소" not in render(plain.template, plain.values)
    assert released_notice([]) == ""


def test_no_correction_values() -> None:
    history = checked(HistoryType.ZEP_LATE_ENTRY, memo="QR 오류")
    context = ctx(DmKind.NO_CORRECTION, NEXT_DAY, history=history, preset={PREDICTED_KEY: "지각"})
    dm = built(build(context))
    assert dm.template is DmTemplate.NO_CORRECTION
    text = render(dm.template, {**dm.values, "이름": "김오즈"})
    assert "2026.12.16 (수) ZEP 입실 지연(14:20) 건을" in text
    assert "앞서 안내드린 지각 처리 예정은 적용되지 않습니다." in text
    assert "- 검토 사유: QR 오류" in text

    pending = record(HistoryType.ZEP_LATE_ENTRY, kst(10, 30), status=CheckStatus.PENDING)
    assert build(ctx(DmKind.NO_CORRECTION, NEXT_DAY, history=pending)) == "result_changed"


@pytest.mark.parametrize(
    ("template", "predicted"),
    [
        (DmTemplate.LATE_ENTRY, "지각"),
        (DmTemplate.BREAK_OVER_FIRST, None),
        (DmTemplate.BREAK_OVER_REPEAT, "외출"),
        (DmTemplate.EARLY_ABSENT, "결석"),
        (DmTemplate.MID_EXIT, None),
    ],
)
def test_predicted_by_template(template: DmTemplate, predicted: str | None) -> None:
    assert PREDICTED.get(template) == predicted


def test_check_trigger_keys() -> None:
    history = uuid.uuid4()
    first = DmTrigger(DmKind.BREAK_TREATED, kst(15), history_id=history)
    again = DmTrigger(DmKind.BREAK_TREATED, kst(16), history_id=history)
    assert first.delivery_id != again.delivery_id  # 다시 고를 때마다
    once = DmTrigger(DmKind.NO_CORRECTION, kst(15), history_id=history)
    assert once.key == DmTrigger(DmKind.NO_CORRECTION, kst(16), history_id=history).key
    assert once.key != str(history)  # 즉시 DM과 겹치지 않음


# ---------------------------------------------------------------- 출결 정정 (AT-13c-2b-2)
NEXT = datetime(2026, 12, 17, 10, 0, tzinfo=KST)


def correction(
    *histories: HistoryRecord, status: CorrectionStatus = CorrectionStatus.PENDING
) -> Correction:
    return Correction(
        id=uuid.uuid4(),
        cohort_id=COHORT,
        student_id=STUDENT,
        attend_date=DAY,
        request=CorrectionRequest(code="04", entry_minute=None, exit_minute=None, reason="장애"),
        memo=None,
        status=status,
        requested_by=uuid.uuid4(),
        requested_at=NEXT,
        history_ids=tuple(h.id for h in histories),
    )


@pytest.mark.parametrize(
    ("entry", "exit_", "label"),
    [
        (None, None, "지각"),
        (615, None, "지각 (입실 10:15)"),
        (615, 1130, "지각 (입실 10:15 · 퇴실 18:50)"),
        (None, 1130, "지각 (퇴실 18:50)"),
    ],
)
def test_request_label(entry: int | None, exit_: int | None, label: str) -> None:
    assert request_label(CorrectionRequest("03", entry, exit_, "사유")) == label


def _deadline() -> str:
    return SCHEDULE.checkout_deadline.astimezone(KST).strftime("%H:%M")


CAMERA = row(BreakKind.CAMERA_OFF, kst(14), kst(14, 40), minutes=40)
BACK = row(BreakKind.ZEP_EXIT, kst(14), kst(14, 40), minutes=40)
GONE = row(BreakKind.ZEP_EXIT, kst(16), kst(18, 50), minutes=170, returned=False)


@pytest.mark.parametrize(
    ("history", "line"),
    [
        (record(HistoryType.ZEP_LATE_ENTRY, kst(10, 30)), "- ZEP 입실 후 카메라를 켠 시각: 10:30"),
        (
            record(HistoryType.BREAK_OVER_LIMIT, kst(14, 21), CAMERA),
            "- 휴식 소요 시간: 14:00 ~ 14:40, 40분\n- 이번 달 경고 누적: 0회",
        ),
        (record(HistoryType.DAILY_BREAK_EXCEEDED, kst(14, 30), CAMERA), "- 오늘 휴식 합계: 40분 ("),
        (record(HistoryType.LOW_PARTICIPATION, kst(15)), "- 미참여 시간: 40분 (소정 훈련 시간 "),
        (
            record(HistoryType.EXIT_OVER_LIMIT, kst(14, 21), BACK),
            "- ZEP 퇴실 ~ 재입실: 14:00 ~ 14:40, 40분",
        ),
        (
            record(HistoryType.EXIT_OVER_LIMIT, kst(16, 21), GONE),
            "- ZEP 퇴실 ~ 재입실: 16:00 ~ 미복귀, 170분",
        ),
        (record(HistoryType.EARLY_EXIT, kst(18, 50), GONE), "- ZEP 조기 퇴실 시각: 16:00"),
        (
            record(HistoryType.LATE_CHECKOUT, kst(20, 10)),
            "- HRD-Net 퇴실 QR 시각: 20:10 (퇴실 마감 {deadline})",
        ),
        (
            record(HistoryType.NO_CHECKOUT, kst(19, 50)),
            "- HRD-Net 퇴실 QR: 퇴실 마감({deadline})까지 기록 없음",
        ),
        (
            record(HistoryType.NO_PARTICIPATION, kst(18, 50)),
            "- 정규 일정 중 ZEP 입실 + 카메라 ON 기록 없음",
        ),
    ],
)
def test_correction_lines_by_type(history: HistoryRecord, line: str) -> None:
    dm = built(
        build(
            ctx(
                DmKind.CORRECTION_CREATED,
                NEXT,
                intervals=[CAMERA],
                correction=correction(history),
                evidence=[history],
                preset={"요청 출결": "외출"},
            )
        )
    )
    assert dm.template is DmTemplate.CORRECTION_CREATED
    assert dm.predicted is None
    assert line.replace("{deadline}", _deadline()) in dm.values["유형별 줄"]
    assert dm.values["유형별 규정 각주"].startswith("-# - ")
    text = render(dm.template, {**dm.values, "이름": "김오즈"})
    assert "{" not in text
    assert text.startswith("## [오즈코딩스쿨 2026.12.17 (목) 출결 정정 처리 알림]")


def test_correction_same_note_once_and_names_in_time_order() -> None:
    early = record(HistoryType.EARLY_EXIT, kst(18, 50), GONE)
    no_part = record(HistoryType.LOW_PARTICIPATION, kst(15))
    dm = built(
        build(
            ctx(
                DmKind.CORRECTION_CREATED,
                NEXT,
                correction=correction(early, no_part),
                evidence=[early, no_part],
            )
        )
    )
    assert dm.values["이력 이름"] == "훈련 참여 시간 절반 미만, 조기 퇴실"
    notes = dm.values["유형별 규정 각주"].splitlines()
    assert len(notes) == len(set(notes)) == 2  # 참여 시간 각주는 한 번


def test_correction_without_evidence_or_record() -> None:
    assert build(ctx(DmKind.CORRECTION_CREATED, NEXT)) == "correction_missing"
    assert build(ctx(DmKind.CORRECTION_CREATED, NEXT, correction=correction())) == (
        "history_missing"
    )


def test_correction_trigger_keys() -> None:
    cid = uuid.uuid4()
    created = DmTrigger(DmKind.CORRECTION_CREATED, NEXT, correction_id=cid)
    assert (
        created.key
        == DmTrigger(DmKind.CORRECTION_CREATED, NEXT + timedelta(hours=1), correction_id=cid).key
    )  # 만들 때 한 번
    changed = DmTrigger(DmKind.CORRECTION_CHANGED, NEXT, correction_id=cid)
    again = DmTrigger(DmKind.CORRECTION_CHANGED, NEXT + timedelta(hours=1), correction_id=cid)
    assert changed.delivery_id != again.delivery_id  # 바꿀 때마다
    assert created.delivery_id != changed.delivery_id
