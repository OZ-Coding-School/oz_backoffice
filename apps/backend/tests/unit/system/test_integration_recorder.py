"""외부 연결 보고를 모아 저장하는 받는 쪽 (decisions T66)."""

from datetime import UTC, datetime, timedelta

import pytest

from app.contexts.system.application.recorder import BufferedIntegrationRecorder
from app.contexts.system.domain.integrations import IntegrationStatus
from app.core.clock import FixedClock
from app.core.integration_status import IntegrationEvent

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 18, 1, 0, tzinfo=UTC)


class FakeStatuses:
    def __init__(self) -> None:
        self.successes: list[tuple[str, datetime, str]] = []
        self.failures: list[tuple[str, datetime, str, str]] = []
        self.fail_next = False

    async def list_all(self) -> list[IntegrationStatus]:
        return []

    async def save_success(self, kind: str, at: datetime, detail: str) -> None:
        self.successes.append((kind, at, detail))

    async def save_failure(self, kind: str, at: datetime, detail: str, error: str) -> None:
        if self.fail_next:
            self.fail_next = False
            raise RuntimeError("db down")
        self.failures.append((kind, at, detail, error))


def ok(kind: str, at: datetime, detail: str = "호출") -> IntegrationEvent:
    return IntegrationEvent(kind=kind, ok=True, at=at, detail=detail)  # type: ignore[arg-type]


def bad(kind: str, at: datetime, error: str = "http_401") -> IntegrationEvent:
    return IntegrationEvent(kind=kind, ok=False, at=at, detail="호출", error=error)  # type: ignore[arg-type]


async def test_keeps_latest_per_kind_and_writes_failures_each_flush() -> None:
    repo, clock = FakeStatuses(), FixedClock(NOW)
    recorder = BufferedIntegrationRecorder(repo, clock)
    recorder.submit(bad("slack", NOW, "http_401"))
    recorder.submit(bad("slack", NOW - timedelta(seconds=5), "timeout"))  # 더 예전 → 무시
    recorder.submit(bad("discord", NOW, "http_500"))
    await recorder.flush()
    assert sorted((k, e) for k, _, _, e in repo.failures) == [
        ("discord", "http_500"),
        ("slack", "http_401"),
    ]
    await recorder.flush()  # 남은 것이 없으면 다시 쓰지 않는다
    assert len(repo.failures) == 2
    recorder.submit(bad("slack", NOW + timedelta(seconds=1)))
    await recorder.flush()  # 실패는 간격 없이 바로
    assert len(repo.failures) == 3


async def test_success_written_once_per_minute() -> None:
    repo, clock = FakeStatuses(), FixedClock(NOW)
    recorder = BufferedIntegrationRecorder(repo, clock)
    recorder.submit(ok("hrd", NOW, "첫 호출"))
    await recorder.flush()
    recorder.submit(ok("hrd", NOW + timedelta(seconds=10), "두 번째"))
    recorder.submit(ok("hrd", NOW + timedelta(seconds=20), "세 번째"))
    clock.set(NOW + timedelta(seconds=59))
    await recorder.flush()
    assert [d for _, _, d in repo.successes] == ["첫 호출"]
    clock.set(NOW + timedelta(minutes=1))
    await recorder.flush()
    assert [d for _, _, d in repo.successes] == ["첫 호출", "세 번째"]


async def test_failed_save_retried_next_flush() -> None:
    repo, clock = FakeStatuses(), FixedClock(NOW)
    recorder = BufferedIntegrationRecorder(repo, clock)
    repo.fail_next = True
    recorder.submit(bad("google", NOW))
    await recorder.flush()
    assert repo.failures == []
    await recorder.flush()
    assert [k for k, *_ in repo.failures] == ["google"]


async def test_stop_writes_pending_success_regardless_of_interval() -> None:
    repo, clock = FakeStatuses(), FixedClock(NOW)
    recorder = BufferedIntegrationRecorder(repo, clock, flush_seconds=3600)
    recorder.start()
    recorder.submit(ok("airtable", NOW))
    await recorder.flush()
    recorder.submit(ok("airtable", NOW + timedelta(seconds=5), "마지막"))
    await recorder.stop()
    assert [d for _, _, d in repo.successes] == ["호출", "마지막"]
