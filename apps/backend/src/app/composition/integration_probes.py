"""외부 연결 점검 6개 (decisions T66). 연결마다 가벼운 읽기 호출 하나로 확인한다.

| 연결 | 점검 호출 | 보여 주는 값 |
| --- | --- | --- |
| Slack | auth.test | 워크스페이스 이름·설정과 같은지, 봇 이름 |
| Discord | 봇 정보 + 서버 목록 | 봇 이름, 서버 수 |
| HRD-Net | 진행 중 기수의 훈련생 목록 (최근 기수부터, 회차 없음이면 다음, T67) | 확인한 기수 |
| Google | 위임 토큰 받기 (메일·Meet·Drive 범위별) | 범위별 허용 여부 |
| Airtable | 수강생 테이블의 첫 레코드 | — |
| 공공데이터포털 | 올해 공휴일 | 받은 해(올해·내년)와 건수 |

개발용 드라이버(console·fixed·disabled)는 호출하지 않고 시험 모드로 본다. 운영(production)에서는
설정 안 됨으로 본다(각 builder와 같은 기준).
"""

import asyncio
from collections.abc import Callable
from typing import Any

import httpx

from app.contexts.academy.domain.enums import CohortStatus
from app.contexts.academy.infrastructure.repositories import (
    TortoiseBootcampRepository,
    TortoiseCohortRepository,
    TortoiseHrdNetBootcampCohortRepository,
    TortoiseHrdNetBootcampRepository,
)
from app.contexts.mentoring.infrastructure.repositories import TortoisePublicHolidayRepository
from app.contexts.system.application.overview import (
    EnvCheck,
    HolidayYear,
    IntegrationProbe,
    IntegrationState,
    ProbeResult,
    ScopeCheck,
)
from app.core.clock import Clock
from app.core.config import Settings
from app.core.holidays import build_holiday_source
from app.core.hrd import build_hrd_client
from app.core.messaging import build_discord, build_slack
from app.integrations.airtable.client import AirtableClient
from app.integrations.discord.client import DiscordApiError
from app.integrations.google.drive import DRIVE_SCOPE
from app.integrations.google.meet import MEET_SPACE_SCOPE
from app.integrations.google.status import google_failure, report_google
from app.integrations.hrd.client import HrdClient, HrdCourseNotFoundError
from app.integrations.notifications.mail import GMAIL_SEND_SCOPE, parse_service_account_json
from app.integrations.slack.client import SlackApiError
from app.shared.errors import ServiceUnavailableError
from app.shared.time import business_date


def _dev_state(settings: Settings) -> IntegrationState:
    return "not_configured" if settings.environment == "production" else "test_mode"


def _missing(pairs: list[tuple[str, str]]) -> tuple[str, ...]:
    return tuple(name for name, value in pairs if not value)


class SlackProbe:
    kind = "slack"

    def __init__(self, settings: Settings, http: httpx.AsyncClient) -> None:
        self._settings = settings
        self._http = http

    def env(self) -> EnvCheck:
        s = self._settings
        if s.slack_driver == "console":
            return EnvCheck(driver=s.slack_driver)
        return EnvCheck(
            driver=s.slack_driver,
            missing=_missing(
                [
                    ("SLACK_BOT_TOKEN", s.slack_bot_token.get_secret_value()),
                    ("SLACK_SIGNING_SECRET", s.slack_signing_secret.get_secret_value()),
                    ("SLACK_WORKSPACE_ID", s.slack_workspace_id),
                ]
            ),
        )

    async def check(self) -> ProbeResult:
        setup = build_slack(self._settings, self._http)
        if setup.state == "console":
            return ProbeResult(state="test_mode")
        if setup.client is None:
            return ProbeResult(state="not_configured")
        try:
            me = await setup.client.auth_test()
        except SlackApiError as e:
            return ProbeResult(state="error", error=e.error)
        matches = (me.team_id == setup.team_id) if setup.team_id else None
        return ProbeResult(
            state="warning" if matches is False else "connected",
            error="workspace_mismatch" if matches is False else None,
            workspace_name=me.team_name,
            workspace_matches=matches,
            bot_name=me.bot_name,
        )


class DiscordProbe:
    kind = "discord"

    def __init__(self, settings: Settings, http: httpx.AsyncClient) -> None:
        self._settings = settings
        self._http = http

    def env(self) -> EnvCheck:
        s = self._settings
        if s.discord_driver == "console":
            return EnvCheck(driver=s.discord_driver)
        return EnvCheck(
            driver=s.discord_driver,
            missing=_missing([("DISCORD_BOT_TOKEN", s.discord_bot_token.get_secret_value())]),
        )

    async def check(self) -> ProbeResult:
        setup = build_discord(self._settings, self._http)
        if setup.state == "console":
            return ProbeResult(state="test_mode")
        if setup.client is None:
            return ProbeResult(state="not_configured")
        try:
            me = await setup.client.get_me()
            guilds = await setup.client.list_guilds()
        except DiscordApiError as e:
            return ProbeResult(state="error", error=f"http_{e.status}" if e.status else "network")
        return ProbeResult(state="connected", bot_name=me.name, guild_count=len(guilds))


class HrdProbe:
    kind = "hrd"

    def __init__(self, settings: Settings, http: httpx.AsyncClient) -> None:
        self._settings = settings
        self._http = http

    def env(self) -> EnvCheck:
        s = self._settings
        if s.hrd_driver == "console":
            return EnvCheck(driver=s.hrd_driver)
        return EnvCheck(
            driver=s.hrd_driver,
            missing=_missing([("HRD_API_KEY", s.hrd_api_key.get_secret_value())]),
        )

    async def check(self) -> ProbeResult:
        if self._settings.hrd_driver == "console":
            return ProbeResult(state=_dev_state(self._settings))
        client = build_hrd_client(self._settings, self._http)
        if not isinstance(client, HrdClient):
            return ProbeResult(state="not_configured")
        targets = await _hrd_targets()
        if not targets:
            # 확인할 진행 중 기수(HRD 연결)가 없다
            return ProbeResult(state="warning", error="no_target")
        # 최근에 시작한 기수부터 시도하고, HRD에 그 회차가 없으면 다음 기수로 넘어간다
        for label, course_id, degree in targets:
            try:
                await client.trainees(course_id, degree)
            except HrdCourseNotFoundError:
                continue
            except ServiceUnavailableError:
                return ProbeResult(state="error", error="request_failed", checked_target=label)
            return ProbeResult(state="connected", checked_target=label)
        # HRD는 응답했지만 진행 중 기수의 회차를 하나도 찾지 못했다
        return ProbeResult(state="warning", error="course_not_found", checked_target=targets[0][0])


async def _hrd_targets() -> list[tuple[str, str, int]]:
    """HRD 과정이 연결된 진행 중 기수들 (최근에 시작한 기수부터)."""
    cohorts = await TortoiseCohortRepository().list_by_statuses([CohortStatus.ONGOING])
    hrd_cohorts = TortoiseHrdNetBootcampCohortRepository()
    hrd_bootcamps = TortoiseHrdNetBootcampRepository()
    bootcamps = TortoiseBootcampRepository()
    targets: list[tuple[str, str, int]] = []
    for cohort in sorted(cohorts, key=lambda c: c.start_date, reverse=True):
        hrd_cohort = await hrd_cohorts.get(cohort.hrd_net_cohort_id)
        if hrd_cohort is None:
            continue
        hrd = await hrd_bootcamps.get(hrd_cohort.hrd_net_bootcamp_id)
        if hrd is None or not hrd.hrd_net_id:
            continue
        bootcamp = await bootcamps.get(cohort.bootcamp_id)
        name = bootcamp.name if bootcamp else ""
        label = f"{name} {cohort.cohort_number}기".strip()
        targets.append((label, hrd.hrd_net_id, hrd_cohort.cohort_number))
    return targets


GOOGLE_SCOPES: dict[str, str] = {
    "mail": GMAIL_SEND_SCOPE,
    "meet": MEET_SPACE_SCOPE,
    "drive": DRIVE_SCOPE,
}


class GoogleProbe:
    """Gmail·Meet·Drive가 쓰는 서비스 계정 위임 (로그인 OAuth는 넣지 않는다)."""

    kind = "google"

    def __init__(
        self, settings: Settings, refresh: Callable[[dict[str, Any], str, str], None] | None = None
    ) -> None:
        self._settings = settings
        self._refresh = refresh or _refresh_delegated

    def _uses(self) -> list[str]:
        s = self._settings
        uses = ["mail"] if s.mail_driver == "gmail" else []
        if s.meet_driver == "google":
            uses += ["meet", "drive"]
        return uses

    def env(self) -> EnvCheck:
        s = self._settings
        driver = f"{s.mail_driver} · {s.meet_driver}"
        uses = self._uses()
        if not uses:
            return EnvCheck(driver=driver)
        info = parse_service_account_json(s.google_service_account_json.get_secret_value())
        pairs = [
            ("GOOGLE_SERVICE_ACCOUNT_JSON", "ok" if info else ""),
            ("GMAIL_SENDER", s.gmail_sender),
        ]
        if "meet" in uses:
            pairs += [
                ("MEET_PUBSUB_TOPIC", s.meet_pubsub_topic),
                ("MEET_PUBSUB_SUBSCRIPTION", s.meet_pubsub_subscription),
                ("MEET_ORGANIZER_USER_ID", s.meet_organizer_user_id),
                ("MEET_RECORDINGS_FOLDER_ID", s.meet_recordings_folder_id),
            ]
        return EnvCheck(driver=driver, missing=_missing(pairs))

    async def check(self) -> ProbeResult:
        uses = self._uses()
        if not uses:
            return ProbeResult(state=_dev_state(self._settings))
        s = self._settings
        info = parse_service_account_json(s.google_service_account_json.get_secret_value())
        if info is None or not s.gmail_sender:
            return ProbeResult(state="not_configured")
        scopes = []
        for name in uses:
            scopes.append(ScopeCheck(name=name, ok=await self._try(info, name)))  # type: ignore[arg-type]  # name은 GOOGLE_SCOPES 키
        ok = all(scope.ok for scope in scopes)
        return ProbeResult(
            state="connected" if ok else "error",
            error=None if ok else "delegation_failed",
            scopes=tuple(scopes),
        )

    async def _try(self, info: dict[str, Any], name: str) -> bool:
        detail = f"위임 확인 ({name})"
        try:
            await asyncio.to_thread(
                self._refresh, info, GOOGLE_SCOPES[name], self._settings.gmail_sender
            )
        except Exception as exc:
            if google_failure(exc) is None:
                raise
            report_google(detail, exc)
            return False
        report_google(detail, None)
        return True


def _refresh_delegated(info: dict[str, Any], scope: str, subject: str) -> None:
    from google.auth.transport.requests import Request
    from google.oauth2 import service_account

    credentials = service_account.Credentials.from_service_account_info(  # type: ignore[no-untyped-call]  # google-auth 타입 없음
        info, scopes=[scope], subject=subject
    )
    credentials.refresh(Request())


class AirtableProbe:
    kind = "airtable"

    def __init__(self, settings: Settings, client: AirtableClient | None = None) -> None:
        self._settings = settings
        self._client = client

    def env(self) -> EnvCheck:
        s = self._settings
        return EnvCheck(
            driver=None,
            missing=_missing(
                [
                    ("AIRTABLE_TOKEN", s.airtable_token.get_secret_value()),
                    ("AIRTABLE_BASE_ID", s.airtable_base_id),
                    ("AIRTABLE_STUDENT_TABLE_ID", s.airtable_student_table_id),
                    ("AIRTABLE_BOOTCAMP_TABLE_ID", s.airtable_bootcamp_table_id),
                ]
            ),
        )

    async def check(self) -> ProbeResult:
        s = self._settings
        if not s.airtable_configured:
            return ProbeResult(state="not_configured")
        client = self._client or AirtableClient(
            token=s.airtable_token.get_secret_value(), base_id=s.airtable_base_id
        )
        try:
            await client.first_record_id(s.airtable_student_table_id)
        except ServiceUnavailableError as e:
            return ProbeResult(state="error", error=e.code)
        return ProbeResult(state="connected")


class DataGoKrProbe:
    kind = "data_go_kr"

    def __init__(self, settings: Settings, http: httpx.AsyncClient, clock: Clock) -> None:
        self._settings = settings
        self._http = http
        self._clock = clock

    def env(self) -> EnvCheck:
        s = self._settings
        if s.holiday_driver == "fixed":
            return EnvCheck(driver=s.holiday_driver)
        return EnvCheck(
            driver=s.holiday_driver,
            missing=_missing([("HOLIDAY_API_KEY", s.holiday_api_key.get_secret_value())]),
        )

    async def check(self) -> ProbeResult:
        today = business_date(self._clock.now())
        years = await _holiday_years(today.year)
        if self._settings.holiday_driver == "fixed":
            return ProbeResult(state=_dev_state(self._settings), holiday_years=years)
        source = build_holiday_source(self._settings, self._http)
        if source is None:
            return ProbeResult(state="not_configured", holiday_years=years)
        try:
            await source.fetch_year(today.year)
        except ServiceUnavailableError:
            return ProbeResult(state="error", error="request_failed", holiday_years=years)
        return ProbeResult(state="connected", holiday_years=years)


async def _holiday_years(this_year: int) -> tuple[HolidayYear, ...]:
    repo = TortoisePublicHolidayRepository()
    found = []
    for year in (this_year, this_year + 1):
        sync = await repo.get_sync(year)
        if sync is not None:
            found.append(
                HolidayYear(
                    year=sync.year, holiday_count=sync.holiday_count, synced_at=sync.synced_at
                )
            )
    return tuple(found)


def build_integration_probes(
    settings: Settings, http: httpx.AsyncClient, *, clock: Clock
) -> list[IntegrationProbe]:
    """화면의 카드 순서: Slack · Discord · HRD-Net · Google · Airtable · 공공데이터포털."""
    return [
        SlackProbe(settings, http),
        DiscordProbe(settings, http),
        HrdProbe(settings, http),
        GoogleProbe(settings),
        AirtableProbe(settings),
        DataGoKrProbe(settings, http, clock),
    ]
