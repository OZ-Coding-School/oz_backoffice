"""ZEP 로그 Slack 메시지 해석 (decisions T17·T20·T32, 계획 §4 `zep_log.py`).

ZEP가 Slack 채널에 남기는 네 종류 메시지(입장·퇴장·카메라 ON·OFF)를 이벤트로 바꾼다.
원본(Auto_monitor `slackEvents.ts`)의 한국어·영어 형식을 그대로 받는다.

- 이벤트 시각은 **Slack 메시지 `ts`만** 쓴다(T32). 본문의 `[HH:MM]`은 읽지 않는다.
- 닉네임 앞뒤의 굵게 표시(`*`)는 떼어 낸다. 이모지는 유니코드와 `:shortcode:` 둘 다 받는다.
- 종류는 이모지가 아니라 **문구로** 가른다(퇴장과 카메라 OFF의 이모지가 같고, 영어 형식은 카메라
  OFF에도 `:camera:`를 쓰며, Slack 언어에 따라 `:출입금지_기호:`처럼 한글 shortcode도 온다).
"""

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from enum import StrEnum


class ZepAction(StrEnum):
    ENTER = "ENTER"  # 입장
    EXIT = "EXIT"  # 퇴장
    CAMERA_ON = "CAMERA_ON"
    CAMERA_OFF = "CAMERA_OFF"


@dataclass(frozen=True, slots=True)
class ZepMessage:
    action: ZepAction
    nickname: str


_TIME = r"(?:\[\d{1,2}:\d{2}\]\s*)?"  # 원본 형식의 [HH:MM] (읽지 않음)
_EMOJI = r"(?::[^:\s]+:|[^\s*]+)"
_NICK = r"\*?(?P<nick>.+?)\*?"

_PATTERNS: tuple[tuple[ZepAction, re.Pattern[str]], ...] = (
    (
        ZepAction.CAMERA_OFF,
        re.compile(
            rf"^{_TIME}{_EMOJI}\s*{_NICK}\s*"
            r"(?:님의\s*카메라가\s*off\s*되었습니다|'s\s+camera\s+has\s+been\s+turned\s+off\b)",
            re.IGNORECASE,
        ),
    ),
    (
        ZepAction.CAMERA_ON,
        re.compile(
            rf"^{_TIME}{_EMOJI}\s*{_NICK}\s*"
            r"(?:님의\s*카메라가\s*on\s*되었습니다|'s\s+camera\s+has\s+been\s+turned\s+on\b)",
            re.IGNORECASE,
        ),
    ),
    (
        ZepAction.ENTER,
        re.compile(
            rf"^{_TIME}{_EMOJI}\s*{_NICK}\s*"
            r"(?:님(?:이|께서)\s*교실에\s*접속했습니다|\s+has\s+entered\s+the\s+classroom\b)",
            re.IGNORECASE,
        ),
    ),
    (
        ZepAction.EXIT,
        re.compile(
            rf"^{_TIME}{_EMOJI}\s*{_NICK}\s*"
            r"(?:님(?:이|께서)\s*교실(?:에서|을)?\s*"
            r"(?:나갔습니다|퇴장했습니다|접속\s*종료했습니다|접속을\s*종료했습니다)"
            r"|\s+has\s+exited\s+the\s+classroom\b)",
            re.IGNORECASE,
        ),
    ),
)


def normalize_text(text: str) -> str:
    return text.replace(" ", " ").strip()


def parse_zep_message(text: str) -> ZepMessage | None:
    """네 형식 중 하나면 이벤트, 아니면 None(버린다)."""
    normalized = normalize_text(text)
    if not normalized:
        return None
    for action, pattern in _PATTERNS:
        match = pattern.search(normalized)
        if match:
            nickname = match.group("nick").strip().strip("*").strip()
            return ZepMessage(action=action, nickname=nickname) if nickname else None
    return None


def slack_ts_to_datetime(ts: str) -> datetime | None:
    """Slack `ts`("1778121600.000100")를 UTC 시각으로. 형식이 아니면 None."""
    try:
        seconds = Decimal(ts)
    except (InvalidOperation, TypeError):
        return None
    if not seconds.is_finite() or seconds <= 0:
        return None
    whole = int(seconds)
    micros = int((seconds - whole) * 1_000_000)
    return datetime.fromtimestamp(whole, tz=UTC).replace(microsecond=micros)
