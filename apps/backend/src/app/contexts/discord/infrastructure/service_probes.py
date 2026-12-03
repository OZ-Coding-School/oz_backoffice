"""서비스 운영 대시보드의 상태 확인 (decisions G20, 계획 DB-10c): taskiq 대기열·DB."""

from redis.asyncio import Redis
from tortoise import connections

TASKIQ_QUEUE = "taskiq"  # ListQueueBroker 기본 대기열 (Redis 리스트)


class RedisTaskQueueProbe:
    def __init__(self, url: str, queue_name: str = TASKIQ_QUEUE) -> None:
        self._url = url
        self._queue_name = queue_name

    async def length(self) -> int:
        redis = Redis.from_url(self._url)
        try:
            return int(await redis.llen(self._queue_name))
        finally:
            await redis.aclose()


class TortoiseDatabaseProbe:
    async def ping(self) -> None:
        await connections.get("default").execute_query("SELECT 1")

    async def migration_version(self) -> str | None:
        rows = await connections.get("default").execute_query_dict(
            "SELECT version FROM aerich ORDER BY id DESC LIMIT 1"
        )
        if not rows:
            return None
        return str(rows[0]["version"]).removesuffix(".py")
