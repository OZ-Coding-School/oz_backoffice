"""attendance 리포지토리 Protocol."""

import uuid
from collections.abc import Mapping, Sequence
from datetime import date, datetime
from typing import Protocol

from app.contexts.attendance.domain.correction import Correction, CorrectionQuery, CorrectionStatus
from app.contexts.attendance.domain.delivery import (
    AlertJob,
    DmJob,
    SendOutcome,
    SummaryJob,
    UpdateJob,
)
from app.contexts.attendance.domain.enums import HistoryType
from app.contexts.attendance.domain.history_check import CheckFilter, HistoryQuery, HistoryRecord
from app.contexts.attendance.domain.hrd_sync import HrdDayValues
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.attendance.domain.state import DayRecord, HistoryDraft, IntervalRow, Presence
from app.contexts.attendance.domain.student_dm import DmTrigger


class AttendanceSettingsRepository(Protocol):
    async def get_by_cohort(self, cohort_id: uuid.UUID) -> AttendanceSettings | None: ...

    async def lock_by_cohort(self, cohort_id: uuid.UUID) -> AttendanceSettings | None:
        """행 잠금 (저장 직렬화)."""
        ...

    async def add(self, settings: AttendanceSettings) -> None: ...

    async def save(self, settings: AttendanceSettings) -> None: ...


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
    """히스토리 확인 (AT-12a, T56)."""

    async def list_histories(
        self, cohort_id: uuid.UUID, query: HistoryQuery
    ) -> list[HistoryRecord]: ...

    async def count_histories(
        self, cohort_id: uuid.UUID, query: HistoryQuery
    ) -> dict[CheckFilter, int]:
        """확인 상태(커서·확인 조건 빼고)별 건수."""
        ...

    async def get_history(
        self, cohort_id: uuid.UUID, history_id: uuid.UUID, *, lock: bool = False
    ) -> HistoryRecord | None: ...

    async def save_check(self, record: HistoryRecord) -> None:
        """확인 칸(상태·결과·확인한 사람·시각·메모)만 고친다."""
        ...

    async def set_counted_as_break(self, break_id: uuid.UUID, value: bool) -> None: ...

    async def set_warning(self, break_id: uuid.UUID, warned: bool) -> None:
        """경고 매기기(순번은 `set_seqs`로)·취소(순번 없음, 취소 표시) (T61 ⑤)."""
        ...

    async def month_warnings(self, student_id: uuid.UUID, day: date) -> list[IntervalRow]:
        """그 날짜가 든 달의 경고 순번이 있는 구간."""
        ...

    async def set_seqs(self, seqs: Mapping[uuid.UUID, int]) -> None: ...

    async def history_by_break(
        self, break_id: uuid.UUID, type: HistoryType
    ) -> HistoryRecord | None: ...

    async def break_over_history_ids(self, break_ids: Sequence[uuid.UUID]) -> list[uuid.UUID]:
        """구간들의 '1회 휴식 초과' 히스토리 id."""
        ...

    async def day_intervals(self, student_id: uuid.UUID, day: date) -> list[IntervalRow]: ...

    async def ready_at(self, student_id: uuid.UUID, day: date) -> datetime | None:
        """그날 '수강 준비 완료' 시각."""
        ...


class CorrectionStore(Protocol):
    """출결 정정 기록 (AT-12b, T56·T57)."""

    async def list_corrections(
        self, cohort_id: uuid.UUID, query: CorrectionQuery
    ) -> list[Correction]: ...

    async def count_corrections(
        self, cohort_id: uuid.UUID, query: CorrectionQuery
    ) -> dict[CorrectionStatus, int]:
        """상태(커서·상태 조건 빼고)별 건수."""
        ...

    async def get_correction(
        self, cohort_id: uuid.UUID, correction_id: uuid.UUID, *, lock: bool = False
    ) -> Correction | None: ...

    async def add_correction(self, correction: Correction) -> None:
        """행과 근거 연결을 만든다. 같은 수강생·날짜에 반영 대기가 있으면 ConflictError."""
        ...

    async def save_correction(self, correction: Correction) -> None:
        """칸을 고치고 근거 연결을 `history_ids`에 맞춘다."""
        ...

    async def pending_on(self, cohort_id: uuid.UUID, day: date) -> list[Correction]:
        """그날 반영 대기 정정 (행 잠금)."""
        ...

    async def pending_dates(self, before: date) -> dict[uuid.UUID, set[date]]:
        """`before` 이전 날짜의 반영 대기 정정이 있는 기수별 날짜."""
        ...

    async def expire(self, requested_before: datetime, now: datetime) -> int:
        """이 시각 이전에 요청한 반영 대기 정정을 '미반영'으로. 바꾼 수."""
        ...


class DmQueue(Protocol):
    """수강생 DM을 발송 큐에 넣는다 (같은 근거는 한 번만, T62)."""

    async def enqueue_dms(
        self,
        cohort_id: uuid.UUID,
        student_id: uuid.UUID,
        triggers: Sequence[DmTrigger],
        *,
        revision: int,
        now: datetime,
    ) -> int: ...


class DeliveryStore(DmQueue, Protocol):
    """발송 큐 (AT-13a, T21·T58). 여러 워커가 함께 돌아도 한 건은 한 곳만 잡는다."""

    async def enqueue_alerts(self, day: date, now: datetime) -> int:
        """Slack 운영진 알림을 켠 기수의 그날 수업 중 확인 필요 히스토리를 큐에 넣는다
        (이미 있으면 건너뜀). 새로 넣은 수."""
        ...

    async def expire_leases(self, now: datetime) -> int:
        """lease가 지난 보내는 중 행을 UNCERTAIN으로. 바꾼 수."""
        ...

    async def claim_alert(self, now: datetime) -> AlertJob | None:
        """보낼 때가 된 즉시 알림 한 건을 잡는다 (SENDING, 시도 + 1, lease)."""
        ...

    async def enqueue_summaries(
        self, targets: Sequence[tuple[uuid.UUID, date]], now: datetime
    ) -> int:
        """(기수, 요약할 날) 아침 요약을 큐에 넣는다 (이미 있으면 건너뜀). 새로 넣은 수."""
        ...

    async def claim_summary(self, now: datetime) -> SummaryJob | None:
        """보낼 때가 된 아침 요약 한 건을 잡는다 (SENDING, 시도 + 1, lease)."""
        ...

    async def finish_alert(
        self,
        job: AlertJob | SummaryJob | DmJob,
        outcome: SendOutcome,
        *,
        channel_id: str | None,
        ts: str | None,
        now: datetime,
    ) -> None:
        """결과 기록 (상태·오류·다음 시각·보낸 메시지·상태 이력)."""
        ...

    async def claim_dm(self, now: datetime) -> DmJob | None: ...

    async def record_dm(self, delivery_id: str, template: str, predicted: str | None) -> None:
        """보낸 수강생 DM의 문구와 알린 예정 출결을 남긴다 (정정 불필요 DM 대상, T63)."""
        ...

    async def predicted_dms(self, history_ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, str]:
        """히스토리별로 보낸 수강생 DM이 알린 예정 출결(가장 최근)."""
        ...

    async def request_updates(self, history_ids: Sequence[uuid.UUID], now: datetime) -> None:
        """이 히스토리들의 보낸 알림을 다시 그리도록 예약한다 (처리 줄·버튼, T58 ④)."""
        ...

    async def claim_update(self, now: datetime) -> UpdateJob | None:
        """고칠 때가 된 보낸 메시지 한 건을 잡는다 (시도 + 1, lease)."""
        ...

    async def finish_update(
        self, job: UpdateJob, *, error: str | None, retry_at: datetime | None
    ) -> None:
        """성공이면 예약을 지우고, 실패면 다음 시각(없으면 포기). 그사이 새 예약이 있으면 둔다."""
        ...


class ZepRecordStore(Protocol):
    """ZEP 현재 상태와 그날 구간·히스토리 (T53·T54)."""

    async def presence(self, student_id: uuid.UUID) -> Presence | None: ...

    async def presence_owners(self) -> list[tuple[uuid.UUID, uuid.UUID]]:
        """현재 상태 행이 있는 (기수, 수강생)."""
        ...

    async def day_record(
        self,
        student_id: uuid.UUID,
        day: date,
        *,
        break_since: datetime | None,
        exit_since: datetime | None,
    ) -> DayRecord:
        """그날 기록: 시작 시각이 같은 진행 중 구간 행, 닫힌 휴식 분, 그달 초과 수,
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
        followed_exit: tuple[uuid.UUID, datetime] | None = None,
    ) -> set[uuid.UUID]:
        """현재 상태 upsert(None이면 삭제, T53 ⑥), 구간 행 upsert(id),
        히스토리 추가(유일 제약에 걸리면 건너뜀, 새로 만든 히스토리 id를 돌려준다).
        `followed_exit`(구간 id, 수업 종료 시각)가 있으면 그 구간의
        'ZEP 퇴실 제한 초과'(확인 대기)를 '조기 퇴실로 이어짐'으로 확인하고
        보낸 알림을 고치도록 예약한다(T61 ⑥)."""
        ...
