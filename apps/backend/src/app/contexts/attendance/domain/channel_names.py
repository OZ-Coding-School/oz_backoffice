"""출결 Slack 채널 이름 규칙 (decisions T27).

- 과정 알림 채널 `{과정코드}-출결알림`, 기수 ZEP 로그 채널 `{과정코드}-{기수}기-zep-monitoring`.
- Slack이 소문자로 바꾸므로 미리 소문자로 만든다. 채널을 만들 때와 설정 화면의 추천 이름에 쓴다.
"""


def alert_channel_name(bootcamp_code: str) -> str:
    return f"{bootcamp_code.lower()}-출결알림"


def zep_log_channel_name(bootcamp_code: str, cohort_number: int) -> str:
    return f"{bootcamp_code.lower()}-{cohort_number}기-zep-monitoring"
