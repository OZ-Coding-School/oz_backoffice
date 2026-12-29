"""알림·DM 종류별 예시 문구와 시험 메시지 (decisions T91). 순수 함수만 둔다.

- 실제 발송 코드(`notices.render_dm`, `alerts.render`, `summaries.render_*`)에
  예시 값을 넣어 만든다.
  그래서 문구를 고치면 미리보기도 따라 바뀐다.
- 예시 값은 기수 설정(수업 시각·1회 휴식 제한)으로 계산한다. 수강생 이름은 '김오즈' 등 예시 이름.
- 시험 메시지(T91 ③): 제목 앞에 `[테스트]`, 태그 없음, [제재 없음]·[경고 처리]는 모양만 있고
  처리하지 않는 action_id로 바꾼다, 링크는 그 기수의 출결 실시간 현황.
- 휴가 알림(V16): `vacation_notices`의 발송 문구에 예시 값(오늘 다음 평일 이틀, 사유 등)을 넣는다.
  링크는 그 기수의 휴가 신청 화면.
"""

import copy
import uuid
from collections.abc import Sequence
from datetime import date, datetime, timedelta
from typing import Any

from app.contexts.attendance.domain.alerts import (
    WARNING_ACTIONS,
    AlertContext,
    SlackMessage,
    render,
)
from app.contexts.attendance.domain.enums import (
    VACATION_DM_KINDS,
    VACATION_SLACK_KINDS,
    BreakKind,
    DmKind,
    HistoryType,
    SlackAlertKind,
    WarningDecision,
)
from app.contexts.attendance.domain.history_record import HistoryRecord
from app.contexts.attendance.domain.notices import NoticeValues, render_dm
from app.contexts.attendance.domain.schedule import DaySchedule
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.attendance.domain.state import IntervalRow, minutes
from app.contexts.attendance.domain.summaries import (
    AbsenceRow,
    EndSummaryData,
    OutingRow,
    PendingRow,
    SummaryStudent,
    render_end_summary,
    render_no_checkout_share,
)
from app.contexts.attendance.domain.vacation_notices import (
    RequestAlertValues,
    SlackDraft,
    approved_dm,
    cancel_alert,
    day_ranges,
    plain_ranges,
    refunded_dm,
    rejected_dm,
    request_alert,
    staff_canceled_dm,
)
from app.shared.time import KST

TEST_PREFIX = "[테스트] "
TEST_ACTION_PREFIX = "attendance_test_noop"  # 처리하지 않는 버튼 (인터랙션 수신이 무시한다)
SAMPLE_NAMES = ("김오즈", "이오즈", "박오즈")
_SAMPLE_ID = uuid.UUID(int=0)
_BREAK_AT = (14, 10)  # 예시 휴식 시작 14:10
SAMPLE_VACATION_REASON = "병원 진료"
SAMPLE_REJECT_REASON = "증빙 서류가 없습니다"
SAMPLE_CANCEL_REASON = "수업 일정이 바뀌었습니다"


def live_status_url(frontend: str, cohort_id: uuid.UUID) -> str:
    """그 기수의 출결 실시간 현황 (FA-3)."""
    return f"{frontend}/admin/attendance/status?cohort={cohort_id}"


def vacations_url(frontend: str, cohort_id: uuid.UUID) -> str:
    """그 기수의 휴가 신청 화면 (FV-2)."""
    return f"{frontend}/admin/attendance/vacations?cohort={cohort_id}"


def sample_link(frontend: str, cohort_id: uuid.UUID, kind: SlackAlertKind) -> str:
    """예시 메시지 링크: 휴가 알림은 휴가 신청 화면, 그 밖은 출결 실시간 현황."""
    if kind in VACATION_SLACK_KINDS:
        return vacations_url(frontend, cohort_id)
    return live_status_url(frontend, cohort_id)


def sample_vacation_days(day: date) -> list[date]:
    """예시 휴가 날: `day` 다음 평일 이틀."""
    days: list[date] = []
    current = day
    while len(days) < 2:
        current += timedelta(days=1)
        if current.weekday() < 5:
            days.append(current)
    return days


def sample_values(
    kind: DmKind | SlackAlertKind, settings: AttendanceSettings, day: date
) -> NoticeValues:
    """종류에 맞는 예시 값 (정시 입실 기준 1일 휴식 제한)."""
    schedule = DaySchedule.of(settings, day)
    limit = minutes(schedule.break_limit)
    daily = minutes(schedule.daily_break_allowance(None))
    half = minutes(schedule.training_time / 2)
    start = datetime(day.year, day.month, day.day, *_BREAK_AT, tzinfo=KST)
    base: dict[str, Any] = {
        "day": day,
        "at": schedule.entry_deadline,
        "entry_deadline": schedule.entry_deadline,
        "break_limit": limit,
        "daily_limit": daily,
        "half_training": half,
    }
    over = limit + 5
    match kind:
        case DmKind.QR_MISSING:
            base["at"] = schedule.entry_deadline - timedelta(minutes=5)
        case DmKind.BREAK_OVER_LIMIT | SlackAlertKind.BREAK_OVER_LIMIT:
            base |= {
                "at": start + timedelta(minutes=limit + 1),
                "break_start": start,
                "break_minutes": limit + 1,
                "total_break": limit + 1,
            }
        case DmKind.WARNING_CONFIRMED | DmKind.OUTING_TARGET:
            base |= {
                "break_start": start,
                "break_minutes": over,
                "total_break": over,
                "monthly_warnings": 2 if kind is DmKind.OUTING_TARGET else 1,
            }
        case DmKind.DAILY_BREAK_OVER | SlackAlertKind.DAILY_BREAK_OVER:
            base |= {"at": start + timedelta(minutes=20), "break_start": start}
            base |= {"break_minutes": 20, "total_break": daily + 1, "overflow": 1}
            base["non_participation"] = 1
        case DmKind.BREAK_REMAINING:
            base |= {
                "at": start + timedelta(minutes=15),
                "break_start": start,
                "break_end": start + timedelta(minutes=15),
                "break_minutes": 15,
                "total_break": min(daily, 35),
            }
        case DmKind.BREAK_OVERUSE | SlackAlertKind.NON_PARTICIPATION:
            base |= {
                "at": start + timedelta(minutes=25),
                "break_start": start,
                "break_end": start + timedelta(minutes=25),
                "break_minutes": 25,
                "overflow": 10,
                "total_break": daily + 10,
                "non_participation": 10,
            }
        case DmKind.ABSENCE_TARGET | SlackAlertKind.ABSENCE_TARGET:
            base |= {"at": start, "non_participation": half + 1}
        case _:
            pass
    return NoticeValues(**base)


def sample_dm(kind: DmKind, settings: AttendanceSettings, day: date) -> str:
    """수강생 DM 예시 문구 (Discord 마크다운)."""
    if kind in VACATION_DM_KINDS:
        return _vacation_dm(kind, day)
    return render_dm(kind, SAMPLE_NAMES[0], sample_values(kind, settings, day))


def _vacation_dm(kind: DmKind, day: date) -> str:
    days = sample_vacation_days(day)
    name = SAMPLE_NAMES[0]
    match kind:
        case DmKind.VACATION_APPROVED:
            return approved_dm(name, day_ranges(days, days))
        case DmKind.VACATION_REJECTED:
            return rejected_dm(name, day_ranges(days, days), len(days), SAMPLE_REJECT_REASON)
        case DmKind.VACATION_STAFF_CANCELED:
            return staff_canceled_dm(
                name, day_ranges(days, days), len(days), SAMPLE_CANCEL_REASON, hrd=False
            )
        case _:
            return refunded_dm(name, plain_ranges(days, days), 0, len(days))


def sample_slack(
    kind: SlackAlertKind,
    settings: AttendanceSettings,
    *,
    day: date,
    cohort: str,
    tags: Sequence[str],
    link: str,
) -> SlackMessage:
    """운영진 Slack 예시 메시지. 링크(상세 보기·수강생 이름)는 모두 `link`로 간다."""
    if kind in VACATION_SLACK_KINDS:
        return _vacation_slack(kind, day=day, cohort=cohort, tags=tags, link=link)
    match kind:
        case SlackAlertKind.END_SUMMARY:
            return _end_summary(settings, day=day, cohort=cohort, tags=tags, link=link)
        case SlackAlertKind.NO_CHECKOUT_SHARE:
            students = [SummaryStudent(name=n, url=link) for n in SAMPLE_NAMES[:2]]
            return render_no_checkout_share(cohort=cohort, today=day, students=students, tags=tags)
        case _:
            values = sample_values(kind, settings, day)
            return render(
                AlertContext(
                    kind=kind,
                    history=_history(kind, settings.cohort_id, day, values),
                    values=values,
                    target=f"{cohort} {SAMPLE_NAMES[0]}",
                    tags=tags,
                    detail_url=link,
                )
            )


def _vacation_slack(
    kind: SlackAlertKind, *, day: date, cohort: str, tags: Sequence[str], link: str
) -> SlackMessage:
    days = sample_vacation_days(day)
    target = f"{cohort} {SAMPLE_NAMES[0]}"
    draft: SlackDraft
    if kind is SlackAlertKind.VACATION_REQUESTED:
        draft = request_alert(
            RequestAlertValues(
                target=target,
                days=day_ranges(days, days),
                reason=SAMPLE_VACATION_REASON,
                available=1,
                tags=tuple(tags),
                mention_names={},
                url=link,
            )
        )
    else:
        draft = cancel_alert(
            target=target,
            days=day_ranges(days, days),
            available=2,
            tags=tuple(tags),
            mention_names={},
            url=link,
        )
    return SlackMessage(text=draft.text, blocks=draft.blocks, color=draft.color)


def _history(
    kind: SlackAlertKind, cohort_id: uuid.UUID, day: date, values: NoticeValues
) -> HistoryRecord:
    interval = None
    if values.break_start is not None:
        interval = IntervalRow(
            id=_SAMPLE_ID,
            kind=BreakKind.CAMERA_OFF,
            started_at=values.break_start,
            start=None,
            minutes=values.break_minutes,
            warning_decision=(
                WarningDecision.PENDING if kind is SlackAlertKind.BREAK_OVER_LIMIT else None
            ),
        )
    history_type = (
        HistoryType(kind.value) if kind.value in HistoryType.__members__ else HistoryType.BREAK_END
    )
    return HistoryRecord(
        id=_SAMPLE_ID,
        cohort_id=cohort_id,
        student_id=_SAMPLE_ID,
        attend_date=day,
        type=history_type,
        occurred_at=values.at,
        interval=interval,
    )


def _end_summary(
    settings: AttendanceSettings, *, day: date, cohort: str, tags: Sequence[str], link: str
) -> SlackMessage:
    over = sample_values(SlackAlertKind.BREAK_OVER_LIMIT, settings, day)
    absent = sample_values(SlackAlertKind.ABSENCE_TARGET, settings, day)
    ids = [uuid.UUID(int=i + 1) for i in range(3)]
    data = EndSummaryData(
        outing=(OutingRow(student_id=ids[0], over_limit_count=1, monthly_warnings=2),),
        absence=(
            AbsenceRow(
                student_id=ids[1],
                total_break=absent.daily_limit + absent.non_participation,
                non_participation=absent.non_participation,
            ),
        ),
        pending=(
            PendingRow(
                student_id=ids[2],
                break_start=over.break_start or over.at,
                minutes=over.break_minutes + 4,
            ),
        ),
    )
    students = {i: SummaryStudent(name=n, url=link) for i, n in zip(ids, SAMPLE_NAMES, strict=True)}
    return render_end_summary(cohort=cohort, day=day, data=data, students=students, tags=tags)


def as_test(message: SlackMessage) -> SlackMessage:
    """시험 메시지: 제목 앞 `[테스트]`, 결정 버튼은 처리하지 않는 action_id·확인 창 없음."""
    blocks = copy.deepcopy(message.blocks)
    titled = False
    for block in blocks:
        if not titled and block.get("type") == "section":
            text = block["text"]["text"]
            at = text.find("*")
            if at >= 0:
                block["text"]["text"] = f"{text[: at + 1]}{TEST_PREFIX}{text[at + 1 :]}"
                titled = True
        if block.get("type") == "actions":
            for i, element in enumerate(block["elements"]):
                if element.get("action_id") in WARNING_ACTIONS:
                    element["action_id"] = f"{TEST_ACTION_PREFIX}_{i}"
                    element["value"] = "test"
                    element.pop("confirm", None)
            block.pop("block_id", None)
    return SlackMessage(text=TEST_PREFIX + message.text, blocks=blocks, color=message.color)
