"""1회 휴식 제한 초과의 경고 결정 (재설계 문서 15번, decisions T82 ②·T88, 계획 R-3b).

화면(수강생 출결 상세)과 Slack 버튼이 같이 쓴다.
- [제재 없음](사유 필수) / [경고 처리](사유 자동). 휴식이 있었던 날 안에만, 한 번만 고른다.
- 경고 처리로 그달 경고가 2회 이상이 되면 그날 '외출 처리 대상' 히스토리를 남긴다.
  수강생 DM(경고 부여 확정·외출 처리 예정)은 발송 작업이 큐에 넣어 보낸다.
- 처리하면 보낸 1회 초과 Slack 알림을 지금 상태(✅·처리 줄)로 다시 그리도록 예약한다.
- 자정이 지나면 1분 작업이 남은 대기 건을 자동으로 제재 없음으로 바꾼다(`expire_pending`).
"""

import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from app.contexts.attendance.application.alert_sender import AlertKicker
from app.contexts.attendance.domain.enums import WarningDecision
from app.contexts.attendance.domain.repositories import (
    AttendanceSettingsRepository,
    DeliveryStore,
    HistoryStore,
    WarningStore,
)
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.attendance.domain.warning import (
    AUTO_NO_SANCTION_REASON,
    is_outing_target,
    require_target,
    resolve_reason,
)
from app.core.clock import Clock
from app.core.uow import UnitOfWork
from app.shared.time import business_date


@dataclass(frozen=True, slots=True)
class WarningResult:
    break_id: uuid.UUID
    decision: WarningDecision
    reason: str
    decided_at: datetime
    monthly_warnings: int  # 결정 뒤 그달 경고 처리 수
    outing_target: bool  # 이번 경고로 그날 외출 처리 대상이 됨


def month_range(day: date) -> tuple[date, date]:
    first = day.replace(day=1)
    last = (first.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    return first, last


class WarningDecisionService:
    def __init__(
        self,
        *,
        warnings: WarningStore,
        histories: HistoryStore,
        deliveries: DeliveryStore,
        settings: AttendanceSettingsRepository,
        kicker: AlertKicker | None,
        clock: Clock,
        uow: UnitOfWork,
    ) -> None:
        self._warnings = warnings
        self._histories = histories
        self._deliveries = deliveries
        self._settings = settings
        self._kicker = kicker
        self._clock = clock
        self._uow = uow

    async def decide(
        self,
        cohort_id: uuid.UUID,
        break_id: uuid.UUID,
        decision: WarningDecision,
        reason: str | None,
        *,
        actor_id: uuid.UUID,
    ) -> WarningResult:
        now = self._clock.now()
        settings = await self._settings.get_by_cohort(cohort_id) or AttendanceSettings(
            cohort_id=cohort_id
        )
        async with self._uow:
            target = require_target(await self._warnings.lock_target(cohort_id, break_id))
            text = resolve_reason(
                target,
                decision,
                reason,
                today=business_date(now),
                break_limit=settings.break_limit_minutes,
            )
            await self._warnings.decide(break_id, decision, text, actor_id=actor_id, at=now)
            count = await self._histories.warning_count(
                target.student_id, *month_range(target.attend_date)
            )
            outing = is_outing_target(decision, count)
            if outing:
                await self._warnings.add_outing_target(target, now)
            if target.history_id is not None:
                await self._deliveries.request_updates([target.history_id], now)
            self._kick_after_commit()
        return WarningResult(
            break_id=break_id,
            decision=decision,
            reason=text,
            decided_at=now,
            monthly_warnings=count,
            outing_target=outing,
        )

    async def expire_pending(self) -> int:
        """지난 날의 결정 대기를 자동 제재 없음으로 (T88 ②). 다시 그릴 1회 초과 알림 수."""
        now = self._clock.now()
        async with self._uow:
            history_ids = await self._warnings.expire_pending(
                business_date(now), AUTO_NO_SANCTION_REASON, now
            )
            await self._deliveries.request_updates(history_ids, now)
        return len(history_ids)

    def _kick_after_commit(self) -> None:
        kicker = self._kicker
        if kicker is not None:
            self._uow.on_commit(kicker.kick)
