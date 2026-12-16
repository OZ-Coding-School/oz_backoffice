"""Slack 즉시 알림의 [정정 불필요]·[휴식으로 처리] 버튼 (decisions T58 ③, 계획 AT-13b-1).

- 버튼을 누르면 누른 사람을 직원 Slack 멤버 ID로 찾고, 그 기수 `attendance.monitor.manage`
  권한이 있을 때만 사유 창을 연다. 아니면 누른 사람에게만 보이는 안내를 남긴다.
- 사유 창을 내면 권한을 다시 보고 화면의 히스토리 확인과 같은 서비스로 처리한다
  (사유 필수, [휴식으로 처리]는 휴식 처리 켜기). 처리하면 보낸 알림이 처리 줄로 바뀐다.
- 이미 처리됐거나 정정 기록에 묶인 히스토리는 창을 열지 않고 안내만 한다.
"""

import logging
import uuid
from typing import Protocol

from app.contexts.attendance.application.history_check import HistoryCheckService
from app.contexts.attendance.application.roster import RosterStudent
from app.contexts.attendance.domain.alerts import (
    ACTION_COUNT_AS_BREAK,
    CHECK_ACTIONS,
    CheckRequest,
    can_count_as_break,
    check_modal,
    evidence,
    parse_action_value,
    parse_check_request,
    title,
)
from app.contexts.attendance.domain.enums import CheckResult, CheckStatus
from app.contexts.attendance.domain.messaging import MessagingError, SlackInteractor
from app.contexts.attendance.domain.repositories import AttendanceSettingsRepository, HistoryStore
from app.shared.errors import AppError

logger = logging.getLogger(__name__)

DENIED = "이 기수의 출결을 처리할 권한이 없습니다. 직원 정보의 Slack 멤버 ID와 권한을 확인하세요."
NOT_FOUND = "확인할 수 없는 히스토리입니다."
ALREADY_DONE = "이미 처리한 히스토리입니다. 바꾸려면 백오피스 화면에서 고치세요."
IN_CORRECTION = "출결 정정 기록에 묶인 히스토리입니다. 백오피스 정정 화면에서 고치세요."
NOT_BREAK = "휴식 처리는 수업 중 퇴실 구간이 있었던 재입실에만 할 수 있습니다."
BAD_REQUEST = "요청을 읽을 수 없습니다. 메시지의 버튼을 다시 눌러 주세요."


class SlackStaff(Protocol):
    async def manager_for(self, slack_user_id: str, cohort_id: uuid.UUID) -> uuid.UUID | None:
        """그 기수 출결 관리 권한(`attendance.monitor.manage`)이 있는 직원의 회원 id."""
        ...


class SlackRoster(Protocol):
    async def roster(self, cohort_id: uuid.UUID) -> list[RosterStudent]: ...


class SlackCheckService:
    def __init__(
        self,
        *,
        staff: SlackStaff,
        roster: SlackRoster,
        histories: HistoryStore,
        settings: AttendanceSettingsRepository,
        checks: HistoryCheckService,
        interactor: SlackInteractor,
    ) -> None:
        self._staff = staff
        self._roster = roster
        self._histories = histories
        self._settings = settings
        self._checks = checks
        self._interactor = interactor

    async def open(
        self, *, action: str, value: str, slack_user_id: str, channel_id: str, trigger_id: str
    ) -> None:
        """버튼을 눌렀을 때: 권한·상태를 보고 사유 창을 열거나 안내한다."""
        parsed = parse_action_value(value)
        if action not in CHECK_ACTIONS or parsed is None:
            return
        cohort_id, history_id = parsed
        if await self._staff.manager_for(slack_user_id, cohort_id) is None:
            await self._notify(channel_id, slack_user_id, DENIED)
            return
        history = await self._histories.get_history(cohort_id, history_id)
        problem = None
        if history is None or not history.needs_check:
            problem = NOT_FOUND
        elif history.check_result is CheckResult.CORRECTION_REQUESTED:
            problem = IN_CORRECTION
        elif history.check_status is CheckStatus.DONE:
            problem = ALREADY_DONE
        elif action == ACTION_COUNT_AS_BREAK and not can_count_as_break(history):
            problem = NOT_BREAK
        if problem is not None or history is None:
            await self._notify(channel_id, slack_user_id, problem or NOT_FOUND)
            return
        names = {s.student_id: s.name for s in await self._roster.roster(cohort_id)}
        settings = await self._settings.get_by_cohort(cohort_id)
        limit = settings.break_limit_minutes if settings else 0
        heading = (
            f"*{title(history)}* · {names.get(history.student_id, '(이름 없음)')}\n"
            f"{evidence(history, limit)}"
        )
        request = CheckRequest(action, cohort_id, history_id, channel_id)
        try:
            await self._interactor.open_view(trigger_id, check_modal(request, heading))
        except MessagingError as e:
            logger.warning("출결 사유 창 열기 실패 (히스토리 %s, 이유 %s)", history_id, e.reason)

    async def submit(self, *, metadata: str, memo: str, slack_user_id: str) -> str | None:
        """사유 창을 냈을 때: 처리하고, 못 하면 창에 보여 줄 오류 문구."""
        request = parse_check_request(metadata)
        if request is None:
            return BAD_REQUEST
        actor_id = await self._staff.manager_for(slack_user_id, request.cohort_id)
        if actor_id is None:
            return DENIED
        try:
            await self._checks.check(
                request.cohort_id,
                request.history_id,
                memo=memo,
                counted_as_break=True if request.action == ACTION_COUNT_AS_BREAK else None,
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
