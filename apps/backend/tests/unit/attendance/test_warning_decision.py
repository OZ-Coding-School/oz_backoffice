"""경고 결정 서비스·Slack 버튼 (재설계 R-3b, decisions T88)."""

import dataclasses
import json
import uuid
from collections.abc import Collection
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

import pytest

from app.contexts.attendance.application.slack_warning import DENIED, SlackWarningService
from app.contexts.attendance.application.warning_decision import (
    WarningDecisionService,
    month_range,
)
from app.contexts.attendance.domain.alerts import (
    NO_SANCTION_ACTION,
    NO_SANCTION_CALLBACK,
    WARN_ACTION,
)
from app.contexts.attendance.domain.enums import BreakKind, WarningDecision
from app.contexts.attendance.domain.messaging import MessagingError
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.attendance.domain.state import IntervalRow
from app.contexts.attendance.domain.warning import AUTO_NO_SANCTION_REASON, WarningTarget
from app.core.clock import FixedClock
from app.shared.errors import BusinessRuleViolation, ConflictError
from app.shared.time import KST
from tests.fakes.attendance import FakeDeliveries
from tests.fakes.uow import FakeUnitOfWork

pytestmark = pytest.mark.unit

COHORT = uuid.uuid4()
STUDENT = uuid.uuid4()
ACTOR = uuid.uuid4()
DAY = date(2026, 12, 22)
NOW = datetime(2026, 12, 22, 15, 0, tzinfo=KST)


def target(decision: WarningDecision | None = WarningDecision.PENDING) -> WarningTarget:
    return WarningTarget(
        cohort_id=COHORT,
        student_id=STUDENT,
        attend_date=DAY,
        interval=IntervalRow(
            id=uuid.uuid4(),
            kind=BreakKind.CAMERA_OFF,
            started_at=datetime(2026, 12, 22, 14, tzinfo=KST),
            start=None,
            over_limit_at=datetime(2026, 12, 22, 14, 20, tzinfo=KST),
            warning_decision=decision,
        ),
        history_id=uuid.uuid4(),
    )


@dataclass
class FakeWarnings:
    targets: dict[uuid.UUID, WarningTarget] = field(default_factory=dict)
    warned_before: int = 0  # 그달 이미 경고 처리된 수
    decided: list[tuple[uuid.UUID, WarningDecision, str, uuid.UUID | None]] = field(
        default_factory=list
    )
    outings: list[uuid.UUID] = field(default_factory=list)
    locked: list[uuid.UUID] = field(default_factory=list)
    expired: list[uuid.UUID] = field(default_factory=list)
    expire_calls: list[tuple[date, str]] = field(default_factory=list)

    def add(self, t: WarningTarget) -> WarningTarget:
        self.targets[t.interval.id] = t
        return t

    async def get_target(self, cohort_id: uuid.UUID, break_id: uuid.UUID) -> WarningTarget | None:
        t = self.targets.get(break_id)
        return t if t is not None and t.cohort_id == cohort_id else None

    async def lock_target(self, cohort_id: uuid.UUID, break_id: uuid.UUID) -> WarningTarget | None:
        self.locked.append(break_id)
        return await self.get_target(cohort_id, break_id)

    async def decide(
        self,
        break_id: uuid.UUID,
        decision: WarningDecision,
        reason: str,
        *,
        actor_id: uuid.UUID | None,
        at: datetime,
    ) -> None:
        self.decided.append((break_id, decision, reason, actor_id))
        t = self.targets[break_id]
        self.targets[break_id] = dataclasses.replace(
            t, interval=dataclasses.replace(t.interval, warning_decision=decision)
        )

    async def add_outing_target(self, t: WarningTarget, at: datetime) -> bool:
        self.outings.append(t.interval.id)
        return True

    async def expire_pending(self, before: date, reason: str, at: datetime) -> list[uuid.UUID]:
        self.expire_calls.append((before, reason))
        return list(self.expired)

    # HistoryStore에서 쓰는 것
    async def warning_count(self, student_id: uuid.UUID, start: date, end: date) -> int:
        mine = [
            d for d in self.decided if d[1] is WarningDecision.WARNED
        ]  # 이 테스트에서는 한 수강생
        return self.warned_before + len(mine)


@dataclass
class FakeSettings:
    settings: AttendanceSettings | None = None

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


@dataclass
class FakeKicker:
    kicks: int = 0

    async def kick(self) -> None:
        self.kicks += 1


@dataclass
class World:
    warnings: FakeWarnings = field(default_factory=FakeWarnings)
    deliveries: FakeDeliveries = field(default_factory=FakeDeliveries)
    kicker: FakeKicker = field(default_factory=FakeKicker)
    clock: FixedClock = field(default_factory=lambda: FixedClock(NOW))
    uow: FakeUnitOfWork = field(default_factory=FakeUnitOfWork)

    def service(self) -> WarningDecisionService:
        return WarningDecisionService(
            warnings=self.warnings,
            histories=self.warnings,  # type: ignore[arg-type]  # warning_count만 쓴다
            deliveries=self.deliveries,
            settings=FakeSettings(AttendanceSettings(cohort_id=COHORT, break_limit_minutes=15)),
            kicker=self.kicker,
            clock=self.clock,
            uow=self.uow,
        )


def test_month_range() -> None:
    assert month_range(date(2026, 12, 22)) == (date(2026, 12, 1), date(2026, 12, 31))
    assert month_range(date(2027, 2, 3)) == (date(2027, 2, 1), date(2027, 2, 28))


async def test_warn_first_time() -> None:
    world = World()
    t = world.warnings.add(target())
    result = await world.service().decide(
        COHORT, t.interval.id, WarningDecision.WARNED, "무시됨", actor_id=ACTOR
    )
    assert world.warnings.locked == [t.interval.id]
    ((_, decision, reason, actor),) = world.warnings.decided
    assert (decision, actor) == (WarningDecision.WARNED, ACTOR)
    assert reason == "운영진에게 사전 공유 없이 휴식 제한 기준(15분)을 초과한 것으로 확인됨."
    assert (result.monthly_warnings, result.outing_target) == (1, False)
    assert result.decided_at == NOW
    assert world.warnings.outings == []
    assert world.deliveries.requested == [t.history_id]
    assert (world.uow.commits, world.kicker.kicks) == (1, 1)


async def test_second_warning_in_month_is_outing_target() -> None:
    world = World()
    world.warnings.warned_before = 1
    t = world.warnings.add(target())
    result = await world.service().decide(
        COHORT, t.interval.id, WarningDecision.WARNED, None, actor_id=ACTOR
    )
    assert (result.monthly_warnings, result.outing_target) == (2, True)
    assert world.warnings.outings == [t.interval.id]


async def test_no_sanction_needs_reason_and_is_not_outing() -> None:
    world = World()
    world.warnings.warned_before = 3
    t = world.warnings.add(target())
    with pytest.raises(BusinessRuleViolation):
        await world.service().decide(
            COHORT, t.interval.id, WarningDecision.NO_SANCTION, " ", actor_id=ACTOR
        )
    assert world.uow.rollbacks == 1
    result = await world.service().decide(
        COHORT, t.interval.id, WarningDecision.NO_SANCTION, "사전 공유", actor_id=ACTOR
    )
    assert (result.reason, result.outing_target) == ("사전 공유", False)
    assert world.warnings.outings == []


async def test_decided_or_other_day_is_refused() -> None:
    world = World()
    done = world.warnings.add(target(WarningDecision.NO_SANCTION))
    with pytest.raises(ConflictError):
        await world.service().decide(
            COHORT, done.interval.id, WarningDecision.WARNED, None, actor_id=ACTOR
        )
    pending = world.warnings.add(target())
    world.clock = FixedClock(datetime(2026, 12, 23, 0, 1, tzinfo=KST))
    with pytest.raises(BusinessRuleViolation):
        await world.service().decide(
            COHORT, pending.interval.id, WarningDecision.WARNED, None, actor_id=ACTOR
        )
    assert world.warnings.decided == []
    assert world.kicker.kicks == 0


async def test_expire_pending_redraws_alerts() -> None:
    world = World()
    ids = [uuid.uuid4(), uuid.uuid4()]
    world.warnings.expired = ids
    world.clock = FixedClock(datetime(2026, 12, 23, 0, 1, tzinfo=KST))
    assert await world.service().expire_pending() == 2
    assert world.warnings.expire_calls == [(date(2026, 12, 23), AUTO_NO_SANCTION_REASON)]
    assert world.deliveries.requested == ids


# ---------------------------------------------------------------- Slack 버튼
@dataclass
class FakeStaff:
    managers: dict[str, uuid.UUID] = field(default_factory=lambda: {"U1": ACTOR})

    async def manager_for(self, slack_user_id: str, cohort_id: uuid.UUID) -> uuid.UUID | None:
        return self.managers.get(slack_user_id) if cohort_id == COHORT else None


@dataclass
class FakeInteractor:
    views: list[dict[str, Any]] = field(default_factory=list)
    notes: list[tuple[str, str, str]] = field(default_factory=list)
    fail: bool = False

    async def open_view(self, trigger_id: str, view: dict[str, Any]) -> None:
        if self.fail:
            raise MessagingError("expired_trigger_id")
        self.views.append(view)

    async def post_ephemeral(self, channel_id: str, user_id: str, text: str) -> None:
        self.notes.append((channel_id, user_id, text))


def slack(world: World, interactor: FakeInteractor) -> SlackWarningService:
    return SlackWarningService(
        staff=FakeStaff(),
        warnings=world.warnings,
        decisions=world.service(),
        interactor=interactor,
        clock=world.clock,
    )


async def press(service: SlackWarningService, action: str, value: str, user: str = "U1") -> None:
    await service.press(
        action=action, value=value, slack_user_id=user, channel_id="C1", trigger_id="T1"
    )


async def test_warn_button_decides_right_away() -> None:
    world, interactor = World(), FakeInteractor()
    t = world.warnings.add(target())
    await press(slack(world, interactor), WARN_ACTION, f"{COHORT}:{t.interval.id}")
    ((_, decision, _, actor),) = world.warnings.decided
    assert (decision, actor) == (WarningDecision.WARNED, ACTOR)
    assert (interactor.views, interactor.notes) == ([], [])


async def test_no_sanction_button_opens_reason_modal_then_submits() -> None:
    world, interactor = World(), FakeInteractor()
    t = world.warnings.add(target())
    service = slack(world, interactor)
    await press(service, NO_SANCTION_ACTION, f"{COHORT}:{t.interval.id}")
    (view,) = interactor.views
    assert view["callback_id"] == NO_SANCTION_CALLBACK
    assert world.warnings.decided == []
    metadata = view["private_metadata"]
    assert json.loads(metadata)["break_id"] == str(t.interval.id)
    assert await service.submit(metadata=metadata, reason="", slack_user_id="U1") == (
        "제재 없음은 사유를 입력해야 합니다."
    )
    assert await service.submit(metadata=metadata, reason="사전 공유", slack_user_id="U1") is None
    ((_, decision, reason, _),) = world.warnings.decided
    assert (decision, reason) == (WarningDecision.NO_SANCTION, "사전 공유")
    assert await service.submit(metadata=metadata, reason="또", slack_user_id="U1") == (
        "이미 처리한 휴식입니다. 처리는 바꿀 수 없습니다."
    )


async def test_buttons_refuse_without_permission_or_when_closed() -> None:
    world, interactor = World(), FakeInteractor()
    t = world.warnings.add(target())
    service = slack(world, interactor)
    await press(service, WARN_ACTION, f"{COHORT}:{t.interval.id}", user="U-OTHER")
    assert interactor.notes == [("C1", "U-OTHER", DENIED)]
    assert await service.submit(metadata="{}", reason="x", slack_user_id="U1") == (
        "요청을 읽을 수 없습니다. 메시지의 버튼을 다시 눌러 주세요."
    )

    done = world.warnings.add(target(WarningDecision.WARNED))
    await press(service, NO_SANCTION_ACTION, f"{COHORT}:{done.interval.id}")
    assert interactor.notes[-1][2] == "이미 처리한 휴식입니다. 처리는 바꿀 수 없습니다."
    await press(service, WARN_ACTION, f"{COHORT}:{done.interval.id}")
    assert interactor.notes[-1][2] == "이미 처리한 휴식입니다. 처리는 바꿀 수 없습니다."
    assert interactor.views == []

    await press(service, "other_action", f"{COHORT}:{t.interval.id}")
    await press(service, WARN_ACTION, "broken")
    assert len(interactor.notes) == 3


async def test_modal_open_failure_is_only_logged() -> None:
    world, interactor = World(), FakeInteractor(fail=True)
    t = world.warnings.add(target())
    await press(slack(world, interactor), NO_SANCTION_ACTION, f"{COHORT}:{t.interval.id}")
    assert (interactor.views, interactor.notes, world.warnings.decided) == ([], [], [])
