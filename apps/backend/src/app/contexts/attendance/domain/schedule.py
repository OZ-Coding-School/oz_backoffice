"""감시일과 하루 시각 계산 (decisions T36·T37·T39, 계획 §4.1 `schedule.py`).

- 감시일: 수업 요일(ISO 1=월~7=일)이고 공휴일·휴강일이 아닌 날.
- 수강생 감시 제외: 수강 중이 아니거나 일시 제외 기간(시작일~끝날, 끝날이 없으면 계속) 안.
- 감시 시작: 일정 시작 1시간 전(T36). 이때부터 HRD 조회. ZEP 상태는 24시간 반영한다(T80 ⑦).
- 소정훈련시간: 일정 시작 ~ 종료에서 점심을 뺀 시간(T39).
- 휴식 계산(T80 ③④·T84 ②): 정상 입실 마감(시작 + 10분) ~ 종료(점심 제외). 시작은 마감과
  HRD 입실 QR 중 늦은 때, HRD 미연결이면 마감. HRD 연결인데 QR이 없으면 계산하지 않는다.
- HRD QR 기준(T36): 시작 후 10분 59초까지 정상 입실, 지각 처리 마감 전까지 지각 입실,
  마감부터 입실 불가(결석). 퇴실은 종료 10분 전부터 그날 24:00까지 정상(퇴실 마감 없음, T80 ②).
- 지각 처리 마감: 점심을 뺀 남은 훈련시간이 소정훈련시간의 50% 이하가 되는 첫 시각.
- 1일 휴식 제한(T39·T45·T80 ⑤): 정상 입실은 소정훈련시간을 시간 단위로 반올림 × 10분, 지각
  입실은 HRD 입실 QR 시각부터 남은 훈련시간을 시간 단위로 버림 × 10분.

하루 중 시각은 한국 시각의 '자정부터 지난 분'으로 설정에 있고, 여기서 그날의 UTC 시각으로 바꾼다.
"""

from collections.abc import Collection
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from app.contexts.attendance.domain.enums import QR_GRACE_MINUTES
from app.contexts.attendance.domain.settings import MINUTES_PER_DAY, AttendanceSettings
from app.shared.time import KST

WATCH_LEAD = timedelta(hours=1)  # 감시 시작 = 일정 시작 1시간 전
QR_CHECK_LEAD = timedelta(minutes=5)  # QR 점검 = 정상 입실 마감 5분 전 (T81 ①)
ENTRY_CHECK_WINDOW = timedelta(minutes=5)  # ZEP 점검은 점검 시각부터 5분 안에만 (T87 ②)
QR_GRACE = timedelta(
    minutes=QR_GRACE_MINUTES
)  # 시작 후 10분까지 정상 입실, 종료 10분 전부터 정상 퇴실
HOUR = timedelta(hours=1)
HALF_HOUR = timedelta(minutes=30)
BREAK_PER_HOUR = timedelta(minutes=10)  # 소정훈련시간 1시간당 휴식 10분


def is_monitoring_day(
    settings: AttendanceSettings, day: date, public_holidays: Collection[date]
) -> bool:
    return (
        day.isoweekday() in settings.class_days
        and day not in public_holidays
        and day not in settings.closed_days
    )


def next_monitoring_day(
    settings: AttendanceSettings,
    day: date,
    public_holidays: Collection[date],
    *,
    within: int = 31,
) -> date | None:
    """`day` 다음의 첫 감시일 (`within`일 안, 없으면 None, T89 ⑥)."""
    for offset in range(1, within + 1):
        candidate = day + timedelta(days=offset)
        if is_monitoring_day(settings, candidate, public_holidays):
            return candidate
    return None


def previous_monitoring_day(
    settings: AttendanceSettings,
    day: date,
    public_holidays: Collection[date],
    *,
    within: int = 31,
) -> date | None:
    """`day` 앞의 마지막 감시일 (`within`일 안, 없으면 None, T90 ⑧)."""
    for offset in range(1, within + 1):
        candidate = day - timedelta(days=offset)
        if is_monitoring_day(settings, candidate, public_holidays):
            return candidate
    return None


def is_paused(paused_from: date | None, paused_until: date | None, day: date) -> bool:
    if paused_from is None or day < paused_from:
        return False
    return paused_until is None or day <= paused_until


def at_minute(day: date, minute: int) -> datetime:
    """그날 한국 시각 `minute`(0~1440)을 시각으로. 1440은 다음 날 0시."""
    return datetime.combine(day, time(0), tzinfo=KST) + timedelta(minutes=minute)


@dataclass(frozen=True, slots=True)
class DaySchedule:
    """한 기수의 하루 시각들 (tz-aware)."""

    day: date
    start: datetime  # 정규 일정 시작
    end: datetime  # 정규 일정 종료
    lunch_start: datetime
    lunch_end: datetime
    # 정상 입실 마감 = HRD 입실 QR 마감(시작 + 10분). ZEP 유예는 없앴다(T80 ②)
    entry_deadline: datetime
    day_end: datetime  # 그날 끝(다음 날 0시). 이때까지 HRD 퇴실 QR이면 정상 퇴실 (T80 ②)
    break_limit: timedelta  # 1회 휴식 제한

    @classmethod
    def of(cls, settings: AttendanceSettings, day: date) -> "DaySchedule":
        return cls(
            day=day,
            start=at_minute(day, settings.entry_minute),
            end=at_minute(day, settings.exit_minute),
            lunch_start=at_minute(day, settings.lunch_start_minute),
            lunch_end=at_minute(day, settings.lunch_end_minute),
            entry_deadline=at_minute(day, settings.entry_minute) + QR_GRACE,
            day_end=at_minute(day, MINUTES_PER_DAY),
            break_limit=timedelta(minutes=settings.break_limit_minutes),
        )

    # ------------------------------------------------------------ 기준 시각
    @property
    def watch_start(self) -> datetime:
        """감시 시작 = 일정 시작 1시간 전 (그날 0시보다 이르지 않음)."""
        return max(self.start - WATCH_LEAD, at_minute(self.day, 0))

    @property
    def qr_check_at(self) -> datetime:
        """HRD 입실 QR 점검 시각 = 정상 입실 마감 5분 전 (T81 ①·T85)."""
        return self.entry_deadline - QR_CHECK_LEAD

    @property
    def zep_check_at(self) -> datetime:
        """ZEP 입실 점검 시각 = 정상 입실 마감 1분 뒤 (T81 ①)."""
        return self.entry_deadline + timedelta(minutes=1)

    def break_start(self, linked: bool, qr_entry: datetime | None) -> datetime | None:
        """휴식 계산 시작 (T80 ④·T84 ②). HRD 연결인데 입실 QR이 없으면 None(계산 안 함)."""
        if not linked:
            return self.entry_deadline
        if qr_entry is None:
            return None
        return max(self.entry_deadline, qr_entry)

    @property
    def late_entry_from(self) -> datetime:
        """이 시각부터 입실이 지각 (시작 + 11분 = 시작 후 10분 59초까지 정상)."""
        return self.start + QR_GRACE + timedelta(minutes=1)

    @property
    def normal_checkout_from(self) -> datetime:
        """이 시각부터 퇴실이 정상 (종료 10분 전)."""
        return self.end - QR_GRACE

    @property
    def late_cutoff(self) -> datetime:
        """지각 처리 마감: 남은 훈련시간이 소정훈련시간의 50% 이하가 되는 첫 시각.

        이 시각부터 입실 QR 스캔 불가(결석). 끝에서 거꾸로 소정훈련시간의 절반만큼 세고,
        딱 맞아떨어진 곳 바로 앞이 점심이면 점심 시작으로 당긴다(점심 동안 남은 시간이 같다).
        예: 09:00~18:00, 점심 13:40~14:40 → 13:00.
        """
        need = self.training_time / 2
        pieces = self.segments()
        for i in range(len(pieces) - 1, -1, -1):
            s, e = pieces[i]
            if need < e - s:
                return e - need
            if need == e - s:
                return pieces[i - 1][1] if i > 0 else s
            need -= e - s
        return self.start  # pragma: no cover - 절반은 전체보다 짧다

    # ------------------------------------------------------------ 구간
    def segments(self) -> tuple[tuple[datetime, datetime], ...]:
        """휴식 구간(시작 ~ 종료)에서 점심을 뺀 조각들 (시간순, 비어 있는 조각 없음)."""
        start, end = self.start, self.end
        lunch_start, lunch_end = max(self.lunch_start, start), min(self.lunch_end, end)
        if lunch_start >= lunch_end:
            return ((start, end),)
        pieces = ((start, lunch_start), (lunch_end, end))
        return tuple(p for p in pieces if p[0] < p[1])

    def in_window(self, at: datetime) -> bool:
        """휴식 구간 안(점심 제외)인지. 조각은 [시작, 끝)."""
        return any(s <= at < e for s, e in self.segments())

    def counted(self, start: datetime, end: datetime) -> timedelta:
        """[start, end) 중 휴식 구간 안(점심 제외)에 든 시간."""
        total = timedelta()
        for s, e in self.segments():
            lo, hi = max(s, start), min(e, end)
            if lo < hi:
                total += hi - lo
        return total

    def reach(self, start: datetime, already: timedelta, limit: timedelta) -> datetime | None:
        """`start`부터 휴식 구간 안 시간이 쌓여 `already + 쌓인 시간`이 `limit`에 닿는 시각
        (다음 확인 시각 `due`). 이미 `limit` 이상이면 `start` 이후 첫 구간 시각. 오늘 구간 안에서
        닿지 않으면 None. 초과 여부는 `limit`보다 클 때다(닿은 순간은 아직 초과가 아님)."""
        need = limit - already
        for s, e in self.segments():
            lo = max(s, start)
            if lo >= e:
                continue
            if need <= timedelta():
                return lo
            if lo + need <= e:
                return lo + need
            need -= e - lo
        return None

    # ------------------------------------------------------------ 시간
    @property
    def training_time(self) -> timedelta:
        """일일 소정훈련시간 = 시작 ~ 종료 − 점심."""
        return self.counted(self.start, self.end)

    def remaining_after(self, at: datetime) -> timedelta:
        """`at` 이후 남은 훈련시간(점심 제외)."""
        return self.counted(at, self.end)

    def is_late_entry(self, entered_at: datetime) -> bool:
        return entered_at >= self.late_entry_from

    def daily_break_allowance(self, entered_at: datetime | None) -> timedelta:
        """1일 휴식 제한. HRD 입실 QR이 없거나 정상 입실이면 소정훈련시간 기준(반올림),
        지각 입실이면 그 시각부터 남은 훈련시간 기준(버림)."""
        if entered_at is None or not self.is_late_entry(entered_at):
            hours = (self.training_time + HALF_HOUR) // HOUR
        else:
            hours = self.remaining_after(entered_at) // HOUR
        return BREAK_PER_HOUR * hours


# ---------------------------------------------------------------- 설정 화면 '하루 흐름'
END_SUMMARY_DELAY = timedelta(minutes=1)  # 종료 요약: 정규 일정 종료 1분 뒤 (T89)
NO_CHECKOUT_SEND_TIME = time(9, 0)  # 미퇴실 공유·DM: 미퇴실 날 다음 감시일 09:00 (T89 ⑥)
GUIDE_DAY = date(2026, 1, 5)  # 계산에만 쓰는 아무 날 (한국은 일광 절약 시간이 없어 날짜와 무관)


@dataclass(frozen=True, slots=True)
class DayGuide:
    """설정으로 계산한 하루 기준 시각 (자정부터 지난 분, 24:00 = 1440).

    출결 설정 화면이 저장 전 값으로도 미리 보여 준다(규칙은 `DaySchedule` 하나).
    '감시 시작'은 내부 HRD 조회 시작으로만 쓰고 보여 주지 않는다(T90 ④).
    """

    entry_deadline_minute: int  # 정상 입실 마감 (= 휴식 계산 시작, T80 ②④)
    qr_check_minute: int  # HRD 입실 QR 점검 (정상 입실 마감 5분 전, T81 ①)
    zep_check_minute: int  # ZEP 입실 점검 (정상 입실 마감 1분 뒤)
    late_entry_from_minute: int  # 이 시각부터 지각
    late_cutoff_minute: int  # 지각 처리 마감 (이후 입실은 결석)
    normal_checkout_from_minute: int  # 이 시각부터 정상 퇴실
    break_until_minute: int  # 휴식 계산 끝 (정규 일정 종료)
    end_summary_minute: int  # 종료 요약 (정규 일정 종료 1분 뒤, T89)
    no_checkout_share_minute: int  # 미퇴실 공유·DM (다음 감시일, T89 ⑥)
    training_minutes: int  # 소정훈련시간 (점심 제외)
    daily_break_limit_minutes: int  # 1일 휴식 제한 (정상 입실 기준)

    @classmethod
    def of(cls, settings: AttendanceSettings) -> "DayGuide":
        s = DaySchedule.of(settings, GUIDE_DAY)
        midnight = at_minute(GUIDE_DAY, 0)

        def minute(at: datetime) -> int:
            return int((at - midnight) // timedelta(minutes=1))

        return cls(
            entry_deadline_minute=minute(s.entry_deadline),
            qr_check_minute=minute(s.qr_check_at),
            zep_check_minute=minute(s.zep_check_at),
            late_entry_from_minute=minute(s.late_entry_from),
            late_cutoff_minute=minute(s.late_cutoff),
            normal_checkout_from_minute=minute(s.normal_checkout_from),
            break_until_minute=minute(s.end),
            end_summary_minute=minute(s.end + END_SUMMARY_DELAY),
            no_checkout_share_minute=NO_CHECKOUT_SEND_TIME.hour * 60 + NO_CHECKOUT_SEND_TIME.minute,
            training_minutes=int(s.training_time // timedelta(minutes=1)),
            daily_break_limit_minutes=int(s.daily_break_allowance(None) // timedelta(minutes=1)),
        )
