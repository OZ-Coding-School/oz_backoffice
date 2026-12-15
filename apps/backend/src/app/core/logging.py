"""로깅 설정."""

import logging
import re

# 쿼리 파라미터로 보내는 인증키 (HRD-Net `authKey`, 공공데이터포털 `serviceKey`)
_SECRET_PARAM = re.compile(r"((?:authKey|serviceKey)=)[^&\s\"']+", re.IGNORECASE)


class RedactSecretParams(logging.Filter):
    """httpx 요청 로그(`HTTP Request: GET <URL>`)의 URL에서 인증키 값을 가린다."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        redacted = _SECRET_PARAM.sub(r"\1***", message)
        if redacted != message:
            record.msg, record.args = redacted, None
        return True


def configure_logging(level: str) -> None:
    logging.basicConfig(
        level=level.upper(),
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    redact_secret_params()


def redact_secret_params() -> None:
    """httpx 로그에 인증키 가리기 필터를 단다 (여러 번 불러도 하나만). 워커도 시작할 때 부른다."""
    httpx_logger = logging.getLogger("httpx")
    if not any(isinstance(f, RedactSecretParams) for f in httpx_logger.filters):
        httpx_logger.addFilter(RedactSecretParams())
