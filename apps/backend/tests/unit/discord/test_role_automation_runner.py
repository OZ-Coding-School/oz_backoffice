"""기수 서버 역할부여 실행기 (DB-11a, decisions G21). 원본 봇 test_role_automation을 옮겨서."""

import itertools
import uuid
from datetime import UTC, date, datetime
from typing import Any

import pytest

from app.contexts.discord.application.bot_tasks import TaskCohort
from app.contexts.discord.application.execution_worker import RunInput
from app.contexts.discord.application.role_automation_runner import RoleAutomationRunner
from app.contexts.discord.domain.enums import (
    BotTaskScheduleType,
    BotTaskType,
    ExecutionFailureReason,
)
from app.contexts.discord.domain.executions import Execution
from app.contexts.discord.domain.guilds import (
    ADMINISTRATOR_BIT,
    BASECAMP_ROLE,
    NICKNAME_CHANGE_REQUIRED_ROLE,
    DiscordCallError,
    GuildChannel,
    GuildInfo,
    GuildMember,
    GuildRole,
)
from app.contexts.discord.domain.role_automation import (
    DISCORD_MESSAGE_LIMIT,
    DM_SENT,
    GRANTED,
    LOG_MESSAGE_ID,
    MemberRef,
    RoleUpdateResult,
    RosterUnavailableError,
    build_log_message,
    grant_failure_reason,
    split_message,
)
from app.contexts.discord.domain.run import MemoryCheckpoint, ProgressReporter, RunnerError
from app.contexts.discord.domain.schedule import CohortSchedule, RolePhase
from app.contexts.discord.domain.tasks import BotTask, TaskTarget
from app.shared.time import KST

pytestmark = pytest.mark.unit

GUILD = "1"
BOT = "900"
NOW = datetime(2026, 11, 6, 1, 0, tzinfo=UTC)  # 서울 10시
BASECAMP = CohortSchedule(start_date=date(2026, 11, 20), end_date=date(2027, 4, 30))
COURSE = CohortSchedule(start_date=date(2026, 11, 1), end_date=date(2027, 4, 30))
OUT = CohortSchedule(start_date=date(2026, 9, 1), end_date=date(2027, 2, 28))
_ids = itertools.count(1001)


def _member(name: str, *role_ids: str) -> GuildMember:
    return GuildMember(id=str(next(_ids)), name=name, role_ids=role_ids)


def _members() -> list[GuildMember]:
    return [
        _member("AH_03_홍길동"),
        _member("AH_03_김철수"),
        _member("AH_03_이영희"),  # 명단에 없음
        _member("GM_03_박민수"),  # 다른 과정
        _member("홍길동"),  # 닉네임 규칙 미준수
        _member("AH_03_매니저"),  # 제외 키워드
        _member("AH_03_운영", "60"),  # 제외 역할 (운영진)
        _member("AH_03_관리", "61"),  # 관리자 권한 역할
        _member("OWNER"),  # 서버 소유자
    ]


class FakeDiscord:
    """서버 조회·변경 + 멤버 조회·역할 변경·DM을 함께 흉내 낸다."""

    def __init__(self, members: list[GuildMember], roles: list[GuildRole] | None = None) -> None:
        self.member_list = members
        self.roles_list = [
            GuildRole(GUILD, "@everyone", 0, 0, False),
            GuildRole("60", "운영진", 3, 0, False),
            GuildRole("61", "스태프", 4, ADMINISTRATOR_BIT, False),
            GuildRole("70", "봇", 10, 0, True),
            *(roles or []),
        ]
        self.owner = next((m.id for m in members if m.name == "OWNER"), None)
        self.in_guild = True
        self.channels_list: list[GuildChannel] = []
        self.created_roles: list[str] = []
        self.created_channels: list[dict[str, Any]] = []
        self.sent: list[tuple[str, str]] = []
        self.added: list[tuple[str, str]] = []
        self.removed: list[tuple[str, str]] = []
        self.dms: list[str] = []
        self.add_errors: dict[str, DiscordCallError | Exception] = {}
        self.dm_errors: set[str] = set()

    # 서버
    async def guild(self, guild_id: str) -> GuildInfo | None:
        if not self.in_guild:
            return None
        return GuildInfo(guild_id, "AH 3기", None, None, None, owner_id=self.owner)

    async def roles(self, guild_id: str) -> list[GuildRole]:
        return list(self.roles_list)

    async def create_role(
        self, guild_id: str, payload: dict[str, Any], *, reason: str
    ) -> GuildRole:
        role = GuildRole(str(100 + len(self.roles_list)), payload["name"], 1, 0, False)
        self.roles_list.append(role)
        self.created_roles.append(role.name)
        return role

    async def bot_role_ids(self, guild_id: str) -> list[str]:
        return ["70"]

    async def channels(self, guild_id: str) -> list[GuildChannel]:
        return list(self.channels_list)

    async def create_channel(
        self, guild_id: str, payload: dict[str, Any], *, reason: str
    ) -> GuildChannel:
        channel = GuildChannel(str(800 + len(self.channels_list)), payload["name"], 0, 0, None)
        self.channels_list.append(channel)
        self.created_channels.append(payload)
        return channel

    async def bot_user_id(self) -> str:
        return BOT

    async def send_message(
        self, channel_id: str, content: str, *, role_ids: list[str], user_ids: list[str]
    ) -> str:
        self.sent.append((channel_id, content))
        return f"m{len(self.sent)}"

    # 멤버
    async def members(self, guild_id: str) -> list[GuildMember]:
        return list(self.member_list)

    async def add_member_role(
        self, guild_id: str, user_id: str, role_id: str, *, reason: str
    ) -> None:
        if user_id in self.add_errors:
            raise self.add_errors[user_id]
        self.added.append((user_id, self._role_name(role_id)))

    async def remove_member_role(
        self, guild_id: str, user_id: str, role_id: str, *, reason: str
    ) -> None:
        self.removed.append((user_id, self._role_name(role_id)))

    async def send_direct_message(self, user_id: str, content: str) -> None:
        if user_id in self.dm_errors:
            raise DiscordCallError(403, "Cannot send messages to this user", 50007)
        self.dms.append(user_id)

    def _role_name(self, role_id: str) -> str:
        return next(r.name for r in self.roles_list if r.id == role_id)

    def added_to(self, member: GuildMember) -> list[str]:
        return [name for uid, name in self.added if uid == member.id]


class FakeRoster:
    def __init__(self) -> None:
        self.basecamp = {"홍길동": ["rec1"], "김철수": []}
        self.course: dict[str, list[str]] = {"홍길동": [], "김철수": []}
        self.calls: list[str] = []
        self.marked: list[tuple[str, list[str]]] = []
        self.error: Exception | None = None
        self.mark_error: Exception | None = None

    async def basecamp_students(self, crm_base_id: str, cohort_number: int) -> dict[str, list[str]]:
        self.calls.append(f"basecamp:{crm_base_id}:{cohort_number}")
        if self.error:
            raise self.error
        return self.basecamp

    async def mark_discord_joined(self, crm_base_id: str, record_ids: list[str]) -> None:
        if self.mark_error:
            raise self.mark_error
        self.marked.append((crm_base_id, record_ids))

    async def course_students(self, cohort_id: uuid.UUID) -> dict[str, list[str]]:
        self.calls.append("course")
        return self.course


def _run(
    schedule: CohortSchedule = BASECAMP,
    *,
    dry_run: bool = False,
    notify: bool = False,
    channel_name: str | None = "역할부여-로그",
    channel_id: str | None = None,
    result_disabled: bool = False,
    guild_id: str | None = GUILD,
    crm_base_id: str | None = "appCrmAh000000000",
) -> RunInput:
    cohort = TaskCohort(
        id=uuid.uuid4(),
        bootcamp_id=uuid.uuid4(),
        bootcamp_name="AI 헬스케어",
        bootcamp_code="AH",
        cohort_number=3,
        schedule=schedule,
        discord_guild_id=guild_id,
        crm_base_id=crm_base_id,
    )
    task = BotTask(
        id=1,
        name="역할부여",
        task_type=BotTaskType.ROLE_AUTOMATION,
        schedule_type=BotTaskScheduleType.CRON,
        cron_expression="0 10 * * *",
        result_channel_name=channel_name,
    )
    target = TaskTarget(
        id=5,
        bot_task_id=1,
        cohort_id=cohort.id,
        target_channel_id=channel_id,
        result_disabled=result_disabled,
    )
    execution = Execution.new(
        bot_task_id=1, target_id=5, cohort_id=cohort.id, dry_run=dry_run, notify_nickname=notify
    )
    return RunInput(execution, task, target, cohort, None)


async def _no_sleep(_: float) -> None:
    return None


def _runner(discord: FakeDiscord, roster: FakeRoster) -> RoleAutomationRunner:
    # 테스트에 쓰지 않는 서버 변경 메서드는 흉내 내지 않는다
    return RoleAutomationRunner(
        discord,  # type: ignore[arg-type]
        discord,
        roster,
        now=lambda: NOW,
        sleep=_no_sleep,
    )


async def _call(
    discord: FakeDiscord,
    roster: FakeRoster,
    run: RunInput,
    checkpoint: MemoryCheckpoint | None = None,
) -> dict[str, Any]:
    return await _runner(discord, roster)(run, checkpoint or MemoryCheckpoint())


def _names(result: dict[str, Any], key: str) -> list[str]:
    return [item["name"] for item in result["members"][key]]


# ------------------------------------------------------------------ 시작 검사
async def test_out_of_period_is_skipped() -> None:
    result = await _call(FakeDiscord(_members()), FakeRoster(), _run(OUT, guild_id=None))
    assert result == {"skipped": "out_of_period"}


@pytest.mark.parametrize(
    ("run", "in_guild", "reason"),
    [
        (_run(guild_id=None), True, ExecutionFailureReason.GUILD_NOT_LINKED),
        (_run(), False, ExecutionFailureReason.BOT_NOT_IN_GUILD),
        (_run(crm_base_id=None), True, ExecutionFailureReason.CRM_BASE_ID_MISSING),
    ],
)
async def test_start_failures(
    run: RunInput, in_guild: bool, reason: ExecutionFailureReason
) -> None:
    discord = FakeDiscord(_members())
    discord.in_guild = in_guild
    with pytest.raises(RunnerError) as excinfo:
        await _call(discord, FakeRoster(), run)
    assert excinfo.value.reason is reason


async def test_course_phase_does_not_need_crm_base_id() -> None:
    result = await _call(FakeDiscord(_members()), FakeRoster(), _run(COURSE, crm_base_id=None))
    assert result["granted_count"] == 2


# ------------------------------------------------------------------ 역할 부여
async def test_dry_run_only_calculates_matches() -> None:
    members = _members()
    discord, roster = FakeDiscord(members), FakeRoster()

    result = await _call(discord, roster, _run(dry_run=True, notify=True))

    assert (result["dry_run"], result["grant_role"], result["phase"]) == (
        True,
        BASECAMP_ROLE,
        "BASECAMP",
    )
    assert result["target_count"] == 5
    assert (result["matched_count"], result["granted_count"]) == (2, 0)
    assert (result["unmatched_count"], result["other_cohort_count"]) == (1, 1)
    assert (result["invalid_nickname_count"], result["dm_sent"]) == (1, None)
    assert _names(result, "unmatched") == ["AH_03_이영희"]
    assert _names(result, "other_cohort") == ["GM_03_박민수"]
    assert _names(result, "invalid_nickname") == ["홍길동"]
    assert result["members"]["unmatched"][0]["user_id"] == members[2].id
    assert result["members_truncated"] == {}
    # Discord·Airtable 쓰기 없음
    assert (discord.created_roles, discord.added, discord.dms, discord.sent) == ([], [], [], [])
    assert roster.marked == []


async def test_basecamp_grants_roles_and_posts_result() -> None:
    members = _members()
    discord, roster = FakeDiscord(members), FakeRoster()

    result = await _call(discord, roster, _run(notify=True))

    assert (result["granted_count"], result["dm_sent"], result["airtable_updated"]) == (2, 1, 1)
    assert roster.calls == ["basecamp:appCrmAh000000000:3"]
    assert roster.marked == [("appCrmAh000000000", ["rec1"])]
    assert discord.created_roles == [BASECAMP_ROLE, NICKNAME_CHANGE_REQUIRED_ROLE]
    assert discord.added_to(members[0]) == [BASECAMP_ROLE]
    assert discord.added_to(members[4]) == [NICKNAME_CHANGE_REQUIRED_ROLE]
    assert discord.dms == [members[4].id]
    # 결과 채널이 없으면 일반 멤버에게 보이지 않는 채널로 만들어 보낸다
    [created] = discord.created_channels
    assert created["name"] == "역할부여-로그"
    assert created["permission_overwrites"][0] == {
        "id": GUILD,
        "type": 0,
        "allow": "0",
        "deny": str(1 << 10),
    }
    [(_, message)] = discord.sent
    assert message.startswith("## [2026년 11월 06일 10:00] AH 3기 베이스캠프 역할부여 자동화 내역")


async def test_course_phase_grants_cohort_role_from_students() -> None:
    members = _members()
    discord, roster = FakeDiscord(members), FakeRoster()

    result = await _call(discord, roster, _run(COURSE, channel_name=None))

    assert (result["grant_role"], result["granted_count"]) == ("AH 3기", 2)
    assert result["airtable_updated"] == 0
    assert roster.calls == ["course"]
    assert roster.marked == []
    assert discord.sent == []  # 결과 채널 설정이 없으면 남기지 않는다


async def test_member_with_nickname_role_loses_it_when_granted() -> None:
    nickname = GuildRole("40", NICKNAME_CHANGE_REQUIRED_ROLE, 1, 0, False)
    members = _members()
    members[0] = GuildMember(members[0].id, members[0].name, ("40",))
    discord = FakeDiscord(members, roles=[nickname])

    await _call(discord, FakeRoster(), _run())

    assert discord.removed == [(members[0].id, NICKNAME_CHANGE_REQUIRED_ROLE)]


async def test_no_target_members_skips_result_message() -> None:
    role = GuildRole("41", BASECAMP_ROLE, 1, 0, False)
    discord = FakeDiscord([_member("AH_03_홍길동", "41")], roles=[role])

    result = await _call(discord, FakeRoster(), _run())

    assert result["target_count"] == 0
    assert (discord.sent, discord.created_channels) == ([], [])


async def test_result_goes_to_selected_channel_only() -> None:
    discord = FakeDiscord(_members())
    discord.channels_list.append(GuildChannel("21", "4기-운영로그", 0, 0, None))

    await _call(discord, FakeRoster(), _run(channel_id="21", channel_name=None))

    assert [c for c, _ in discord.sent] == ["21"]
    assert discord.created_channels == []


async def test_missing_selected_channel_or_disabled_skips_result() -> None:
    discord = FakeDiscord(_members())
    result = await _call(discord, FakeRoster(), _run(channel_id="21"))
    assert result["granted_count"] == 2  # 결과 채널이 없어도 역할은 준다
    assert (discord.sent, discord.created_channels) == ([], [])

    disabled = FakeDiscord(_members())
    await _call(disabled, FakeRoster(), _run(result_disabled=True))
    assert disabled.sent == []


async def test_grant_and_dm_failures_are_reported_with_members() -> None:
    members = _members()
    discord = FakeDiscord(members)
    discord.add_errors[members[1].id] = RuntimeError("boom")
    discord.dm_errors.add(members[4].id)

    result = await _call(discord, FakeRoster(), _run(notify=True))

    assert result["grant_failed_count"] == 1
    assert result["members"]["grant_failed"] == [
        {"user_id": members[1].id, "name": "AH_03_김철수", "reason": "UNKNOWN"}
    ]
    assert (result["dm_failed"], _names(result, "dm_failed")) == (1, ["홍길동"])
    message = "".join(content for _, content in discord.sent)
    assert "AH\\_03\\_김철수 (기타 오류)" in message  # 닉네임은 마크다운 이스케이프
    assert "- 역할 부여 실패: 2 (닉네임 컨벤션 미준수 1명 포함)" in message
    assert "닉네임 컨벤션을 지키지 않은 멤버\n  - 홍길동" in message
    assert "닉네임 안내 DM을 받지 못한 멤버\n  - 홍길동" in message


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (DiscordCallError(404, "Unknown Member", 10007), "MEMBER_LEFT"),
        (DiscordCallError(403, "Missing Permissions", 50013), "MISSING_PERMISSIONS"),
        (DiscordCallError(500), "UNKNOWN"),
    ],
)
async def test_grant_failure_reason_from_discord(error: DiscordCallError, expected: str) -> None:
    members = _members()
    discord = FakeDiscord(members)
    discord.add_errors[members[0].id] = error
    result = await _call(discord, FakeRoster(), _run(dry_run=False))
    assert result["members"]["grant_failed"][0]["reason"] == expected


@pytest.mark.parametrize(
    ("status", "code", "bot", "expected"),
    [
        (404, 10007, 10, "MEMBER_LEFT"),
        (403, 50013, 3, "ROLE_HIERARCHY"),
        (403, 50013, 5, "ROLE_HIERARCHY"),
        (403, 50013, 10, "MISSING_PERMISSIONS"),
        (None, None, 10, "UNKNOWN"),
    ],
)
def test_grant_failure_reason(
    status: int | None, code: int | None, bot: int, expected: str
) -> None:
    assert grant_failure_reason(status, code, bot_top_position=bot, role_position=5) == expected


async def test_roster_failure_fails_with_airtable_reason_and_logs() -> None:
    discord, roster = FakeDiscord(_members()), FakeRoster()
    roster.error = RosterUnavailableError("HTTP 401")
    with pytest.raises(RunnerError) as excinfo:
        await _call(discord, roster, _run())
    assert excinfo.value.reason is ExecutionFailureReason.AIRTABLE_API_ERROR
    [(_, message)] = discord.sent
    assert "베이스캠프 역할부여 중 예외가 발생해 작업이 중단되었습니다." in message


async def test_airtable_update_failure_is_counted() -> None:
    discord, roster = FakeDiscord(_members()), FakeRoster()
    roster.mark_error = RuntimeError("down")
    result = await _call(discord, roster, _run())
    assert (result["airtable_updated"], result["airtable_failed"]) == (0, 1)


async def test_member_list_is_truncated_over_limit() -> None:
    result = RoleUpdateResult(
        unmatched=[MemberRef(str(i), f"AH_03_가{i}") for i in range(3)]
    ).summary(limit=1)
    assert (result["unmatched_count"], len(result["members"]["unmatched"])) == (3, 1)
    assert result["members_truncated"] == {"unmatched": 2}


def test_split_message_keeps_chunks_within_limit() -> None:
    line = "x" * 1500
    chunks = split_message(f"{line}\n{line}\n{'y' * (DISCORD_MESSAGE_LIMIT + 10)}")
    assert chunks == [line, line, "y" * DISCORD_MESSAGE_LIMIT]
    assert split_message("a\nb") == ["a\nb"]


def test_log_message_lists_reason_for_grant_failure() -> None:
    result = RoleUpdateResult(
        target_count=1, grant_failed=[MemberRef("1", "AH_03_가나", "ROLE_HIERARCHY")]
    )
    message = build_log_message("AH 3기", RolePhase.COURSE, "AH 3기", result, NOW.astimezone(KST))
    assert (
        "역할 부여에 실패한 멤버\n  - AH\\_03\\_가나 (봇 역할이 부여할 역할보다 아래에 있음)"
        in (message)
    )
    assert "에어테이블" not in message  # 과정-기수는 '디코' 줄 없음


# ------------------------------------------------------------------ 이어서 실행
async def test_resume_merges_previous_grants_and_skips_sent_dm_and_log() -> None:
    basecamp = GuildRole("41", BASECAMP_ROLE, 1, 0, False)
    members = _members()
    hong, invalid = members[0], members[4]
    members[0] = GuildMember(hong.id, hong.name, ("41",))  # 이전 시도에서 역할을 받음
    discord, roster = FakeDiscord(members, roles=[basecamp]), FakeRoster()
    checkpoint = MemoryCheckpoint(attempt=2)
    await checkpoint.add(GRANTED, hong.id, "AH_03_홍길동")
    await checkpoint.add(DM_SENT, invalid.id)
    await checkpoint.set(LOG_MESSAGE_ID, "321")

    result = await _call(discord, roster, _run(notify=True), checkpoint)

    assert discord.added_to(members[0]) == []
    assert discord.added_to(members[1]) == [BASECAMP_ROLE]  # 김철수만 새로
    assert discord.dms == []  # 이미 DM을 보냄
    assert (result["target_count"], result["matched_count"], result["granted_count"]) == (5, 2, 2)
    assert result["dm_sent"] == 1
    assert roster.marked == [("appCrmAh000000000", ["rec1"])]  # 이전 시도 홍길동도 '디코' 체크
    assert discord.sent == []  # 결과 메시지는 이미 보냄
    assert await checkpoint.members(GRANTED) == {
        hong.id: "AH_03_홍길동",
        members[1].id: "AH_03_김철수",
    }


async def test_records_progress_and_result_log_message() -> None:
    members = _members()
    discord = FakeDiscord(members)
    discord.dm_errors.add(members[4].id)
    stages: list[str] = []

    async def send(stage: str, done: int | None, total: int | None) -> None:
        stages.append(stage)

    checkpoint = MemoryCheckpoint(progress=ProgressReporter(send))
    await _call(discord, FakeRoster(), _run(notify=True), checkpoint)

    assert list(dict.fromkeys(stages)) == [
        "FETCH_ROSTER",
        "APPLY_ROLES",
        "UPDATE_AIRTABLE",
        "NOTIFY_DM",
        "RESULT_LOG",
    ]
    assert set(await checkpoint.members(GRANTED)) == {members[0].id, members[1].id}
    assert await checkpoint.members(DM_SENT) == {}  # 실패한 DM은 남기지 않는다
    assert await checkpoint.get(LOG_MESSAGE_ID) == "m1"
