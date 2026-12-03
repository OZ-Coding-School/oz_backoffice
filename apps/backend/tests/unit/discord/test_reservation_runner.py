"""예약 메시지 실행기 (DB-7b, decisions G12·G16). 원본 봇 test_reservation_message를 옮겨서."""

import uuid
from datetime import UTC, date, datetime
from typing import Any

import pytest

from app.contexts.discord.application.bot_tasks import TaskCohort
from app.contexts.discord.application.execution_worker import RunInput
from app.contexts.discord.application.reservation_runner import ReservationMessageRunner
from app.contexts.discord.domain.enums import (
    BotTaskScheduleType,
    BotTaskType,
    ExecutionFailureReason,
)
from app.contexts.discord.domain.executions import Execution
from app.contexts.discord.domain.guilds import (
    DiscordCallError,
    GuildChannel,
    GuildInfo,
    GuildRole,
)
from app.contexts.discord.domain.run import MemoryCheckpoint, ProgressReporter, RunnerError
from app.contexts.discord.domain.schedule import CohortSchedule
from app.contexts.discord.domain.tasks import BotTask, TaskTarget

pytestmark = pytest.mark.unit

GUILD = "1"
BOT = "900"
NOW = datetime(2026, 11, 6, 1, 0, tzinfo=UTC)


class FakeDiscord:
    def __init__(self) -> None:
        self.channels_list = [GuildChannel("10", "공지", 0, 0, None)]
        self.roles_list = [
            GuildRole(GUILD, "@everyone", 0, 0, False),
            GuildRole("50", "AH 3기", 1, 0, False),
            GuildRole("51", "운영진", 2, 0, False),
            GuildRole("52", "운영진", 3, 0, False),  # 같은 이름 둘 → 글자로
        ]
        self.in_guild = True
        self.sent: list[dict[str, Any]] = []
        self.created: list[str] = []
        self.history: list[tuple[str, str, str]] = []
        self.create_error: DiscordCallError | None = None
        self.send_error: DiscordCallError | None = None
        self.history_error: DiscordCallError | None = None

    async def guild(self, guild_id: str) -> GuildInfo | None:
        return GuildInfo(guild_id, "서버", None, None, None) if self.in_guild else None

    async def channels(self, guild_id: str) -> list[GuildChannel]:
        return list(self.channels_list)

    async def roles(self, guild_id: str) -> list[GuildRole]:
        return list(self.roles_list)

    async def create_channel(
        self, guild_id: str, payload: dict[str, Any], *, reason: str
    ) -> GuildChannel:
        if self.create_error:
            raise self.create_error
        channel = GuildChannel("20", payload["name"], payload["type"], 0, None)
        self.channels_list.append(channel)
        self.created.append(payload["name"])
        return channel

    async def bot_user_id(self) -> str:
        return BOT

    async def send_message(
        self, channel_id: str, content: str, *, role_ids: list[str], user_ids: list[str]
    ) -> str:
        if self.send_error:
            raise self.send_error
        self.sent.append(
            {"channel": channel_id, "content": content, "roles": role_ids, "users": user_ids}
        )
        return "777"

    async def recent_messages(
        self, channel_id: str, *, after: datetime, limit: int
    ) -> list[tuple[str, str, str]]:
        if self.history_error:
            raise self.history_error
        return self.history


def _run(
    body: str | None = "<@&role:AH 3기> 만족도 조사",
    *,
    channel_name: str = "공지",
    channel_id: str | None = None,
    guild_id: str | None = GUILD,
    mention_users: list[str] | None = None,
) -> RunInput:
    cohort = TaskCohort(
        id=uuid.uuid4(),
        bootcamp_id=uuid.uuid4(),
        bootcamp_name="AI 헬스케어",
        bootcamp_code="AH",
        cohort_number=3,
        schedule=CohortSchedule(start_date=date(2026, 11, 1), end_date=date(2027, 4, 30)),
        discord_guild_id=guild_id,
    )
    task = BotTask(
        id=1,
        name="만족도",
        task_type=BotTaskType.RESERVATION_MESSAGE,
        schedule_type=BotTaskScheduleType.ONCE,
        target_channel_name=channel_name,
    )
    target = TaskTarget(id=5, bot_task_id=1, cohort_id=cohort.id, target_channel_id=channel_id)
    execution = Execution.new(
        bot_task_id=1,
        target_id=5,
        cohort_id=cohort.id,
        message_body=body,
        result={"mention_user_ids": mention_users} if mention_users else None,
    )
    return RunInput(execution, task, target, cohort, None)


def _runner(fake: FakeDiscord) -> ReservationMessageRunner:
    return ReservationMessageRunner(fake, now=lambda: NOW)  # type: ignore[arg-type]


async def test_sends_to_channel_by_name_with_role_mention() -> None:
    fake = FakeDiscord()
    result = await _runner(fake)(_run(), MemoryCheckpoint())
    assert fake.sent == [
        {"channel": "10", "content": "<@&50> 만족도 조사", "roles": ["50"], "users": []}
    ]
    assert result == {
        "guild_id": GUILD,
        "channel_id": "10",
        "message_id": "777",
        "channel_created": False,
    }


async def test_creates_channel_when_missing_and_compares_like_discord() -> None:
    fake = FakeDiscord()
    created = await _runner(fake)(_run(channel_name="만족도 조사"), MemoryCheckpoint())
    assert (fake.created, created["channel_created"]) == (["만족도 조사"], True)
    fake = FakeDiscord()
    fake.channels_list.append(GuildChannel("11", "주간-공지", 0, 0, None))
    same = await _runner(fake)(_run(channel_name="주간 공지"), MemoryCheckpoint())
    assert (same["channel_id"], fake.created) == ("11", [])


async def test_selected_channel_is_used_and_never_created() -> None:
    fake = FakeDiscord()
    assert (await _runner(fake)(_run(channel_id="10"), MemoryCheckpoint()))["channel_id"] == "10"
    with pytest.raises(RunnerError) as caught:
        await _runner(fake)(_run(channel_id="99"), MemoryCheckpoint())
    assert caught.value.reason is ExecutionFailureReason.CHANNEL_NOT_FOUND
    assert fake.created == []


async def test_duplicate_channel_names_fail() -> None:
    fake = FakeDiscord()
    fake.channels_list.append(GuildChannel("12", "공지", 5, 0, None))
    with pytest.raises(RunnerError) as caught:
        await _runner(fake)(_run(), MemoryCheckpoint())
    assert caught.value.reason is ExecutionFailureReason.CHANNEL_NAME_DUPLICATED


async def test_create_channel_forbidden() -> None:
    fake = FakeDiscord()
    fake.create_error = DiscordCallError(403, "Missing Permissions")
    with pytest.raises(RunnerError) as caught:
        await _runner(fake)(_run(channel_name="새 채널"), MemoryCheckpoint())
    assert caught.value.reason is ExecutionFailureReason.CHANNEL_CREATE_FORBIDDEN


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (DiscordCallError(403), ExecutionFailureReason.MESSAGE_SEND_FORBIDDEN),
        (
            DiscordCallError(400, "Invalid Form Body"),
            ExecutionFailureReason.DISCORD_MESSAGE_REJECTED,
        ),
    ],
)
async def test_send_failure(error: DiscordCallError, reason: ExecutionFailureReason) -> None:
    fake = FakeDiscord()
    fake.send_error = error
    with pytest.raises(RunnerError) as caught:
        await _runner(fake)(_run(), MemoryCheckpoint())
    assert caught.value.reason is reason


async def test_guild_missing_or_bot_not_in_guild_or_no_message() -> None:
    fake = FakeDiscord()
    with pytest.raises(RunnerError) as caught:
        await _runner(fake)(_run(guild_id=None), MemoryCheckpoint())
    assert caught.value.reason is ExecutionFailureReason.GUILD_NOT_LINKED
    fake.in_guild = False
    with pytest.raises(RunnerError) as caught:
        await _runner(fake)(_run(), MemoryCheckpoint())
    assert caught.value.reason is ExecutionFailureReason.BOT_NOT_IN_GUILD
    with pytest.raises(RunnerError) as caught:
        await _runner(FakeDiscord())(_run(body=None), MemoryCheckpoint())
    assert caught.value.reason is ExecutionFailureReason.MESSAGE_MISSING


async def test_mentions_roles_channels_and_only_staff_users() -> None:
    """G16: 알림은 바꾼 역할과 담당자 변수로 들어간 사람만. 같은 이름 역할·없는 역할은 글자."""
    fake = FakeDiscord()
    body = "<@&role:운영진> <@&role:없음> <#channel:공지> <@111> <@222>"
    await _runner(fake)(_run(body, mention_users=["111"]), MemoryCheckpoint())
    sent = fake.sent[0]
    assert sent["content"] == "@운영진 @없음 <#10> <@111> <@222>"
    assert (sent["roles"], sent["users"]) == ([], ["111"])


async def test_records_checkpoint_and_reports_stages() -> None:
    stages: list[str] = []

    async def send(stage: str, done: int | None, total: int | None) -> None:
        stages.append(stage)

    checkpoint = MemoryCheckpoint(progress=ProgressReporter(send))
    await _runner(FakeDiscord())(_run(), checkpoint)
    assert stages == ["RESOLVE_CHANNEL", "SENDING", "SENT"]
    assert (await checkpoint.get("channel_id"), await checkpoint.get("message_id")) == ("10", "777")
    assert await checkpoint.get("sending_at") == NOW.isoformat()


async def test_resume_with_message_id_does_not_send_again() -> None:
    fake = FakeDiscord()
    checkpoint = MemoryCheckpoint(attempt=2)
    await checkpoint.set("channel_id", "10")
    await checkpoint.set("message_id", "555")
    result = await _runner(fake)(_run(), checkpoint)
    assert (fake.sent, result["message_id"]) == ([], "555")


async def test_resume_reuses_created_channel() -> None:
    fake = FakeDiscord()
    fake.channels_list.append(GuildChannel("20", "새-채널", 0, 0, None))
    checkpoint = MemoryCheckpoint(attempt=2)
    await checkpoint.set("channel_id", "20")
    await checkpoint.set("channel_created", "1")
    result = await _runner(fake)(_run(channel_name="새 채널"), checkpoint)
    assert (fake.created, result["channel_created"]) == ([], True)


async def test_resume_after_sending_finds_or_sends() -> None:
    fake = FakeDiscord()
    fake.history = [("666", BOT, "<@&50> 만족도 조사"), ("667", "123", "<@&50> 만족도 조사")]
    checkpoint = MemoryCheckpoint(attempt=2)
    await checkpoint.set("sending_at", NOW.isoformat())
    found = await _runner(fake)(_run(), checkpoint)
    assert (found["message_id"], fake.sent) == ("666", [])

    fake = FakeDiscord()
    checkpoint = MemoryCheckpoint(attempt=2)
    await checkpoint.set("sending_at", NOW.isoformat())
    sent = await _runner(fake)(_run(), checkpoint)
    assert (sent["message_id"], len(fake.sent)) == ("777", 1)


async def test_resume_fails_without_sending_when_history_unavailable() -> None:
    fake = FakeDiscord()
    fake.history_error = DiscordCallError(403)
    checkpoint = MemoryCheckpoint(attempt=2)
    await checkpoint.set("sending_at", NOW.isoformat())
    with pytest.raises(RunnerError) as caught:
        await _runner(fake)(_run(), checkpoint)
    assert caught.value.reason is ExecutionFailureReason.CHANNEL_HISTORY_UNAVAILABLE
    assert fake.sent == []
