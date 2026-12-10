"""수강생 DM 문구 치환 (AT-5b, decisions T34)."""

import pytest

from app.contexts.attendance.domain.enums import DEFAULT_DM_MESSAGES, LogCategory
from app.contexts.attendance.domain.messages import render_dm

pytestmark = pytest.mark.unit


def test_render_dm_fills_every_name() -> None:
    messages = {str(k): v for k, v in DEFAULT_DM_MESSAGES.items()}
    messages[LogCategory.NO_ENTRY] = "{이름} 님 입실해 주세요. {이름} 님!"
    assert (
        render_dm(messages, LogCategory.NO_ENTRY, "홍길동") == "홍길동 님 입실해 주세요. 홍길동 님!"
    )


def test_render_dm_keeps_other_braces() -> None:
    messages = {str(LogCategory.LATE_ENTRY): "{이름} 님 {기수} 안내"}
    assert render_dm(messages, LogCategory.LATE_ENTRY, "김") == "김 님 {기수} 안내"
