"""attendance 리포지토리 Protocol."""

import uuid
from collections.abc import Collection, Mapping, Sequence
from datetime import date, datetime
from typing import Protocol

from app.contexts.attendance.domain.delivery import (
    AlertJob,
    DmJob,
    SendJob,
    SendOutcome,
    SummaryJob,
    UpdateJob,
)
from app.contexts.attendance.domain.delivery_log import (
    DeliveryCounts,
    DeliveryLogEntry,
    DeliveryLogQuery,
    DeliveryTab,
    ReviewAction,
)
from app.contexts.attendance.domain.enums import HistoryType, WarningDecision
from app.contexts.attendance.domain.history_record import (
    HistoryQuery,
    HistoryRecord,
    SlackContent,
)
from app.contexts.attendance.domain.hrd_sync import HrdDayValues
from app.contexts.attendance.domain.schedule import DaySchedule
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.attendance.domain.state import (
    DayRecord,
    DayTotals,
    HistoryDraft,
    IntervalRow,
    Presence,
)
from app.contexts.attendance.domain.summaries import EndSummaryData
from app.contexts.attendance.domain.warning import WarningTarget


class AttendanceSettingsRepository(Protocol):
    async def get_by_cohort(self, cohort_id: uuid.UUID) -> AttendanceSettings | None: ...

    async def lock_by_cohort(self, cohort_id: uuid.UUID) -> AttendanceSettings | None:
        """행 잠금 (저장 직렬화)."""
        ...

    async def add(self, settings: AttendanceSettings) -> None: ...

    async def save(self, settings: AttendanceSettings) -> None: ...

    async def list_by_cohorts(self, cohort_ids: Collection[uuid.UUID]) -> list[AttendanceSettings]:
        """저장된 설정만 (이전 기수 복사 후보, T90 ②)."""
        ...


class AttendanceRecordStore(Protocol):
    """출결 일자 행의 HRD 칸 (T38·T49·T53)."""

    async def hrd_values(self, cohort_id: uuid.UUID, day: date) -> dict[uuid.UUID, HrdDayValues]:
        """그날 일자 행이 있는 수강생의 지금 HRD 칸."""
        ...

    async def save_hrd(
        self,
        cohort_id: uuid.UUID,
        day: date,
        *,
        created: dict[uuid.UUID, HrdDayValues],
        changed: dict[uuid.UUID, HrdDayValues],
        seen: list[uuid.UUID],
        now: datetime,
        recheck: bool,
    ) -> None:
        """새 행 만들기·바뀐 칸 고치기, HRD가 준 수강생(`seen`)의 조회 시각(재조회 시각)."""
        ...


class DayHistoryStore(Protocol):
    """하루 마감 히스토리 (T55)."""

    async def history_types(
        self, cohort_id: uuid.UUID, day: date
    ) -> dict[uuid.UUID, set[HistoryType]]:
        """그날 수강생별 히스토리 유형."""
        ...

    async def add_histories(
        self, cohort_id: uuid.UUID, day: date, histories: Mapping[uuid.UUID, Sequence[HistoryDraft]]
    ) -> int:
        """히스토리 추가 (유일 제약에 걸리면 건너뜀). 새로 만든 수."""
        ...


class HistoryStore(Protocol):
    """히스토리 조회와 알림이 쓰는 근거 휴식 (AT-12a)."""

    async def list_histories(
        self, cohort_id: uuid.UUID, query: HistoryQuery
    ) -> list[HistoryRecord]: ...

    async def get_history(
        self,
        cohort_id: uuid.UUID,
        history_id: uuid.UUID,
        *,
        lock: bool = False,
        details: bool = False,
    ) -> HistoryRecord | None:
        """`details`면 근거 휴식의 그달 경고 순번과 보낸 알림도 붙인다 (조회 화면)."""
        ...

    async def history_by_break(
        self, break_id: uuid.UUID, type: HistoryType
    ) -> HistoryRecord | None: ...

    async def day_intervals(self, student_id: uuid.UUID, day: date) -> list[IntervalRow]: ...

    async def daily_break_limit(self, student_id: uuid.UUID, day: date) -> int | None:
        """그날 일자 행의 1일 휴식 제한(분). 행이나 값이 없으면 None."""
        ...

    async def warning_count(self, student_id: uuid.UUID, start: date, end: date) -> int:
        """기간(양끝 포함) 안 휴식 중 경고 처리된 수 (T82)."""
        ...


class DeliveryStore(Protocol):
    """발송 큐 (AT-13a, T21·T58). 여러 워커가 함께 돌아도 한 건은 한 곳만 잡는다."""

    async def enqueue_alerts(self, day: date, now: datetime) -> int:
        """Slack 운영진 알림을 켠 기수의 그날 히스토리 중 켜진 알림 종류가 있는 것을 큐에 넣는다
        (`notices.slack_alert_kind`와 같은 규칙, 이미 있으면 건너뜀). 새로 넣은 수."""
        ...

    async def enqueue_dms(self, day: date, now: datetime) -> int:
        """수강생 DM을 켠 기수의 그날 히스토리 중 켜진 DM 종류가 있는 것을 큐에 넣는다
        (`notices.dm_kind`와 같은 규칙, 이미 있으면 건너뜀). 새로 넣은 수."""
        ...

    async def claim_dm(self, now: datetime) -> DmJob | None:
        """보낼 때가 된 수강생 DM 한 건을 잡는다 (SENDING, 시도 + 1, lease)."""
        ...

    async def record_dm(self, job: DmJob, content: str) -> None:
        """보낸 DM 문구를 남긴다."""
        ...

    async def expire_leases(self, now: datetime) -> int:
        """lease가 지난 보내는 중 행을 UNCERTAIN으로. 바꾼 수."""
        ...

    async def claim_alert(self, now: datetime) -> AlertJob | None:
        """보낼 때가 된 즉시 알림 한 건을 잡는다 (SENDING, 시도 + 1, lease)."""
        ...

    async def finish_alert(
        self,
        job: SendJob,
        outcome: SendOutcome,
        *,
        channel_id: str | None,
        ts: str | None,
        now: datetime,
        content: SlackContent | None = None,
        student_ids: Sequence[uuid.UUID] | None = None,
    ) -> None:
        """결과 기록 (상태·오류·다음 시각·메시지 위치·상태 이력·보낸 Slack 메시지 `content`,
        요약에 든 수강생 `student_ids`)."""
        ...

    async def request_updates(self, history_ids: Sequence[uuid.UUID], now: datetime) -> None:
        """이 히스토리들의 보낸 알림을 다시 그리도록 예약한다 (처리 줄·버튼, T58 ④)."""
        ...

    async def claim_update(self, now: datetime) -> UpdateJob | None:
        """고칠 때가 된 보낸 메시지 한 건을 잡는다 (시도 + 1, lease)."""
        ...

    async def finish_update(
        self,
        job: UpdateJob,
        *,
        error: str | None,
        retry_at: datetime | None,
        content: SlackContent | None = None,
    ) -> None:
        """성공이면 예약을 지우고 고친 메시지(`content`)를 저장한다. 실패면 다음 시각(없으면 포기).

        그사이 새 예약이 있으면 둔다.
        """
        ...


class SummaryQueue(Protocol):
    """기수 × 날짜 Slack 요약과 미퇴실 DM 발송 큐 (R-4, T89). `DeliveryStore`와 같은 테이블."""

    async def enqueue_end_summary(
        self, cohort_id: uuid.UUID, day: date, *, due_at: datetime, until: datetime, now: datetime
    ) -> bool:
        """종료 요약을 넣는다 (Slack 알림과 그 종류가 켜진 기수만, 이미 있으면 건너뜀)."""
        ...

    async def enqueue_no_checkout(
        self, cohort_id: uuid.UUID, day: date, *, due_at: datetime, until: datetime, now: datetime
    ) -> int:
        """그날 미퇴실 히스토리의 수강생 DM과 미퇴실 공유를 넣는다 (켜진 것만).

        DM은 히스토리마다 한 번, 공유는 기수 × 날짜 하나이고 아직 보내지 않았으면 대상 목록을
        지금 미퇴실 전부로 고친다. 새로 넣은 DM 수."""
        ...

    async def claim_summary(self, now: datetime) -> SummaryJob | None:
        """보낼 때가 된 요약 한 건을 잡는다 (SENDING, 시도 + 1, lease)."""
        ...


class SummaryStore(Protocol):
    """요약에 넣을 값 (R-4)."""

    async def end_summary(self, cohort_id: uuid.UUID, day: date) -> EndSummaryData:
        """그날 외출 처리 대상 · 결석 처리 대상 · 경고 처리 대기 (월 경고 수는 그날이 있는 달)."""
        ...

    async def history_students(
        self, cohort_id: uuid.UUID, history_ids: Sequence[uuid.UUID]
    ) -> list[uuid.UUID]:
        """히스토리들의 수강생 (지워진 히스토리는 빠진다)."""
        ...


class ApprovedVacationDays(Protocol):
    """승인된 휴가 날 (VA-3c-1, V17). 출결 알림·DM을 보내기 직전에 다시 본다."""

    async def on_vacation(self, student_ids: Collection[uuid.UUID], day: date) -> set[uuid.UUID]:
        """그날 승인된 휴가(신청 승인 + 그 날 사용 중)인 수강생."""
        ...


class ZepRecordStore(Protocol):
    """ZEP 현재 상태와 그날 구간·히스토리 (T53·T54)."""

    async def presence(self, student_id: uuid.UUID) -> Presence | None: ...

    async def presence_owners(self) -> list[tuple[uuid.UUID, uuid.UUID]]:
        """현재 상태 행이 있는 (기수, 수강생)."""
        ...

    async def day_record(
        self, student_id: uuid.UUID, schedule: DaySchedule, *, linked: bool, monitoring: bool
    ) -> DayRecord:
        """그날 기록: 휴식 계산 기준(그날 HRD 입실 QR로), 진행 중 휴식 행, 닫힌 휴식 분,
        한 번만 만드는 히스토리."""
        ...

    async def save_zep(
        self,
        cohort_id: uuid.UUID,
        student_id: uuid.UUID,
        day: date,
        *,
        presence: Presence | None,
        breaks: Sequence[IntervalRow],
        histories: Sequence[HistoryDraft],
        totals: DayTotals | None = None,
    ) -> set[uuid.UUID]:
        """현재 상태 upsert(None이면 삭제, T53 ⑥), 휴식 행 upsert(id, 경고 결정은 대기로만
        처음 넣는다), 히스토리 추가(유일 제약에 걸리면 건너뜀, 새로 만든 히스토리 id를 돌려준다),
        `totals`가 있으면 일자 행의 휴식 값(없으면 행을 만든다)."""
        ...


class WarningStore(Protocol):
    """1회 휴식 제한 초과의 경고 결정 (R-3b, T88)."""

    async def get_target(self, cohort_id: uuid.UUID, break_id: uuid.UUID) -> WarningTarget | None:
        """그 기수의 휴식 (잠그지 않음). 1회 제한을 넘지 않았어도 돌려준다."""
        ...

    async def lock_target(self, cohort_id: uuid.UUID, break_id: uuid.UUID) -> WarningTarget | None:
        """UoW 안에서. 같은 수강생의 그달 1회 초과 휴식을 id 순서로 모두 잠그고 그 휴식을 준다
        (같은 수강생의 결정이 겹쳐도 그달 경고 수를 바르게 센다)."""
        ...

    async def decide(
        self,
        break_id: uuid.UUID,
        decision: WarningDecision,
        reason: str,
        *,
        actor_id: uuid.UUID | None,
        at: datetime,
    ) -> None: ...

    async def expire_pending(self, before: date, reason: str, at: datetime) -> list[uuid.UUID]:
        """`before` 전 날의 결정 대기를 제재 없음으로 바꾸고 그 1회 초과 히스토리 id들."""
        ...


class DeliveryLog(Protocol):
    """발송 이력 조회·확인 처리 (FA-6, T97)."""

    async def list(self, cohort_id: uuid.UUID, query: DeliveryLogQuery) -> list[DeliveryLogEntry]:
        """만든 시각 최신순. `query.limit`개까지."""
        ...

    async def counts(
        self, cohort_id: uuid.UUID, query: DeliveryLogQuery
    ) -> tuple[DeliveryCounts, dict[DeliveryTab, int]]:
        """(이 탭의 필터별 건수, 탭별 전체 건수). 검색어만 따른다."""
        ...

    async def get(self, cohort_id: uuid.UUID, delivery_id: str) -> DeliveryLogEntry | None: ...

    async def review(
        self,
        cohort_id: uuid.UUID,
        delivery_id: str,
        action: ReviewAction,
        *,
        actor_id: uuid.UUID,
        now: datetime,
    ) -> bool:
        """전송 실패·확인 필요일 때만 바꾸고 True."""
        ...
