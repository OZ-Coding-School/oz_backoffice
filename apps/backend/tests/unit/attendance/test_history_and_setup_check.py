"""설정 변경 이력 요약과 설정 점검 (AT-3b, decisions T29)."""

import uuid
from collections.abc import Collection
from dataclasses import dataclass, field
from datetime import UTC, date, datetime

import pytest

from app.contexts.attendance.application.connection import DriverState, SlackStatus
from app.contexts.attendance.application.history import (
    CHANNEL_ACTION,
    AttendanceHistoryService,
    summarize,
)
from app.contexts.attendance.application.settings_service import (
    AlertStaff,
    AlertStaffMember,
    AttendanceCohort,
    BootcampCohort,
    snapshot,
)
from app.contexts.attendance.application.setup_check import AttendanceSetupChecker
from app.contexts.attendance.domain.messaging import DirectoryChannel, MessagingError
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.audit.application.queries import AuditQueries
from app.contexts.audit.application.recorder import AuditRecorder
from app.core.clock import FixedClock
from app.shared.errors import NotFoundError
from tests.fakes.audit import InMemoryAuditLogRepository

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 10, 1, 0, tzinfo=UTC)
COHORT = uuid.uuid4()
BOOTCAMP = uuid.uuid4()


class FakeSettingsRepo:
    def __init__(self, settings: AttendanceSettings | None = None) -> None:
        self.settings = settings

    async def get_by_cohort(self, cohort_id: uuid.UUID) -> AttendanceSettings | None:
        return self.settings

    async def list_by_cohorts(self, cohort_ids: Collection[uuid.UUID]) -> list[AttendanceSettings]:
        return []

    async def lock_by_cohort(self, cohort_id: uuid.UUID) -> AttendanceSettings | None:
        return self.settings

    async def add(self, settings: AttendanceSettings) -> None:
        self.settings = settings

    async def save(self, settings: AttendanceSettings) -> None:
        self.settings = settings


def member(name: str, slack: str | None) -> AlertStaffMember:
    return AlertStaffMember(employee_id=uuid.uuid4(), name=name, slack_member_id=slack)


@dataclass
class FakeDirectory:
    alert_channel: str | None = "C0ALERT001"
    guild: str | None = None
    staff: AlertStaff = field(default_factory=AlertStaff)
    exists: bool = True

    async def cohort(self, cohort_id: uuid.UUID) -> AttendanceCohort | None:
        if not self.exists:
            return None
        return AttendanceCohort(
            cohort_id=cohort_id,
            bootcamp_id=BOOTCAMP,
            slack_channel_id=self.alert_channel,
            discord_guild_id=self.guild,
        )

    async def alert_staff(self, cohort_id: uuid.UUID) -> AlertStaff:
        return self.staff

    async def bootcamp_channel(self, bootcamp_id: uuid.UUID) -> str | None:
        return self.alert_channel

    async def bootcamp_cohort_ids(self, bootcamp_id: uuid.UUID) -> set[uuid.UUID]:
        return {COHORT}

    async def bootcamp_cohorts(self, bootcamp_id: uuid.UUID) -> list[BootcampCohort]:
        return []

    async def set_bootcamp_channel(
        self, bootcamp_id: uuid.UUID, channel_id: str | None, *, actor_id: uuid.UUID
    ) -> None:
        self.alert_channel = channel_id


# ---------------------------------------------------------------- 이력 요약
def test_summarize_first_save_compares_with_defaults() -> None:
    default = snapshot(AttendanceSettings(cohort_id=COHORT))
    saved = AttendanceSettings(cohort_id=COHORT).changed(
        {
            "zep_log_channel_id": "C0ZEPLOG01",
            "entry_minute": 9 * 60,
            "exit_minute": 24 * 60,
            "class_days": (1, 3, 5),
            "closed_days": (date(2026, 12, 25), date(2026, 12, 24)),
            "break_limit_minutes": 30,
            "student_dm_enabled": True,
        }
    )
    changes = {c.field: c for c in summarize(None, snapshot(saved), baseline=default)}
    assert (changes["entry_minute"].label, changes["entry_minute"].before) == ("일정 시작", "10:00")
    assert changes["entry_minute"].after == "09:00"
    assert changes["exit_minute"].after == "24:00"
    assert changes["class_days"].after == "월, 수, 금"
    assert changes["closed_days"].after == "2026-12-24, 2026-12-25"
    limit = changes["break_limit_minutes"]
    assert (limit.label, limit.before, limit.after) == ("1회 휴식 제한", "20분", "30분")
    assert (changes["zep_log_channel_id"].before, changes["zep_log_channel_id"].after) == (
        None,
        "C0ZEPLOG01",
    )
    dm = changes["student_dm_enabled"]
    assert (dm.label, dm.before, dm.after) == ("수강생 DM", "꺼짐", "켜짐")
    assert "revision" not in changes
    assert "lunch_start_minute" not in changes  # 같으면 빼고


def test_summarize_status_switches_and_closed_days_overflow() -> None:
    before = {"status": "RUNNING", "monitoring_enabled": True, "closed_days": []}
    after = {
        "status": "PAUSED",
        "monitoring_enabled": False,
        "closed_days": ["2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04", "2026-12-05"],
    }
    changes = {c.field: c for c in summarize(before, after, baseline={})}
    assert (changes["status"].before, changes["status"].after) == ("감시 중", "중지")
    assert (changes["monitoring_enabled"].before, changes["monitoring_enabled"].after) == (
        "켜짐",
        "꺼짐",
    )
    assert changes["closed_days"].before == "없음"
    assert changes["closed_days"].after == "2026-12-01, 2026-12-02, 2026-12-03 외 2일"


# ---------------------------------------------------------------- 이력 조회
async def test_history_merges_settings_and_alert_channel_with_cursor() -> None:
    logs = InMemoryAuditLogRepository()
    recorder = AuditRecorder(logs, FixedClock(NOW))
    settings = AttendanceSettings(cohort_id=COHORT)
    actor = uuid.uuid4()
    started = settings.changed({"zep_log_channel_id": "C0ZEPLOG01"})
    await recorder.record(
        actor_user_id=actor,
        action="attendance.settings.update",
        target_type="attendance_settings",
        target_id=settings.id,
        after=snapshot(started),
    )
    await recorder.record(
        actor_user_id=actor,
        action=CHANNEL_ACTION,
        target_type="bootcamp",
        target_id=BOOTCAMP,
        before={"name": "과정", "attendance_slack_channel_id": None},
        after={"name": "과정", "attendance_slack_channel_id": "C0ALERT001"},
    )
    await recorder.record(  # 다른 과정 기록은 빠진다
        actor_user_id=actor,
        action="academy.bootcamp.update",
        target_type="bootcamp",
        target_id=BOOTCAMP,
    )
    await recorder.record(  # 감시 켜기를 없애기 전(T53) 운영 상태 기록도 그대로 보인다
        actor_user_id=actor,
        action="attendance.settings.status",
        target_type="attendance_settings",
        target_id=settings.id,
        before={**snapshot(started), "status": "RUNNING"},
        after={**snapshot(started), "status": "ARCHIVED"},
    )
    service = AttendanceHistoryService(
        settings=FakeSettingsRepo(started), directory=FakeDirectory(), audit=AuditQueries(logs)
    )

    first = await service.page(COHORT, limit=2)
    assert [e.kind for e in first.items] == ["status", "alert_channel"]
    assert first.next_before == first.items[-1].id
    channel = first.items[1]
    assert channel.after == {"attendance_slack_channel_id": "C0ALERT001"}  # 과정의 다른 칸은 숨김
    assert [(c.label, c.before, c.after) for c in channel.changes] == [
        ("과정 알림 채널", None, "C0ALERT001")
    ]
    assert first.items[0].changes[0].after == "보관"

    rest = await service.page(COHORT, limit=2, before=first.next_before)
    assert [e.kind for e in rest.items] == ["update"]
    assert rest.next_before is None
    assert [c.field for c in rest.items[0].changes] == ["zep_log_channel_id"]


async def test_history_before_first_save_shows_only_bootcamp_and_404() -> None:
    logs = InMemoryAuditLogRepository()
    service = AttendanceHistoryService(
        settings=FakeSettingsRepo(), directory=FakeDirectory(), audit=AuditQueries(logs)
    )
    assert (await service.page(COHORT)).items == ()
    missing = AttendanceHistoryService(
        settings=FakeSettingsRepo(),
        directory=FakeDirectory(exists=False),
        audit=AuditQueries(logs),
    )
    with pytest.raises(NotFoundError):
        await missing.page(COHORT)


# ---------------------------------------------------------------- 설정 점검
@dataclass
class FakeProbe:
    slack: SlackStatus = field(
        default_factory=lambda: SlackStatus(
            state="connected", team_name="오즈", bot_name="zep-bot", team_matches=True
        )
    )
    channels: dict[str, DirectoryChannel] = field(default_factory=dict)
    channel_error: str | None = None
    discord: DriverState = "ready"
    guilds: dict[str, str] = field(default_factory=dict)

    async def slack_status(self) -> SlackStatus:
        return self.slack

    @property
    def discord_state(self) -> DriverState:
        return self.discord

    async def slack_channel(self, channel_id: str) -> DirectoryChannel | None:
        if self.channel_error:
            raise MessagingError(self.channel_error)
        return self.channels.get(channel_id)

    async def discord_guild_name(self, guild_id: str) -> str | None:
        return self.guilds.get(guild_id)


def checker(
    probe: FakeProbe, directory: FakeDirectory, settings: AttendanceSettings | None = None
) -> AttendanceSetupChecker:
    return AttendanceSetupChecker(
        settings=FakeSettingsRepo(settings), directory=directory, probe=probe
    )


async def test_setup_check_all_ok() -> None:
    probe = FakeProbe(
        channels={
            "C0ZEPLOG01": DirectoryChannel(id="C0ZEPLOG01", name="zep-log"),
            "C0ALERT001": DirectoryChannel(id="C0ALERT001", name="출결-알림"),
        },
        guilds={"111": "헬스케어 7기"},
    )
    directory = FakeDirectory(
        guild="111",
        staff=AlertStaff(assistants=(member("조교", "U1"),), managers=(member("매니저", "U2"),)),
    )
    settings = AttendanceSettings(cohort_id=COHORT).changed(
        {"zep_log_channel_id": "C0ZEPLOG01", "student_dm_enabled": True}
    )
    checks = await checker(probe, directory, settings).check(COHORT)
    assert [(c.key, c.state, c.detail) for c in checks] == [
        ("slack", "ok", "zep-bot · 오즈"),
        ("zep_log_channel", "ok", "#zep-log"),
        ("alert_channel", "ok", "#출결-알림"),
        ("alert_staff", "ok", "조교 1명 · 매니저 1명"),
        ("discord_guild", "ok", "헬스케어 7기"),
    ]


async def test_setup_check_errors() -> None:
    probe = FakeProbe(
        channels={
            "C0ALERT001": DirectoryChannel(id="C0ALERT001", name="출결-알림", is_member=False)
        },
    )
    directory = FakeDirectory(
        staff=AlertStaff(assistants=(member("김조교", None),), managers=(member("박매니저", None),))
    )
    settings = AttendanceSettings(cohort_id=COHORT).changed({"student_dm_enabled": True})
    checks = {c.key: c for c in await checker(probe, directory, settings).check(COHORT)}
    assert checks["zep_log_channel"].state == "error"
    assert checks["zep_log_channel"].detail == "채널을 지정하지 않았습니다."
    assert checks["alert_channel"].detail == "#출결-알림에 봇이 없습니다. 채널에 봇을 초대하세요."
    assert checks["alert_staff"].detail == "Slack 멤버 ID가 없는 담당: 김조교, 박매니저"
    assert checks["discord_guild"].detail == "기수 디스코드 서버가 연결되어 있지 않습니다."


async def test_setup_check_unknown_channel_and_api_failure() -> None:
    settings = AttendanceSettings(cohort_id=COHORT).changed({"zep_log_channel_id": "C0ZEPLOG01"})
    checks = await checker(FakeProbe(), FakeDirectory(), settings).check(COHORT)
    assert checks[1].detail.startswith("채널을 찾을 수 없습니다.")
    assert checks[3].detail == "기수 담당 조교가 없습니다. 담당자를 지정하세요."
    assert checks[4].state == "skipped"  # Discord DM을 쓰지 않음

    failing = await checker(
        FakeProbe(channel_error="missing_scope"), FakeDirectory(), settings
    ).check(COHORT)
    assert failing[1].detail == "채널을 확인하지 못했습니다 (missing_scope)."


@pytest.mark.parametrize(
    ("status", "state", "detail"),
    [
        (
            SlackStatus(state="console"),
            "skipped",
            "개발용 설정(console)이라 Slack을 확인하지 않습니다.",
        ),
        (SlackStatus(state="not_configured"), "error", "Slack 봇 토큰이 설정되어 있지 않습니다."),
        (
            SlackStatus(state="error", error="invalid_auth"),
            "error",
            "Slack에 연결하지 못했습니다 (invalid_auth).",
        ),
        (
            SlackStatus(state="connected", team_name="다른곳", team_matches=False),
            "error",
            "다른 워크스페이스(다른곳)의 봇입니다. 봇 토큰을 확인하세요.",
        ),
    ],
)
async def test_setup_check_slack_not_ready_skips_channels(
    status: SlackStatus, state: str, detail: str
) -> None:
    settings = AttendanceSettings(cohort_id=COHORT).changed({"zep_log_channel_id": "C0ZEPLOG01"})
    checks = await checker(FakeProbe(slack=status), FakeDirectory(), settings).check(COHORT)
    assert (checks[0].state, checks[0].detail) == (state, detail)
    assert checks[1].state == checks[2].state == "skipped"


@pytest.mark.parametrize(
    ("discord", "guilds", "state", "detail"),
    [
        ("console", {}, "skipped", "개발용 설정(console)이라 Discord를 확인하지 않습니다."),
        ("not_configured", {}, "error", "Discord 봇 토큰이 설정되어 있지 않습니다."),
        ("ready", {}, "error", "봇이 기수 서버에 없습니다."),
    ],
)
async def test_setup_check_discord_states(
    discord: DriverState, guilds: dict[str, str], state: str, detail: str
) -> None:
    settings = AttendanceSettings(cohort_id=COHORT).changed({"student_dm_enabled": True})
    probe = FakeProbe(discord=discord, guilds=guilds)
    checks = await checker(probe, FakeDirectory(guild="111"), settings).check(COHORT)
    assert (checks[4].state, checks[4].detail) == (state, detail)
