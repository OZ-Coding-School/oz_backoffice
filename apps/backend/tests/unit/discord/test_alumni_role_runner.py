"""수료생 서버 역할부여 실행기 (DB-11b, decisions G11·G22).

원본 봇 test_alumni_role_automation을 옮겨서.
"""

import uuid
from datetime import date
from typing import Any

import pytest

from app.contexts.discord.application.alumni_role_runner import AlumniRoleAutomationRunner
from app.contexts.discord.application.execution_worker import RunInput
from app.contexts.discord.domain.alumni_roles import (
    GraduateRow,
    add_months,
    build_log_message,
    count_alumni_roles,
    course_role_name,
    employment_finished,
    graduates_by_nickname,
)
from app.contexts.discord.domain.enums import (
    BotTaskScheduleType,
    BotTaskType,
    DiscordGuildType,
    ExecutionFailureReason,
)
from app.contexts.discord.domain.executions import Execution
from app.contexts.discord.domain.guilds import DiscordCallError, GuildRole
from app.contexts.discord.domain.role_automation import (
    DM_SENT,
    GRANTED,
    LOG_MESSAGE_ID,
    MemberRef,
    RoleUpdateResult,
)
from app.contexts.discord.domain.run import MemoryCheckpoint, ProgressReporter, RunnerError
from app.contexts.discord.domain.tasks import BotTask
from app.shared.time import KST
from tests.unit.discord.test_role_automation_runner import NOW, FakeDiscord, _member, _no_sleep

pytestmark = pytest.mark.unit

GUILD = "1"
TODAY = NOW.astimezone(KST).date()  # 2026-11-06
IN_PROGRESS_END = date(2026, 8, 31)  # + 6개월 = 2027-02-28 → 집중반
FINISHED_END = date(2026, 1, 31)  # + 6개월 = 2026-07-31 → 도약반
ROWS = [
    GraduateRow("AH", 6, "홍길동", IN_PROGRESS_END),
    GraduateRow("PD", 3, "김철수", FINISHED_END),
    GraduateRow("AH", 6, "이영희", FINISHED_END),
    GraduateRow("", 1, "박민수", FINISHED_END),  # 과정 코드 없음
    GraduateRow("AH", 6, " ", IN_PROGRESS_END),  # 빈 이름
]


class FakeRoster:
    def __init__(self, rows: list[GraduateRow] | None = None) -> None:
        self.rows = ROWS if rows is None else rows

    async def graduates(self) -> list[GraduateRow]:
        return self.rows


def _role(role_id: str, name: str) -> GuildRole:
    return GuildRole(role_id, name, 1, 0, False)


def _run(
    *,
    dry_run: bool = False,
    notify: bool = False,
    guild_id: str | None = GUILD,
    channel_name: str | None = "수료생-역할-로그",
) -> RunInput:
    task = BotTask(
        id=2,
        name="수료생 역할부여",
        task_type=BotTaskType.ROLE_AUTOMATION,
        target_type=DiscordGuildType.ALUMNI,
        schedule_type=BotTaskScheduleType.CRON,
        cron_expression="0 10 * * *",
        result_channel_name=channel_name,
        guild_id=uuid.uuid4(),
    )
    execution = Execution.new(bot_task_id=2, dry_run=dry_run, notify_nickname=notify)
    return RunInput(execution, task, None, None, guild_id)


async def _call(
    discord: FakeDiscord,
    run: RunInput,
    checkpoint: MemoryCheckpoint | None = None,
    roster: FakeRoster | None = None,
) -> dict[str, Any]:
    runner = AlumniRoleAutomationRunner(
        discord,  # type: ignore[arg-type]  # 쓰지 않는 서버 변경 메서드는 흉내 내지 않는다
        discord,
        roster or FakeRoster(),
        now=lambda: NOW,
        sleep=_no_sleep,
    )
    return await runner(run, checkpoint or MemoryCheckpoint())


def _names(result: dict[str, Any], key: str) -> list[str]:
    return [m["name"] for m in result["members"][key]]


def test_graduates_by_nickname_and_employment_period() -> None:
    graduates = graduates_by_nickname(ROWS, TODAY)
    assert set(graduates) == {"AH_06_홍길동", "PD_03_김철수", "AH_06_이영희"}
    assert graduates["AH_06_홍길동"].finished is False
    assert graduates["PD_03_김철수"].finished is True
    assert course_role_name("AH") == "AH 수료생"
    assert add_months(date(2026, 8, 31), 6) == date(2027, 2, 28)  # 말일로 맞춘다
    assert add_months(date(2026, 1, 31), 13) == date(2027, 2, 28)
    assert employment_finished(date(2026, 5, 6), date(2026, 11, 6)) is False  # 당일까지는 산정 중
    assert employment_finished(date(2026, 5, 6), date(2026, 11, 7)) is True


async def test_grants_course_and_status_roles_and_removes_old_roles() -> None:
    roles = [
        _role("20", "대기자"),
        _role("21", "헬스케어"),
        _role("22", "도약반"),
        _role("23", "AH 6기 수료생"),
        _role("24", "운영자"),
    ]
    hong = _member("AH_06_홍길동", "20", "21", "22", "23")
    kim = _member("PD_03_김철수")
    manager = _member("운영 테스터", "24")
    discord = FakeDiscord([hong, kim, manager], roles=roles)

    result = await _call(discord, _run())

    assert discord.added_to(hong) == ["수료생", "AH 수료생", "집중반"]
    assert {name for uid, name in discord.removed if uid == hong.id} == {
        "헬스케어",
        "도약반",
        "AH 6기 수료생",
    }  # 대기자 역할은 떼지 않는다 (G11)
    assert discord.added_to(kim) == ["수료생", "PD 수료생", "도약반"]
    assert discord.added_to(manager) == []
    assert (result["target_count"], result["matched_count"], result["granted_count"]) == (2, 2, 2)
    assert result["roster_count"] == 3
    assert discord.created_roles == ["수료생", "AH 수료생", "집중반", "PD 수료생"]  # 한 번씩
    [(_, message)] = discord.sent
    assert message.startswith("## [2026년 11월 06일 10:00] 수료생 역할 업데이트 내역")
    # 대시보드 수료생 현황: 실행 후 역할 기준
    # (대기자 역할이 남아 있어도 상태 역할이 있으면 대기 아님)
    assert result["role_counts"] == {"graduate": 2, "in_progress": 1, "finished": 1, "waiting": 0}
    assert result["course_counts"] == [
        {"course_code": "AH", "graduate": 1, "in_progress": 1, "finished": 0},
        {"course_code": "PD", "graduate": 1, "in_progress": 0, "finished": 1},
    ]


async def test_dry_run_does_not_write_and_reports_members() -> None:
    unmatched, invalid, hong = _member("AH_06_없는사람"), _member("홍길동"), _member("AH_06_홍길동")
    discord = FakeDiscord([hong, unmatched, invalid])

    result = await _call(discord, _run(dry_run=True, notify=True))

    assert (discord.added, discord.dms, discord.created_roles, discord.sent) == ([], [], [], [])
    assert result["matched_count"] == 1
    assert _names(result, "unmatched") == ["AH_06_없는사람"]
    assert _names(result, "invalid_nickname") == ["홍길동"]
    # dry run도 실행 후 예상 상태로 센다 (부여 예정인 홍길동은 수료생)
    assert (result["role_counts"]["graduate"], result["role_counts"]["waiting"]) == (1, 2)


async def test_notify_sends_dm_to_invalid_nicknames() -> None:
    invalid, failing = _member("홍길동"), _member("김철수")
    discord = FakeDiscord([invalid, failing])
    discord.dm_errors.add(failing.id)

    result = await _call(discord, _run(notify=True))

    assert discord.dms == [invalid.id]
    assert result["dm_sent"] == 1
    assert _names(result, "dm_failed") == ["김철수"]


async def test_guild_missing_or_bot_not_in_guild_fails() -> None:
    with pytest.raises(RunnerError) as missing:
        await _call(FakeDiscord([]), _run(guild_id=None))
    assert missing.value.reason is ExecutionFailureReason.GUILD_NOT_LINKED
    discord = FakeDiscord([])
    discord.in_guild = False
    with pytest.raises(RunnerError) as outside:
        await _call(discord, _run())
    assert outside.value.reason is ExecutionFailureReason.BOT_NOT_IN_GUILD


def test_log_message_lists_failed_members_by_reason() -> None:
    result = RoleUpdateResult(
        target_count=5,
        matched=["AH_06_홍길동", "PD_03_김철수"],
        granted=["AH_06_홍길동"],
        grant_failed=[MemberRef("1", "PD_03_김철수", "ROLE_HIERARCHY")],
        unmatched=[MemberRef("2", "AH_06_없는_사람")],
        invalid_nickname=[MemberRef("3", "홍길동"), MemberRef("4", "테스터")],
        dm_sent=1,
        dm_failed=[MemberRef("4", "테스터")],
    )
    message = build_log_message(result, NOW.astimezone(KST))
    assert "- 역할 변경 실패: 1" in message
    assert (
        "- 역할 변경에 실패한 멤버\n  - PD\\_03\\_김철수 (봇 역할이 부여할 역할보다 아래에 있음)"
        in message
    )
    assert "- 수료생 명단에서 찾을 수 없는 멤버\n  - AH\\_06\\_없는\\_사람" in message
    assert "- 닉네임 컨벤션을 지키지 않은 멤버\n  - 홍길동\n  - 테스터" in message
    assert "- 닉네임 안내 DM을 받지 못한 멤버\n  - 테스터" in message
    assert "다른 과정-기수" not in message


async def test_counts_only_members_needing_changes_and_skips_log() -> None:
    roles = [_role("30", "수료생"), _role("31", "AH 수료생"), _role("32", "집중반")]
    done = _member("AH_06_홍길동", "30", "31", "32")  # 이미 맞음
    left = _member("BE_01_테스터", "30")  # 명단에 없어도 이미 수료생이면 대상 아님
    discord = FakeDiscord([done, left], roles=roles)

    result = await _call(discord, _run())

    assert (result["target_count"], result["matched_count"], result["granted_count"]) == (0, 0, 0)
    assert result["members"]["unmatched"] == []
    assert (discord.added, discord.sent) == ([], [])


async def test_excludes_owner_admin_and_nickname_keywords() -> None:
    admin = _member("홍길동", "61")  # 관리자 권한 역할 (FakeDiscord 기본 역할)
    mentor = _member("김철수 멘토")
    owner = _member("OWNER")
    newcomer = _member("이영희")
    discord = FakeDiscord([admin, mentor, owner, newcomer])

    result = await _call(discord, _run(dry_run=True))

    assert result["target_count"] == 1
    assert _names(result, "invalid_nickname") == ["이영희"]


async def test_grant_failure_keeps_original_roles_in_counts() -> None:
    hong = _member("AH_06_홍길동")
    discord = FakeDiscord([hong])
    discord.add_errors[hong.id] = DiscordCallError(403, "Missing Permissions", 50013)

    result = await _call(discord, _run())

    assert result["members"]["grant_failed"] == [
        {"user_id": hong.id, "name": "AH_06_홍길동", "reason": "MISSING_PERMISSIONS"}
    ]  # 봇 역할(10)이 부여할 역할(1)보다 위라 계층 문제가 아니다
    assert result["role_counts"]["graduate"] == 0


def test_count_alumni_roles_counts_roles_and_courses() -> None:
    counts = count_alumni_roles(
        [
            {"수료생", "AH 수료생", "도약반"},
            {"수료생", "AH 수료생", "집중반"},
            {"대기자"},
            set(),
            {
                "수료생",
                "GM 수료생",
                "도약반",
                "AH 6기 수료생",
            },  # 예전 기수 역할은 과정으로 세지 않음
        ]
    )
    assert counts["role_counts"] == {"graduate": 3, "in_progress": 1, "finished": 2, "waiting": 2}
    assert counts["course_counts"] == [
        {"course_code": "AH", "graduate": 2, "in_progress": 1, "finished": 1},
        {"course_code": "GM", "graduate": 1, "in_progress": 0, "finished": 1},
    ]


async def test_resume_merges_previous_changes_and_skips_sent_dm_and_log() -> None:
    roles = [_role("30", "수료생"), _role("31", "AH 수료생"), _role("32", "집중반")]
    hong = _member("AH_06_홍길동", "30", "31", "32")  # 이전 시도에서 역할을 바꿈
    kim, invalid = _member("PD_03_김철수"), _member("테스터")
    discord = FakeDiscord([hong, kim, invalid], roles=roles)
    checkpoint = MemoryCheckpoint(attempt=2)
    await checkpoint.add(GRANTED, hong.id, "AH_06_홍길동")
    await checkpoint.add(DM_SENT, invalid.id)
    await checkpoint.set(LOG_MESSAGE_ID, "321")

    result = await _call(discord, _run(notify=True), checkpoint)

    assert discord.added_to(hong) == []
    assert discord.added_to(kim) == ["수료생", "PD 수료생", "도약반"]
    assert discord.dms == []
    assert (result["target_count"], result["matched_count"], result["granted_count"]) == (3, 2, 2)
    assert result["dm_sent"] == 1
    assert discord.sent == []
    assert result["role_counts"]["graduate"] == 2
    assert set(await checkpoint.members(GRANTED)) == {hong.id, kim.id}


async def test_records_stages_and_dm_sent_members() -> None:
    invalid = _member("테스터")
    discord = FakeDiscord([_member("AH_06_홍길동"), invalid])
    stages: list[str] = []

    async def send(stage: str, done: int | None, total: int | None) -> None:
        stages.append(stage)

    checkpoint = MemoryCheckpoint(progress=ProgressReporter(send))
    await _call(discord, _run(notify=True), checkpoint)

    assert list(dict.fromkeys(stages)) == ["FETCH_ROSTER", "APPLY_ROLES", "NOTIFY_DM", "RESULT_LOG"]
    assert await checkpoint.members(DM_SENT) == {invalid.id: ""}
    assert await checkpoint.get(LOG_MESSAGE_ID) == "m1"
