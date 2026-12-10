"""ZEP 로그 메시지 해석 (AT-5a, decisions T17·T32). 예시는 원본 Auto_monitor 테스트의 실제 문구."""

from datetime import UTC, datetime

import pytest

from app.contexts.attendance.domain.zep_log import (
    ZepAction,
    ZepMessage,
    parse_zep_message,
    slack_ts_to_datetime,
)

pytestmark = pytest.mark.unit

E, X, ON, OFF = ZepAction.ENTER, ZepAction.EXIT, ZepAction.CAMERA_ON, ZepAction.CAMERA_OFF


@pytest.mark.parametrize(
    ("text", "action", "nickname"),
    [
        ("[09:50] :male-technologist: *권용안/IH04* 님이 교실에 접속했습니다.", E, "권용안/IH04"),
        (":male-technologist: 고세진/IH05 님이 교실에 접속했습니다.", E, "고세진/IH05"),
        (":남성_기술_전문가: 이상아/BX01  has entered the classroom.", E, "이상아/BX01"),
        (":camera: 민지 has entered the classroom.", E, "민지"),
        (":no_entry: 고세진/IH05 님이 교실에서 접속을 종료했습니다.", X, "고세진/IH05"),
        ("🚫 AH_7_홍길동 님이 교실에서 나갔습니다", X, "AH_7_홍길동"),
        (":no_entry_sign: *송예슬/BX01* has exited the classroom.", X, "송예슬/BX01"),
        (":출입금지_기호: 송예슬/BX01  has exited the classroom.", X, "송예슬/BX01"),
        ("[18:09] :no_entry_sign: 김효진/IH04 님의 카메라가 off 되었습니다", OFF, "김효진/IH04"),
        ("[11:35] 🚫 *조범락/IH04* 님의 카메라가 off 되었습니다", OFF, "조범락/IH04"),
        (":camera: 민지 's camera has been turned off", OFF, "민지"),
        ("[18:04] :camera: 강태원/IH04 님의 카메라가 on 되었습니다[오후 6:04]", ON, "강태원/IH04"),
        ("[12:00] 📷 *AH_7_홍 길동* 님의 카메라가 on 되었습니다", ON, "AH_7_홍 길동"),
        ("[10:00] :camera: 민지/IH07 's camera has been turned on", ON, "민지/IH07"),
        (" :camera: 민지 's camera has been turned on ", ON, "민지"),
    ],
)
def test_parse(text: str, action: ZepAction, nickname: str) -> None:
    assert parse_zep_message(text) == ZepMessage(action=action, nickname=nickname)


@pytest.mark.parametrize(
    "text",
    [
        "",
        "   ",
        "오늘 수업 공지입니다",
        "님의 카메라가 on 되었습니다",
        "[10:00] :camera: ** 님의 카메라가 on 되었습니다",
    ],
)
def test_parse_ignores(text: str) -> None:
    assert parse_zep_message(text) is None


def test_slack_ts() -> None:
    assert slack_ts_to_datetime("1778121600.000100") == datetime(
        2026, 5, 7, 2, 40, 0, 100, tzinfo=UTC
    )
    for bad in ("", "abc", "0", "-1", "nan"):
        assert slack_ts_to_datetime(bad) is None
