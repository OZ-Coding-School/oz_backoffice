"""알림·DM 종류별 미리보기와 시험 발송 (decisions T91, 계획 R-5c).

- 미리보기: 기수 설정(없으면 기본값)과 오늘 날짜로 Slack 6종·DM 11종의 예시 문구를 만든다.
  Slack은 실제 알림처럼 담당 조교(·매니저) 태그를 넣고, 태그 이름을 함께 준다.
- Slack 시험 발송: 과정 알림 채널로 `[테스트]` 메시지를 보낸다(태그 없음, 결정 버튼은 모양만,
  링크는 출결 실시간 현황). 채널이 없으면 422, Slack 설정이 없으면 503, console이면 보내지 않고
  `sent=False`.
- DM 시험 발송: 그 종류의 예시 문구에 `[테스트]`를 붙여 **요청한 운영진 본인**에게만 보낸다.
"""

import uuid
from dataclasses import dataclass
from typing import Any, Protocol

from app.contexts.attendance.application.alert_sender import cohort_label
from app.contexts.attendance.application.discord_tools import DiscordAccess, dm_failed
from app.contexts.attendance.application.settings_service import (
    AlertStaff,
    AlertStaffMember,
    AttendanceCohort,
)
from app.contexts.attendance.domain.alerts import alert_tags
from app.contexts.attendance.domain.enums import (
    ATTENDANCE_DM_KINDS,
    ATTENDANCE_SLACK_KINDS,
    VACATION_DM_KINDS,
    VACATION_SLACK_KINDS,
    DmKind,
    SlackAlertKind,
)
from app.contexts.attendance.domain.messaging import MessagingError, SlackPoster
from app.contexts.attendance.domain.notice_samples import (
    TEST_PREFIX,
    as_test,
    live_status_url,
    sample_dm,
    sample_slack,
)
from app.contexts.attendance.domain.notices import DM_LABELS, SLACK_ALERT_LABELS
from app.contexts.attendance.domain.repositories import AttendanceSettingsRepository
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.core.clock import Clock
from app.shared.errors import BusinessRuleViolation, NotFoundError, ServiceUnavailableError
from app.shared.time import business_date


def _attendance_kind(kind: SlackAlertKind | DmKind) -> None:
    """휴가 알림의 미리보기·시험 발송은 VA-3b-2에서 연다."""
    if kind in VACATION_SLACK_KINDS or kind in VACATION_DM_KINDS:
        raise BusinessRuleViolation(
            "휴가 알림은 아직 시험 발송할 수 없습니다.", code="attendance_notice_kind_unsupported"
        )


class NoticePreviewDirectory(Protocol):
    """`app.composition.attendance_cohorts`가 구현한다."""

    async def cohort(self, cohort_id: uuid.UUID) -> AttendanceCohort | None: ...

    async def alert_staff(self, cohort_id: uuid.UUID) -> AlertStaff: ...

    async def staff_member(self, user_id: uuid.UUID) -> AlertStaffMember | None: ...


@dataclass(frozen=True, slots=True)
class SlackPreview:
    kind: SlackAlertKind
    label: str
    text: str
    blocks: list[dict[str, Any]]
    color: str | None


@dataclass(frozen=True, slots=True)
class DmPreview:
    kind: DmKind
    label: str
    content: str


@dataclass(frozen=True, slots=True)
class NoticePreviews:
    slack: list[SlackPreview]
    dm: list[DmPreview]
    mention_names: dict[str, str]  # Slack 멤버 ID → 이름 (태그 표시용)


@dataclass(frozen=True, slots=True)
class SlackTestResult:
    sent: bool
    channel_id: str


@dataclass(frozen=True, slots=True)
class DmTestResult:
    sent: bool
    content: str


class NoticePreviewService:
    def __init__(
        self,
        *,
        settings: AttendanceSettingsRepository,
        directory: NoticePreviewDirectory,
        discord: DiscordAccess,
        slack: SlackPoster | None,
        slack_console: bool,
        clock: Clock,
        frontend_base_url: str,
    ) -> None:
        """`slack`이 None이면 console(`slack_console`)이거나 설정이 없다."""
        self._settings = settings
        self._directory = directory
        self._discord = discord
        self._slack = slack
        self._slack_console = slack_console
        self._clock = clock
        self._frontend = frontend_base_url.rstrip("/")

    async def previews(self, cohort_id: uuid.UUID) -> NoticePreviews:
        cohort = await self._cohort(cohort_id)
        settings = await self._settings_of(cohort_id)
        staff = await self._directory.alert_staff(cohort_id)
        assistants = _slack_ids(staff.assistants)
        managers = _slack_ids(staff.managers)
        day = business_date(self._clock.now())
        link = live_status_url(self._frontend, cohort_id)
        label = cohort_label(cohort)
        slack = []
        for kind in ATTENDANCE_SLACK_KINDS:
            message = sample_slack(
                kind,
                settings,
                day=day,
                cohort=label,
                tags=_tags(kind, assistants, managers),
                link=link,
            )
            slack.append(
                SlackPreview(
                    kind=kind,
                    label=SLACK_ALERT_LABELS[kind],
                    text=message.text,
                    blocks=message.blocks,
                    color=message.color,
                )
            )
        dm = [
            DmPreview(kind=kind, label=DM_LABELS[kind], content=sample_dm(kind, settings, day))
            for kind in ATTENDANCE_DM_KINDS
        ]
        names = {
            m.slack_member_id: m.name
            for m in (*staff.assistants, *staff.managers)
            if m.slack_member_id
        }
        return NoticePreviews(slack=slack, dm=dm, mention_names=names)

    async def send_slack_test(self, cohort_id: uuid.UUID, kind: SlackAlertKind) -> SlackTestResult:
        _attendance_kind(kind)
        cohort = await self._cohort(cohort_id)
        channel_id = cohort.slack_channel_id
        if not channel_id:
            raise BusinessRuleViolation(
                "과정 알림 채널이 없습니다. 연결 채널에서 과정 알림 채널을 먼저 정해 주세요.",
                code="attendance_slack_channel_missing",
            )
        if self._slack is None and not self._slack_console:
            raise ServiceUnavailableError(
                "Slack 봇 연결이 설정되지 않았습니다.", code="slack_not_configured"
            )
        settings = await self._settings_of(cohort_id)
        message = as_test(
            sample_slack(
                kind,
                settings,
                day=business_date(self._clock.now()),
                cohort=cohort_label(cohort),
                tags=(),
                link=live_status_url(self._frontend, cohort_id),
            )
        )
        if self._slack is None:
            return SlackTestResult(sent=False, channel_id=channel_id)
        try:
            await self._slack.post(channel_id, message.text, message.blocks, message.color)
        except MessagingError as e:
            if e.reason in ("not_in_channel", "channel_not_found", "is_archived"):
                raise BusinessRuleViolation(
                    "봇이 과정 알림 채널에 들어가 있지 않습니다. 채널에 봇을 초대해 주세요.",
                    code="slack_bot_not_in_channel",
                ) from e
            raise ServiceUnavailableError(
                "Slack으로 보내지 못했습니다. 잠시 후 다시 시도해 주세요.",
                code="slack_unavailable",
            ) from e
        return SlackTestResult(sent=True, channel_id=channel_id)

    async def send_dm_test(
        self, cohort_id: uuid.UUID, kind: DmKind, *, actor_id: uuid.UUID
    ) -> DmTestResult:
        _attendance_kind(kind)
        await self._cohort(cohort_id)
        staff = await self._directory.staff_member(actor_id)
        if staff is None or not staff.discord_user_id:
            raise BusinessRuleViolation(
                "내 디스코드 ID가 없습니다. 직원 정보에 디스코드 ID를 먼저 넣어 주세요.",
                code="staff_discord_id_missing",
            )
        settings = await self._settings_of(cohort_id)
        body = sample_dm(kind, settings, business_date(self._clock.now()))
        content = _test_dm(body)
        discord = self._discord.discord_for_use()
        if discord is None:
            return DmTestResult(sent=False, content=content)
        try:
            await discord.send_direct_message(staff.discord_user_id, content)
        except MessagingError as e:
            raise dm_failed(e.reason) from e
        return DmTestResult(sent=True, content=content)

    async def _cohort(self, cohort_id: uuid.UUID) -> AttendanceCohort:
        cohort = await self._directory.cohort(cohort_id)
        if cohort is None:
            raise NotFoundError("기수를 찾을 수 없습니다.", code="cohort_not_found")
        return cohort

    async def _settings_of(self, cohort_id: uuid.UUID) -> AttendanceSettings:
        return await self._settings.get_by_cohort(cohort_id) or AttendanceSettings(
            cohort_id=cohort_id
        )


def _slack_ids(members: tuple[AlertStaffMember, ...]) -> tuple[str, ...]:
    return tuple(m.slack_member_id for m in members if m.slack_member_id)


def _tags(
    kind: SlackAlertKind, assistants: tuple[str, ...], managers: tuple[str, ...]
) -> tuple[str, ...]:
    """즉시 알림은 종류별 규칙(T86 ②), 요약은 조교 + 매니저."""
    if kind in (SlackAlertKind.END_SUMMARY, SlackAlertKind.NO_CHECKOUT_SHARE):
        return tuple(dict.fromkeys([*assistants, *managers]))
    return alert_tags(kind, assistants, managers)


def _test_dm(body: str) -> str:
    """제목 줄(`## [...]`) 안 앞에 `[테스트]`를 붙인다. 제목이 없으면 맨 앞에."""
    if body.startswith("## "):
        return "## " + TEST_PREFIX + body[3:]
    return TEST_PREFIX + body
