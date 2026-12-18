"""HRD-Net 수강생 출결 API 어댑터 (AT-7b, decisions T38·T47)."""

import json
from datetime import date
from typing import Any

import httpx
import pytest
import respx
from pydantic import SecretStr

from app.core.config import Settings
from app.core.hrd import build_hrd_client
from app.integrations.hrd.client import (
    URL,
    ConsoleHrdClient,
    HrdAttendance,
    HrdClient,
    HrdCourseNotFoundError,
    HrdTrainee,
    parse_attendance,
    parse_hhmm,
    parse_trainees,
)
from app.shared.errors import ServiceUnavailableError

pytestmark = pytest.mark.unit


def wrap(**body: Any) -> dict[str, Any]:
    """실제 응답처럼 `returnJSON`을 JSON 문자열로 감싼다."""
    return {"returnJSON": json.dumps(body)}


@pytest.mark.parametrize(
    ("value", "expected"),
    [("0952", 592), ("0000", None), ("", None), (None, None), ("2460", None), ("95", None)],
)
def test_parse_hhmm(value: Any, expected: int | None) -> None:
    assert parse_hhmm(value) == expected


def test_parse_trainees_skips_incomplete_rows() -> None:
    payload = wrap(
        trneList=[
            {
                "trneeCstmrId": 123456,
                "trneeCstmrNm": " 김오즈 ",
                "lifyeaMd": "20000101",
                "trneeSttusNm": "훈련중",
            },
            {"trneeCstmrId": 2, "trneeCstmrNm": "이오즈", "lifyeaMd": "2000-13"},
            {"trneeCstmrNm": "아이디없음"},
            {"trneeCstmrId": 3},
            "not a row",
        ]
    )
    assert parse_trainees(payload) == [
        HrdTrainee("123456", "김오즈", date(2000, 1, 1), "훈련중"),
        HrdTrainee("2", "이오즈", None, ""),
    ]
    assert parse_trainees(wrap()) == []


def test_parse_attendance_codes_and_times() -> None:
    payload = wrap(
        atabList=[
            {
                "trneeCstmrId": 1,
                "cstmrNm": "김오즈",
                "atendDe": "20261215",
                "atendSttusCd": "03",
                "atendSttusNm": "지각",
                "lpsilTime": "1015",
                "levromTime": "0000",
            },
            {"trneeCstmrId": 1, "atendDe": "20261216", "atendSttusNm": "휴가"},
            {"trneeCstmrId": 1, "atendDe": ""},
        ]
    )
    assert parse_attendance(payload) == [
        HrdAttendance("1", "김오즈", date(2026, 12, 15), "03", "지각", 615, None),
        HrdAttendance("1", "", date(2026, 12, 16), None, "휴가", None, None),
    ]


def test_parse_accepts_object_body() -> None:
    payload = {"returnJSON": {"trneList": [{"trneeCstmrId": 1, "trneeCstmrNm": "김오즈"}]}}
    assert [t.trainee_id for t in parse_trainees(payload)] == ["1"]


@pytest.mark.parametrize(
    "bad", [[], {"x": 1}, wrap(trneList="oops"), {"returnJSON": "{x"}, {"returnJSON": "[]"}]
)
def test_parse_rejects_wrong_shape(bad: Any) -> None:
    with pytest.raises(ServiceUnavailableError) as e:
        parse_trainees(bad)
    assert e.value.code == "hrd_unavailable"


@respx.mock
async def test_client_follows_redirect() -> None:
    real = "https://hrd.work24.go.kr/hrdp/api/apipo/APIPO0104T.do"
    respx.get(URL).respond(302, headers={"Location": f"{real}?authKey=key"})
    respx.get(real).respond(200, json=wrap(trneList=[{"trneeCstmrId": 7, "trneeCstmrNm": "김"}]))
    async with httpx.AsyncClient() as http:
        found = await HrdClient("key", http).trainees("AIG001", 1)
    assert [t.trainee_id for t in found] == ["7"]


@respx.mock
async def test_client_sends_course_degree_and_month() -> None:
    route = respx.get(URL).respond(200, json=wrap(atabList=[]))
    async with httpx.AsyncClient() as http:
        client = HrdClient("key", http)
        assert await client.monthly_attendance("AIG001", 3, 2026, 2) == []
        params = route.calls.last.request.url.params
        assert dict(params) == {
            "returnType": "JSON",
            "outType": "2",
            "authKey": "key",
            "srchTrprId": "AIG001",
            "srchTrprDegr": "3",
            "srchTorgId": "student_detail",
            "atendMo": "202602",
        }
        respx.get(URL).respond(200, json=wrap(trneList=[]))
        assert await client.trainees("AIG001", 3) == []
        assert "atendMo" not in route.calls.last.request.url.params


@pytest.mark.parametrize(
    "response",
    [httpx.Response(500), httpx.Response(200, text="<html>"), httpx.ConnectTimeout("t")],
)
@respx.mock
async def test_client_failures_hide_key(response: Any, caplog: pytest.LogCaptureFixture) -> None:
    respx.get(URL).mock(side_effect=[response])
    async with httpx.AsyncClient() as http:
        with pytest.raises(ServiceUnavailableError) as e:
            await HrdClient("secret-key", http).trainees("AIG001", 1)
    assert e.value.code == "hrd_unavailable"
    assert e.value.__cause__ is None
    assert "secret-key" not in caplog.text


async def test_console_client_fixed_rows() -> None:
    client = ConsoleHrdClient()
    assert [t.name for t in await client.trainees("X", 1)] == ["김오즈", "이오즈", "박오즈"]
    assert await client.monthly_attendance("X", 1, 2026, 12) == []


async def test_build_client_by_driver(settings: Settings) -> None:
    async with httpx.AsyncClient() as http:
        _check_drivers(settings, http)


def _check_drivers(settings: Settings, http: httpx.AsyncClient) -> None:
    assert isinstance(build_hrd_client(settings, http), ConsoleHrdClient)
    prod_console = settings.model_copy(update={"environment": "production"})
    assert build_hrd_client(prod_console, http) is None
    no_key = settings.model_copy(update={"hrd_driver": "http"})
    assert build_hrd_client(no_key, http) is None
    keyed = no_key.model_copy(update={"hrd_api_key": SecretStr("k")})
    assert isinstance(build_hrd_client(keyed, http), HrdClient)


def test_parse_missing_course_is_not_found() -> None:
    payload = {"returnJSON": json.dumps(["해당 회차는 존재하지 않습니다."])}
    with pytest.raises(HrdCourseNotFoundError) as e:
        parse_trainees(payload)
    assert e.value.code == "hrd_course_not_found"
    # 기존처럼 HRD 조회 실패(503)로도 잡힌다
    assert isinstance(e.value, ServiceUnavailableError)
