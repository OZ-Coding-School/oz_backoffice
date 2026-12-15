"""설정으로 HRD-Net 출결 클라이언트를 고른다 (decisions T38·T47).

- console: 고정 자료(외부 호출 없음). 운영(environment=production)에서는 None(연결 안 됨).
- http: 인증키가 없으면 None.
None이면 API는 503(`hrd_not_configured`), 워커는 건너뛴다.
"""

import logging

import httpx

from app.core.config import Settings
from app.integrations.hrd.client import ConsoleHrdClient, HrdClient

logger = logging.getLogger(__name__)


def build_hrd_client(
    settings: Settings, http: httpx.AsyncClient
) -> HrdClient | ConsoleHrdClient | None:
    if settings.hrd_driver == "console":
        return None if settings.environment == "production" else ConsoleHrdClient()
    key = settings.hrd_api_key.get_secret_value()
    if not key:
        logger.warning("HRD-Net 연동 비활성: HRD_DRIVER=http에는 HRD_API_KEY가 필요합니다.")
        return None
    return HrdClient(key, http)
