"""Slack 1회 휴식 제한 초과 알림의 [제재 없음]·[경고 처리] 버튼 (재설계 문서 15번, T88, R-3b).

- 누른 사람을 직원 Slack 멤버 ID로 찾고, 그 기수 `attendance.monitor.manage` 권한이 있을 때만
  처리한다. 아니면 누른 사람에게만 보이는 안내를 남긴다.
- [경고 처리]: 버튼의 확인 창을 거쳐 바로 처리한다(사유 자동).
- [제재 없음]: 사유 창을 열고, 창을 내면 권한을 다시 보고 처리한다(사유 필수).
- 처리는 화면과 같은 `WarningDecisionService`로 한다. 이미 처리했거나 날이 지났으면 안내만 한다.
"""

import logging
import uuid
from typing import Protocol

from app.contexts.attendance.application.warning_decision import WarningDecisionService
from app.contexts.attendance.domain.alerts import (
    NO_SANCTION_ACTION,
    WARN_ACTION,
    WarningRequest,
    no_sanction_modal,
    parse_warning_request,
    parse_warning_value,
)
from app.contexts.attendance.domain.enums import WarningDecision
from app.contexts.attendance.domain.messaging import MessagingError, SlackInteractor
from app.contexts.attendance.domain.notices import hm
from app.contexts.attendance.domain.repositories import WarningStore
from app.contexts.attendance.domain.warning import require_target, resolve_reason
from app.core.clock import Clock
from app.shared.errors import AppError
from app.shared.time import business_date

logger = logging.getLogger(__name__)

DENIED = "이 기수의 출결을 처리할 권한이 없습니다. 직원 정보의 Slack 멤버 ID와 권한을 확인하세요."
BAD_REQUEST = "요청을 읽을 수 없습니다. 메시지의 버튼을 다시 눌러 주세요."


class SlackStaff(Protocol):
    async def manager_for(self, slack_user_id: str, cohort_id: uuid.UUID) -> uuid.UUID | None:
        """그 기수 출결 관리 권한(`attendance.monitor.manage`)이 있는 직원의 회원 id."""
        ...


class SlackWarningService:
    def __init__(
        self,
        *,
        staff: SlackStaff,
        warnings: WarningStore,
        decisions: WarningDecisionService,
        interactor: SlackInteractor,
        clock: Clock,
    ) -> None:
        self._staff = staff
        self._warnings = warnings
        self._decisions = decisions
        self._interactor = interactor
        self._clock = clock

    async def press(
        self, *, action: str, value: str, slack_user_id: str, channel_id: str, trigger_id: str
    ) -> None:
        """버튼을 눌렀을 때: [경고 처리]는 처리, [제재 없음]은 사유 창을 연다."""
        parsed = parse_warning_value(value)
        if action not in (NO_SANCTION_ACTION, WARN_ACTION) or parsed is None:
            return
        cohort_id, break_id = parsed
        actor_id = await self._staff.manager_for(slack_user_id, cohort_id)
        if actor_id is None:
            await self._notify(channel_id, slack_user_id, DENIED)
            return
        if action == WARN_ACTION:
            try:
                await self._decisions.decide(
                    cohort_id, break_id, WarningDecision.WARNED, None, actor_id=actor_id
                )
            except AppError as e:
                await self._notify(channel_id, slack_user_id, e.message)
            return
        try:
            target = require_target(await self._warnings.get_target(cohort_id, break_id))
            # 사유는 창에서 받는다. 창을 열기 전에 고를 수 있는지만 본다
            resolve_reason(
                target,
                WarningDecision.NO_SANCTION,
                "-",
                today=business_date(self._clock.now()),
                break_limit=0,
            )
        except AppError as e:
            await self._notify(channel_id, slack_user_id, e.message)
            return
        interval = target.interval
        heading = f"*1회 휴식 제한 초과* · 휴식 시작 {hm(interval.started_at)}"
        request = WarningRequest(cohort_id=cohort_id, break_id=break_id, channel_id=channel_id)
        try:
            await self._interactor.open_view(trigger_id, no_sanction_modal(request, heading))
        except MessagingError as e:
            logger.warning(
                "출결 제재 없음 사유 창 열기 실패 (휴식 %s, 이유 %s)", break_id, e.reason
            )

    async def submit(self, *, metadata: str, reason: str, slack_user_id: str) -> str | None:
        """사유 창을 냈을 때: 처리하고, 못 하면 창에 보여 줄 오류 문구."""
        request = parse_warning_request(metadata)
        if request is None:
            return BAD_REQUEST
        actor_id = await self._staff.manager_for(slack_user_id, request.cohort_id)
        if actor_id is None:
            return DENIED
        try:
            await self._decisions.decide(
                request.cohort_id,
                request.break_id,
                WarningDecision.NO_SANCTION,
                reason,
                actor_id=actor_id,
            )
        except AppError as e:
            return e.message
        return None

    async def _notify(self, channel_id: str, slack_user_id: str, text: str) -> None:
        try:
            await self._interactor.post_ephemeral(channel_id, slack_user_id, text)
        except MessagingError as e:
            logger.warning("출결 Slack 안내 실패 (이유 %s)", e.reason)
