"""출결 자동 알림·DM의 종류와 값, 수강생 DM 문구 (재설계 문서 7·8·15~18번, decisions T85~T87).

순수 함수만 둔다. 문구의 기준은 `docs/출결 관리 시스템 재설계.md`다.

- 알림·DM은 히스토리 하나에 종류 하나씩 붙는다. 예외로 1회 초과를 [경고 처리]하면 그 히스토리에
  경고 부여 확정 DM(R-3b, T88)과, 그달 2번째 이상 경고면 외출 처리 예정 DM이 더 붙는다(T94 ④).
  휴식 종료는 휴식 행에 따라 갈린다(복귀·수업 종료로 닫힌 휴식만, 감시 제외로 닫힌 휴식은 없음,
  T86 ③).
- 입실 점검 DM(QR 미스캔·ZEP 미입실·카메라 OFF)은 히스토리 없이 수강생·날짜로 보낸다(T94 ③).
- 값은 히스토리가 생긴 때 기준이다. 휴식 누계·불참 누계는 그날 휴식 행으로 다시 센다
  (휴식마다 분 올림, 불참 = 누계 − 1일 제한, T84 ⑤).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime

from app.contexts.attendance.domain.enums import (
    BreakEndReason,
    DmKind,
    HistoryType,
    SlackAlertKind,
)
from app.contexts.attendance.domain.history_record import HistoryRecord
from app.contexts.attendance.domain.schedule import DaySchedule
from app.contexts.attendance.domain.state import IntervalRow, minutes
from app.shared.time import KST

SLACK_ALERT_LABELS: dict[str, str] = {
    SlackAlertKind.BREAK_OVER_LIMIT: "1회 휴식 제한 초과",
    SlackAlertKind.DAILY_BREAK_OVER: "1일 휴식 제한 초과",
    SlackAlertKind.NON_PARTICIPATION: "훈련 불참 발생",
    SlackAlertKind.ABSENCE_TARGET: "결석 처리 대상",
    SlackAlertKind.END_SUMMARY: "종료 요약",
    SlackAlertKind.NO_CHECKOUT_SHARE: "미퇴실 공유",
    SlackAlertKind.VACATION_REQUESTED: "휴가 신청",
    SlackAlertKind.VACATION_CANCELED: "휴가 취소",
}
DM_LABELS: dict[str, str] = {
    DmKind.QR_MISSING: "QR 미스캔",
    DmKind.ZEP_ABSENT: "ZEP 미입실",
    DmKind.CAMERA_OFF: "카메라 OFF",
    DmKind.BREAK_OVER_LIMIT: "1회 휴식 초과",
    DmKind.DAILY_BREAK_OVER: "1일 휴식 초과",
    DmKind.BREAK_REMAINING: "잔여 휴식시간 안내",
    DmKind.BREAK_OVERUSE: "휴식 초과 사용 안내",
    DmKind.ABSENCE_TARGET: "결석 처리 예정",
    DmKind.WARNING_CONFIRMED: "경고 부여 확정",
    DmKind.OUTING_TARGET: "외출 처리 예정",
    DmKind.NO_CHECKOUT: "미퇴실 자동 결석 안내",
    DmKind.VACATION_APPROVED: "휴가 승인",
    DmKind.VACATION_REJECTED: "휴가 반려",
    DmKind.VACATION_STAFF_CANCELED: "운영진 휴가 취소",
    DmKind.VACATION_REFUNDED: "휴가 취소 처리 완료",
}

# 히스토리 유형이 곧 종류인 것 (이름이 같다)
SLACK_ALERT_TYPES = frozenset(
    {HistoryType.BREAK_OVER_LIMIT, HistoryType.DAILY_BREAK_OVER, HistoryType.ABSENCE_TARGET}
)
DM_TYPES = frozenset(
    {HistoryType.BREAK_OVER_LIMIT, HistoryType.DAILY_BREAK_OVER, HistoryType.ABSENCE_TARGET}
)
# 히스토리 없이 수강생·날짜로 보내는 입실 점검 DM (T94 ③)
ENTRY_CHECK_DMS = frozenset({DmKind.QR_MISSING, DmKind.ZEP_ABSENT, DmKind.CAMERA_OFF})
# 1회 초과 히스토리에 붙는 DM: [경고 처리]하면 경고 부여 확정 (T88), 그 경고가 그달 2번째
# 이상이면 외출 처리 예정 (그날 처음 한 번, T94 ④)
WARNING_NOTICE_TYPE = HistoryType.BREAK_OVER_LIMIT
WARNING_DMS = frozenset({DmKind.WARNING_CONFIRMED, DmKind.OUTING_TARGET})
# 월 경고 수를 문구에 쓰는 DM
WARNING_COUNTED_DMS = frozenset({DmKind.WARNING_CONFIRMED, DmKind.OUTING_TARGET})
# 휴식 종료 알림·DM을 보내는 끝난 이유 (T86 ③)
NOTICE_END_REASONS = frozenset({BreakEndReason.RETURNED, BreakEndReason.CLASS_END})
# 조교 + 과정 운영 매니저를 태그하는 알림 (행정 처리가 필요한 알림, T86 ②)
MANAGER_TAGGED = frozenset({SlackAlertKind.ABSENCE_TARGET})

WEEKDAYS = "월화수목금토일"


def _ended_break(history: HistoryRecord) -> IntervalRow | None:
    interval = history.interval
    if history.type is not HistoryType.BREAK_END or interval is None:
        return None
    return interval if interval.end_reason in NOTICE_END_REASONS else None


def slack_alert_kind(history: HistoryRecord) -> SlackAlertKind | None:
    """이 히스토리의 운영진 Slack 알림 종류 (없으면 None). 발송 큐 SQL과 같은 규칙."""
    if history.type in SLACK_ALERT_TYPES:
        return SlackAlertKind(history.type.value)
    ended = _ended_break(history)
    if ended is not None and ended.overflow_minutes > 0:
        return SlackAlertKind.NON_PARTICIPATION
    return None


def dm_kind(history: HistoryRecord) -> DmKind | None:
    """이 히스토리의 수강생 DM 종류 (없으면 None). 발송 큐 SQL과 같은 규칙."""
    if history.type in DM_TYPES:
        return DmKind(history.type.value)
    ended = _ended_break(history)
    if ended is None:
        return None
    return DmKind.BREAK_OVERUSE if ended.overflow_minutes > 0 else DmKind.BREAK_REMAINING


# ---------------------------------------------------------------- 값
@dataclass(frozen=True, slots=True)
class NoticeValues:
    """문구에 넣는 값 (히스토리가 생긴 때 기준)."""

    day: date
    at: datetime  # 일이 생긴 시각
    entry_deadline: datetime  # 정상 입실 마감 (시작 + 10분)
    break_limit: int  # 1회 휴식 제한(분)
    daily_limit: int  # 1일 휴식 제한(분)
    half_training: int  # 일일 소정 훈련 시간의 절반(분)
    break_start: datetime | None = None
    break_end: datetime | None = None
    break_minutes: int = 0  # 이 휴식의 분 (그때까지)
    overflow: int = 0  # 이 휴식 중 훈련 불참으로 본 분
    total_break: int = 0  # 그날 휴식 누계 (그때까지)
    non_participation: int = 0  # 그날 훈련 불참 누계 (그때까지)
    monthly_warnings: int = 0  # 그달 경고 처리 수

    @property
    def remaining(self) -> int:
        """남은 휴식 시간(분)."""
        return max(0, self.daily_limit - self.total_break)

    @property
    def already_over(self) -> bool:
        """이 휴식 전에 이미 1일 제한을 다 썼음 (휴식 전체가 불참)."""
        return self.overflow >= self.break_minutes > 0


def day_values(
    schedule: DaySchedule, *, at: datetime, daily_limit: int, monthly_warnings: int = 0
) -> NoticeValues:
    """휴식과 상관없는 값 (입실 점검 DM 등)."""
    return NoticeValues(
        day=schedule.day,
        at=at,
        entry_deadline=schedule.entry_deadline,
        break_limit=minutes(schedule.break_limit),
        daily_limit=daily_limit,
        half_training=minutes(schedule.training_time / 2),
        monthly_warnings=monthly_warnings,
    )


def notice_values(
    history: HistoryRecord,
    schedule: DaySchedule,
    *,
    daily_limit: int,
    intervals: Sequence[IntervalRow],
    monthly_warnings: int = 0,
) -> NoticeValues:
    """`intervals`는 그날 수강생의 휴식 행 전부 (근거 휴식 포함)."""
    base = day_values(
        schedule,
        at=history.occurred_at,
        daily_limit=daily_limit,
        monthly_warnings=monthly_warnings,
    )
    current = history.interval
    if current is None:
        return base
    earlier = sum(r.minutes for r in intervals if r.started_at < current.started_at)
    if history.type is HistoryType.BREAK_END:
        used, overflow, end = current.minutes, current.overflow_minutes, current.ended_at
    else:  # 진행 중에 생긴 히스토리: 그 시각까지 센다
        used = minutes(schedule.counted(current.started_at, history.occurred_at))
        overflow = max(0, earlier + used - daily_limit) - max(0, earlier - daily_limit)
        end = None
    total = earlier + used
    return NoticeValues(
        day=base.day,
        at=base.at,
        entry_deadline=base.entry_deadline,
        break_limit=base.break_limit,
        daily_limit=daily_limit,
        half_training=base.half_training,
        break_start=current.started_at,
        break_end=end,
        break_minutes=used,
        overflow=overflow,
        total_break=total,
        non_participation=max(0, total - daily_limit),
        monthly_warnings=monthly_warnings,
    )


# ---------------------------------------------------------------- 수강생 DM 문구
def hm(value: datetime | None) -> str:
    return f"{value.astimezone(KST):%H:%M}" if value is not None else ""


def day_label(day: date) -> str:
    """'2026.12.22(화)'."""
    return f"{day:%Y.%m.%d}({WEEKDAYS[day.weekday()]})"


_ENTRY_NOTES = (
    "-# - 출석 관리 규정에 따라 HRD-Net 입실 QR 스캔 이후 ZEP 접속 후 카메라를 켠 상태가 "
    "확인되어야만 정상 훈련 참석으로 인정합니다.",
    "-# - 개인 사정으로 접속이 불가능한 상황이라면 운영진에게 사전에 공유해주세요.",
    "-# - 네트워크 장애, 장비 결함 등의 이슈로 부득이하게 ZEP 접속 또는 카메라를 켜기 어려운 "
    "상황이라면 운영진에게 즉시 상황을 공유해주세요.",
)
_NOTE_BREAK = (
    "-# - 출석 관리 규정에 따라 입실 이후 ZEP에서 중도 퇴실해 있거나 카메라가 꺼져 있는 시간은 "
    "휴식시간으로 판별합니다."
)
_NOTE_COUNT = (
    "-# - 휴식 시간 집계는 점심시간과 정규 일정 내에서만 이루어지며, "
    "`카메라가 다시 켜진 시각 - 카메라가 꺼진 시각` 또는 "
    "`ZEP 재입실 시각 - ZEP 중도 퇴실 시각`으로 분 단위 올림으로 계산합니다."
)
_NOTE_ABSENT = (
    "-# - 출석 관리 규정에 따라 훈련 불참 시간이 일일 소정 훈련 시간의 절반 이상이 되면 "
    "100분의 50미만 출석으로 결석 처리됩니다."
)
_NOTE_LEAVE = (
    "-# - 개인 사정으로 자리를 오래 비워야 할 경우 운영진에게 사전 공유 후 HRD-Net 앱에서 "
    "외출로 처리해주시기 바랍니다."
)


def _note_once(v: NoticeValues) -> str:
    return (
        f"-# - 출석 관리 규정에 따라 1회 휴식 시간이 1회 휴식 제한 기준({v.break_limit}분)을 "
        "초과하는 경우 경고 1회 처리되며, 월단위로 경고 2회 누적 시 운영진 직권으로 "
        "외출처리될 수 있습니다."
    )


def _note_daily(v: NoticeValues) -> str:
    return (
        f"-# - 출석 관리 규정에 따라 1일 휴식 시간 합계가 일일 휴식 제한 기준({v.daily_limit}분)을 "
        "초과하는 경우에도 운영진 직권으로 외출처리될 수 있습니다."
    )


def _note_overflow(v: NoticeValues) -> str:
    return (
        f"-# - 출석 관리 규정에 따라 1일 휴식 제한 기준({v.daily_limit}분)을 초과한 휴식 시간은 "
        "훈련 불참 시간으로 간주됩니다."
    )


def _dm(title: str, v: NoticeValues, body: Sequence[str], notes: Sequence[str]) -> str:
    head = f"## [오즈코딩스쿨 {day_label(v.day)} {title}]"
    return "\n".join([head, "", *body, "", *notes])


def _qr_missing(name: str, v: NoticeValues) -> str:
    body = [
        f"{name} 님, 곧 금일 정상 입실 마감 시각({hm(v.entry_deadline)})이 됩니다.",
        "현재 HRD-Net 앱에서 입실 QR을 스캔하지 않은 상태로 확인되고 있습니다.",
        "이 메시지를 확인하시는대로 입실 QR 스캔 후 ZEP에 접속해 카메라를 켜고 "
        "수강준비를 완료해주세요.",
        "",
        "개인 사정으로 수업에 참여하기 어려운 경우 운영진을 통해 상황을 공유한 후 지각, "
        "결석 처리해주세요.",
        "HRD-Net 앱 접속 장애로 입실 QR을 스캔하기 어려운 경우 운영진을 통해 출결 정정 "
        "도움받으실 수 있습니다.",
    ]
    return _dm("출결 안내", v, body, _ENTRY_NOTES)


def _zep_absent(name: str, v: NoticeValues) -> str:
    body = [
        f"{name} 님, 정규 일정 시작 시간이 지났음에도 ZEP 미입실 상태로 확인되고 있습니다.",
        "이 메시지를 확인하시는대로 ZEP에 접속해 카메라를 켜고 수업에 참여해주세요.",
    ]
    return _dm("출결 안내", v, body, _ENTRY_NOTES)


def _camera_off(name: str, v: NoticeValues) -> str:
    body = [
        f"{name} 님, 현재 ZEP에는 접속하셨지만 정규 일정 시작 시간이 지났음에도 카메라가 꺼진 "
        "상태로 확인됩니다.",
        "이 메시지를 확인하시는대로 ZEP 카메라를 켜고 수업에 참여해주세요.",
        "",
        "장비 결함(카메라 고장)으로 ZEP 카메라를 켜기 어려운 경우 운영진을 통해 상황을 공유하고 "
        "도움받으세요.",
    ]
    return _dm("출결 안내", v, body, _ENTRY_NOTES)


def _break_over_limit(name: str, v: NoticeValues) -> str:
    body = [
        f"{name} 님, 금일 {hm(v.break_start)}에 휴식 후 {hm(v.at)}까지 {v.break_minutes}분이 지나 "
        f"휴식 제한 기준({v.break_limit}분)을 초과한 것으로 확인되었습니다.",
        "메시지 확인 즉시 자리로 복귀하시어 ZEP 접속 후 카메라를 켠 상태로 일정에 참여해주세요.",
        "운영진 사전 공유 없이 무단으로 휴식 제한 기준을 초과하는 경우 1회 경고를 부여할 수 "
        "있으며, 월 2회 누적 시 운영진 직권으로 외출 처리가능합니다.",
    ]
    notes = (_NOTE_BREAK, _note_once(v), _note_daily(v), _NOTE_LEAVE)
    return _dm("1회 휴식 제한 초과 안내", v, body, notes)


def _daily_break_over(name: str, v: NoticeValues) -> str:
    body = [
        f"{name} 님, 금일 정규 일정 시작 이후 현재({hm(v.at)})까지 총 {v.total_break}분 휴식 시간 "
        f"사용으로 1일 휴식 제한 기준({v.daily_limit}분)을 초과한 것으로 확인되었습니다.",
        "현 시간을 기준으로 초과 사용한 휴식 시간은 훈련 불참 시간으로 간주됩니다.",
        "메시지 확인 즉시 자리로 복귀하시어 ZEP 접속 후 카메라를 켠 상태로 일정에 참여해주세요.",
    ]
    notes = (_NOTE_BREAK, _note_daily(v), _note_overflow(v), _NOTE_ABSENT, _NOTE_LEAVE)
    return _dm("1일 휴식 제한 초과 안내", v, body, notes)


def _break_remaining(name: str, v: NoticeValues) -> str:
    body = [
        f"{name} 님, 금일 {hm(v.break_start)} ~ {hm(v.break_end)} 휴식으로 {v.break_minutes}분이 "
        f"차감되어 금일 남은 휴식 시간이 {v.remaining}분 남았습니다.",
    ]
    notes = (_NOTE_BREAK, _NOTE_COUNT, _note_once(v), _note_daily(v), _NOTE_LEAVE)
    return _dm("잔여 휴식시간 안내", v, body, notes)


def _break_overuse(name: str, v: NoticeValues) -> str:
    span = f"{hm(v.break_start)} ~ {hm(v.break_end)}"
    if v.already_over:
        first = [
            f"{name} 님, 금일 {span} 휴식 시간({v.break_minutes}분)은 1일 휴식 시간 제한 초과 "
            "사용으로 출석 관리 규정에 따라 훈련 불참 시간으로 처리됩니다.",
            f"금일 총 훈련 불참 시간은 {v.non_participation}분 입니다.",
        ]
    else:
        first = [
            f"{name} 님, 금일 {span}({v.break_minutes}분) 휴식 시간 중 1일 휴식 제한 "
            f"초과분({v.overflow}분)은 출석 관리 규정에 따라 훈련 불참 시간으로 처리됩니다.",
            f"금일 잔여 휴식 시간은 0분이며, 총 훈련 불참 시간은 {v.non_participation}분 입니다.",
        ]
    body = [
        *first,
        f"훈련 불참 시간이 일일 소정 훈련 시간의 절반({v.half_training}분)을 초과하는 경우 "
        "100분의 50미만 출석으로 운영진 직권으로 결석처리 될 수 있습니다.",
    ]
    notes = (
        _NOTE_BREAK,
        _NOTE_COUNT,
        _note_daily(v),
        _note_overflow(v),
        _NOTE_ABSENT,
        _NOTE_LEAVE,
    )
    return _dm("휴식 초과 사용 안내", v, body, notes)


def _absence_target(name: str, v: NoticeValues) -> str:
    body = [
        f"{name} 님, 금일 훈련 불참 시간이 {v.non_participation}분 누적되어 일일 소정 훈련 시간의 "
        "절반을 초과하였습니다.",
        "출석 관리 규정에 따라 운영진 직권으로 금일 출결은 결석(100분의 50미만 출석)으로 처리될 "
        "예정입니다.",
        "해당 사항과 관련하여 상담이 필요하신 경우 운영진에게 면담 요청해주세요.",
    ]
    notes = (
        _NOTE_BREAK,
        _NOTE_COUNT,
        _note_daily(v),
        _note_overflow(v),
        _NOTE_ABSENT,
        _NOTE_LEAVE,
    )
    return _dm("훈련 불참 누적으로 인한 결석처리 예정 안내", v, body, notes)


def _warning_confirmed(name: str, v: NoticeValues) -> str:
    body = [
        f"{name} 님, 금일 {hm(v.break_start)}에 휴식 시작 후 미복귀 상태로 {v.break_minutes}분이 "
        "지난 건에 대하여 운영진 검토 후 조치가 확정되어 안내드립니다.",
        "",
        "- 조치: 출결 경고 1회부여",
        f"- 사유: 운영진에게 사전 공유 없이 휴식 제한 기준({v.break_limit}분)을 초과한 것으로 "
        "확인됨.",
        f"- 이번달 경고 누적 횟수: {v.monthly_warnings}회",
        "",
        "출결 경고가 추가 누적되어 이번달 출결 경고 누적 횟수가 2회 이상 누적되는 경우 출결 관리 "
        "규정에 따라 운영진 직권으로 경고 누적건에 대하여 외출 처리가 가능하니 주의부탁드립니다.",
        "해당 조치와 관련하여 이의 제기 혹은 상담이 필요하신 경우 운영진에게 요청부탁드립니다.",
    ]
    notes = (_NOTE_BREAK, _note_once(v), _note_daily(v), _NOTE_LEAVE)
    return _dm("출결 경고 부여 확정 안내", v, body, notes)


def _outing_target(name: str, v: NoticeValues) -> str:
    body = [
        f"{name} 님, 금일 출결 경고 1회 추가 누적으로 월 경고 횟수가 {v.monthly_warnings}회 "
        "누적되어 금일 출결 규정 위반사항(휴식 제한 초과)에 대해서 외출로 출결 정정 처리 "
        "예정임을 미리 전달드립니다.",
        "해당 조치와 관련하여 이의 제기 혹은 상담이 필요하신 경우 운영진에게 요청부탁드립니다.",
    ]
    notes = (_NOTE_BREAK, _note_once(v), _note_daily(v), _NOTE_LEAVE)
    return _dm("출결 정정 처리 예정 안내", v, body, notes)


def _no_checkout(name: str, v: NoticeValues) -> str:
    """미퇴실 날(`v.day`) 다음 감시일 09:00에 보낸다 (재설계 문서 21번, T89 ⑥)."""
    body = [
        f"{name} 님, {day_label(v.day)}에 HRD-Net 앱에서 퇴실 QR 스캔을 하지않아 HRD-Net "
        "출결행정시스템 규정상 자동으로 결석처리 되었습니다.",
        "해당 사항과 관련하여 도움이 필요하신 경우 운영진에게 면담 요청해주세요.",
    ]
    notes = (
        "-# - HRD-Net 앱 퇴실 QR을 스캔하지 않은 경우 HRD-Net 출결행정시스템 규정상 자동으로 "
        "해당일은 결석처리됩니다.",
    )
    return _dm("HRD-Net 앱 퇴실 QR 스캔 미이행으로 인한 자동 결석 처리 안내", v, body, notes)


_DM_RENDERERS = {
    DmKind.QR_MISSING: _qr_missing,
    DmKind.ZEP_ABSENT: _zep_absent,
    DmKind.CAMERA_OFF: _camera_off,
    DmKind.BREAK_OVER_LIMIT: _break_over_limit,
    DmKind.DAILY_BREAK_OVER: _daily_break_over,
    DmKind.BREAK_REMAINING: _break_remaining,
    DmKind.BREAK_OVERUSE: _break_overuse,
    DmKind.ABSENCE_TARGET: _absence_target,
    DmKind.WARNING_CONFIRMED: _warning_confirmed,
    DmKind.OUTING_TARGET: _outing_target,
    DmKind.NO_CHECKOUT: _no_checkout,
}


def render_dm(kind: DmKind, name: str, values: NoticeValues) -> str:
    """수강생 Discord DM 본문 (Discord 마크다운)."""
    return _DM_RENDERERS[kind](name, values)
