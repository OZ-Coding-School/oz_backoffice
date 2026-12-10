"""수강생 Discord DM 문구 (decisions T19·T21·T34, 계획 §4 `messages.py`).

구분별 DM 문구(기수 설정 `dm_messages`)의 `{이름}`을 수강생 이름으로 바꾼다. 다른 변수는 없다.
Slack 알림 블록과 수업 종료 요약은 실제 발송과 함께 AT-8에서 만든다(T34).
"""

from app.contexts.attendance.domain.enums import LogCategory

NAME_VARIABLE = "{이름}"


def render_dm(dm_messages: dict[str, str], category: LogCategory, name: str) -> str:
    """구분의 DM 문구에 이름을 넣는다. 문구는 설정 검증에서 구분마다 있음을 보장한다."""
    return dm_messages[str(category)].replace(NAME_VARIABLE, name)
