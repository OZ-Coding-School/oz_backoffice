"""Slack 요청 서명 검증 (원본 `src/cloud/core.ts` verifySlackSignature).

`v0=` + HMAC-SHA256(signing_secret, `v0:{timestamp}:{body}`). 타임스탬프가 지금과 300초 넘게 다르면
재전송 공격으로 보고 거부한다.
"""

import hashlib
import hmac

MAX_SKEW_SECONDS = 300


def verify_slack_signature(
    *, signing_secret: str, timestamp: str, body: bytes, signature: str, now_epoch: float
) -> bool:
    if not signing_secret or not timestamp or not signature:
        return False
    try:
        sent_at = int(timestamp)
    except ValueError:
        return False
    if abs(now_epoch - sent_at) > MAX_SKEW_SECONDS:
        return False
    base = b"v0:" + timestamp.encode() + b":" + body
    expected = "v0=" + hmac.new(signing_secret.encode(), base, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)
