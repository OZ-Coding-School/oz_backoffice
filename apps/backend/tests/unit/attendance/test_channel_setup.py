"""출결 Slack 채널 만들기 (AT-3c, decisions T27): 이름·초대 대상."""

import uuid
from dataclasses import dataclass, field

import pytest

from app.contexts.attendance.application.channel_setup import AttendanceChannelService
from app.contexts.attendance.application.settings_service import (
    AlertStaffMember,
    AttendanceBootcamp,
    AttendanceCohort,
)
from app.contexts.attendance.domain.channel_names import alert_channel_name, zep_log_channel_name
from app.contexts.attendance.domain.messaging import DirectoryChannel, SlackDirectory
from app.shared.errors import NotFoundError
from tests.unit.attendance.test_history_and_setup_check import FakeSettingsRepo

pytestmark = pytest.mark.unit

BOOTCAMP = uuid.uuid4()


def test_channel_names() -> None:
    assert alert_channel_name("AL") == "al-출결알림"
    assert zep_log_channel_name("MVP", 12) == "mvp-12기-zep-monitoring"


def member(name: str, slack: str | None) -> AlertStaffMember:
    return AlertStaffMember(employee_id=uuid.uuid4(), name=name, slack_member_id=slack)


@dataclass
class Directory:
    actor: AlertStaffMember | None
    team: tuple[AlertStaffMember, ...]
    saved: list[str | None] = field(default_factory=list)
    exists: bool = True

    async def cohort(self, cohort_id: uuid.UUID) -> AttendanceCohort | None:
        return None

    async def bootcamp(self, bootcamp_id: uuid.UUID) -> AttendanceBootcamp | None:
        if not self.exists:
            return None
        return AttendanceBootcamp(bootcamp_id=bootcamp_id, code="AL", slack_channel_id=None)

    async def bootcamp_team(self, bootcamp_id: uuid.UUID) -> tuple[AlertStaffMember, ...]:
        return self.team

    async def staff_member(self, user_id: uuid.UUID) -> AlertStaffMember | None:
        return self.actor

    async def set_bootcamp_channel(
        self, bootcamp_id: uuid.UUID, channel_id: str | None, *, actor_id: uuid.UUID
    ) -> None:
        self.saved.append(channel_id)


@dataclass
class Slack:
    invited: list[list[str]] = field(default_factory=list)

    def slack_for_write(self) -> SlackDirectory:
        return self  # type: ignore[return-value]  # 테스트에 필요한 두 메서드만 둔다

    async def create_private_channel(self, name: str) -> DirectoryChannel:
        return DirectoryChannel(id="C0NEW00001", name=name, is_private=True)

    async def invite(self, channel_id: str, user_ids: list[str]) -> dict[str, str]:
        self.invited.append(user_ids)
        return {}


def service(directory: Directory, slack: Slack) -> AttendanceChannelService:
    return AttendanceChannelService(
        settings=FakeSettingsRepo(),
        settings_service=None,  # type: ignore[arg-type]  # 과정 알림 채널은 설정 서비스를 쓰지 않는다
        directory=directory,
        slack=slack,
    )


async def test_actor_first_and_once_even_when_also_on_team() -> None:
    actor = member("만든사람", "U0ACTOR001")
    shared = member("같은아이디", "U0ASSIST01")
    twin = AlertStaffMember(employee_id=uuid.uuid4(), name="겸직", slack_member_id="U0ASSIST01")
    directory = Directory(actor=actor, team=(member("없음", None), actor, shared, twin))
    slack = Slack()
    created = await service(directory, slack).create_alert_channel(BOOTCAMP, actor_id=uuid.uuid4())
    assert [(i.name, i.error) for i in created.invitees] == [
        ("만든사람", None),
        ("없음", "no_slack_id"),
        ("같은아이디", None),
        ("겸직", None),
    ]
    assert slack.invited == [["U0ACTOR001", "U0ASSIST01"]]  # 같은 Slack ID는 한 번만
    assert directory.saved == ["C0NEW00001"]


async def test_missing_bootcamp() -> None:
    with pytest.raises(NotFoundError):
        await service(Directory(actor=None, team=(), exists=False), Slack()).create_alert_channel(
            BOOTCAMP, actor_id=uuid.uuid4()
        )
