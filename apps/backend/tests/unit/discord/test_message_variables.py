"""메시지 변수 엔진 (decisions G12). 원본 변수 치환 테스트를 새 문법으로 옮긴 골든 테스트 포함."""

from datetime import UTC, date, datetime

import pytest

from app.contexts.discord.domain.message_variables import (
    CohortContext,
    StaffMember,
    UserVariable,
    VariableInput,
    VariableType,
    body_errors,
    declaration_errors,
    format_date,
    parse_body,
    preview_values,
    render_message,
    resolve_mentions,
    user_values,
    value_error,
)
from app.shared.time import KST

pytestmark = pytest.mark.unit

CONTEXT = CohortContext(
    bootcamp_code="AH",
    bootcamp_name="AI 헬스케어",
    cohort_number=3,
    start_date=date(2026, 3, 2),
    end_date=date(2026, 8, 28),
    managers=(StaffMember("박매니저", "111111111111111111"),),
    assistants=(StaffMember("김조교", "222222222222222222"), StaffMember("이조교", None)),
)


def _at(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, 10, tzinfo=KST)


def _render(body: str, day: date = date(2026, 3, 27), **kwargs: object) -> str:
    return render_message(body, context=CONTEXT, at=_at(day), **kwargs).body  # type: ignore[arg-type]


# ------------------------------------------------------------------ 문법
@pytest.mark.parametrize(
    ("body", "errors"),
    [
        ("{과정명} {기수} 여러분 {{100}}", []),
        ("{설문 링크}", ["정의되지 않은 변수가 있습니다: 설문 링크"]),
        ("깨진 {기수", ["닫는 } 가 없는 변수가 있습니다. { 글자는 {{로 씁니다."]),
        ("깨진 }", ["여는 { 없이 } 가 있습니다. } 글자는 }}로 씁니다."]),
        ("{기수+1일}", ["날짜 변수에만 형식·계산·D-day를 쓸 수 있습니다: {기수+1일}"]),
        ("{D-day:과정명}", ["날짜 변수에만 형식·계산·D-day를 쓸 수 있습니다: {D-day:과정명}"]),
        ("{개강일:}", ["':' 뒤에 날짜 형식이 없습니다: {개강일:}"]),
        ("{@역할:}", ["멘션할 역할 이름이 없습니다: {@역할:}"]),
        ("가" * 2001, ["본문은 2000자까지 쓸 수 있습니다."]),
    ],
)
def test_body_errors(body: str, errors: list[str]) -> None:
    assert body_errors(body) == errors


def test_user_variables_are_known_and_date_type_allows_calc() -> None:
    variables = [
        UserVariable("설문 링크", VariableType.URL),
        UserVariable("과제 마감일", VariableType.DATE),
    ]
    assert body_errors("{설문 링크} {과제 마감일+1일:M/D} {D-day:과제 마감일}", variables) == []
    assert body_errors("{설문 링크:M/D}", variables) == [
        "날짜 변수에만 형식·계산·D-day를 쓸 수 있습니다: {설문 링크:M/D}"
    ]


def test_escape_braces_render_as_text() -> None:
    _, errors = parse_body("{{기수}} 는 {기수}")
    assert errors == []
    assert _render("{{기수}} 는 {기수}") == "{기수} 는 3기"


# ------------------------------------------------------------------ 시스템 변수 (원본 골든)
def test_cohort_values_and_role_token() -> None:
    values = preview_values(CONTEXT, _at(date(2026, 3, 27)))
    assert values["기수"] == "3기"
    assert values["기수 역할"] == "<@&role:AH 3기>"
    assert values["개강일"] == "3월 2일"
    assert values["과정 코드"] == "AH"


@pytest.mark.parametrize(
    ("day", "week", "day_num", "to_end"),
    [
        (date(2026, 2, 27), "", "", "D-182"),  # 개강 전
        (date(2026, 3, 2), "1주차", "1일차", "D-179"),  # 개강일
        (date(2026, 3, 24), "4주차", "23일차", "D-157"),
        (date(2026, 8, 28), "26주차", "180일차", "D-DAY"),  # 종강일
        (date(2026, 8, 29), "26주차", "181일차", ""),  # 종강 후
    ],
)
def test_send_time_values(day: date, week: str, day_num: str, to_end: str) -> None:
    assert _render("{주차}|{일차}|{종강까지}", day) == f"{week}|{day_num}|{to_end}"


def test_send_time_uses_seoul_date() -> None:
    # UTC 2026-03-26 16:00 = 서울 3월 27일(금) 01:00
    at = datetime(2026, 3, 26, 16, tzinfo=UTC)
    result = render_message("{발송일} {요일}", context=CONTEXT, at=at)
    assert result.body == "3월 27일 금요일"


# ------------------------------------------------------------------ 날짜 형식·계산·D-day
@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("{개강일}", "3월 2일"),
        ("{개강일:M/D(요일)}", "3/2(월)"),
        ("{개강일:YYYY.MM.DD}", "2026.03.02"),
        ("{개강일:YY년 M월 D일 요일요일}", "26년 3월 2일 월요일"),
        ("{발송일+1일}", "3월 28일"),
        ("{개강일+2주:M/D}", "3/16"),
        ("{종강일-1일:M월 D일 요일요일}", "8월 27일 목요일"),
        ("{D-day:종강일}", "D-154"),
    ],
)
def test_date_format_and_calc(body: str, expected: str) -> None:
    assert _render(body) == expected


def test_format_date_keeps_other_letters() -> None:
    assert format_date(date(2026, 1, 5), "[M월] D일, 요일") == "[1월] 5일, 월"


# ------------------------------------------------------------------ 멘션·담당자
def test_mentions_and_staff_tags() -> None:
    result = render_message(
        "{기수 역할} {@역할:운영진} {#채널:공지} 문의: {조교} / {운영 매니저} @everyone",
        context=CONTEXT,
        at=_at(date(2026, 3, 27)),
    )
    assert result.body == (
        "<@&role:AH 3기> <@&role:운영진> <#channel:공지> "
        "문의: <@222222222222222222>, 이조교 / <@111111111111111111> @everyone"
    )
    assert result.mentions.roles == ["AH 3기", "운영진"]
    assert result.mentions.channels == ["공지"]
    assert result.mentions.users == ["222222222222222222", "111111111111111111"]


def test_staff_missing_is_name_text_with_warning() -> None:
    """담당자가 없으면 빈 값 대신 변수 이름 글자 그대로 (G29)."""
    empty = CohortContext("AH", "AI 헬스케어", 3, date(2026, 3, 2), date(2026, 8, 28))
    at = _at(date(2026, 3, 27))
    result = render_message("문의: {조교} / {운영 매니저}", context=empty, at=at)
    assert (result.body, result.missing) == ("문의: 조교 / 운영 매니저", [])
    assert result.warnings == [
        "조교가 정해지지 않아 '조교' 글자로 나갑니다.",
        "운영 매니저가 정해지지 않아 '운영 매니저' 글자로 나갑니다.",
    ]


def test_resolve_mentions_by_name_or_text() -> None:
    body = "<@&role:AH 3기> <@&role:없음> <#channel:공지> <#channel:없는방> <@123>"
    assert (
        resolve_mentions(body, {"AH 3기": "10"}, {"공지": "20"})
        == "<@&10> @없음 <#20> #없는방 <@123>"
    )


# ------------------------------------------------------------------ 사용자 변수
def test_user_values_prefer_input_value_then_default() -> None:
    variables = [
        UserVariable("링크", VariableType.URL, VariableInput.COHORT),
        UserVariable("제목", default="기본 제목"),
        UserVariable("장소"),
    ]
    values, missing = user_values(variables, {"제목": ""}, {"링크": "https://a"})
    assert values == {"링크": "https://a", "제목": "기본 제목"}
    assert missing == ["장소"]


def test_render_reports_only_used_missing_and_length() -> None:
    variables = [UserVariable("링크", input=VariableInput.COHORT), UserVariable("안 씀")]
    result = render_message(
        "{기수} {요일} {링크}", context=CONTEXT, at=_at(date(2026, 3, 27)), variables=variables
    )
    assert result.body == "3기 금요일 {링크}"
    assert result.missing == ["링크"]
    assert result.error() == "값이 없는 변수가 있습니다: 링크"


def test_render_too_long() -> None:
    result = render_message("가" * 1995 + "{과정명}", context=CONTEXT, at=_at(date(2026, 3, 27)))
    assert result.too_long
    assert result.error() == "변수를 채운 본문이 2000자를 넘습니다 (2002자)."


def test_user_date_variable_calc_and_invalid_value_is_missing() -> None:
    variables = [UserVariable("마감일", VariableType.DATE)]
    ok = render_message(
        "{마감일-1일:M/D} {D-day:마감일}",
        context=CONTEXT,
        at=_at(date(2026, 3, 27)),
        variables=variables,
        task_values={"마감일": "2026-03-30"},
    )
    assert ok.body == "3/29 D-3"
    bad = render_message(
        "{마감일}",
        context=CONTEXT,
        at=_at(date(2026, 3, 27)),
        variables=variables,
        task_values={"마감일": "3월 30일"},
    )
    assert bad.missing == ["마감일"]


@pytest.mark.parametrize(
    ("variable", "value", "ok"),
    [
        (UserVariable("링크", VariableType.URL), "https://forms.gle/x", True),
        (UserVariable("링크", VariableType.URL), "forms.gle/x", False),
        (UserVariable("날짜", VariableType.DATE), "2026-03-30", True),
        (UserVariable("날짜", VariableType.DATE), "2026-3-30", False),
        (UserVariable("수", VariableType.NUMBER), "-12.5", True),
        (UserVariable("수", VariableType.NUMBER), "12개", False),
        (UserVariable("반", VariableType.SELECT, options=("A반", "B반")), "A반", True),
        (UserVariable("반", VariableType.SELECT, options=("A반", "B반")), "C반", False),
        (UserVariable("글"), "가" * 501, False),
    ],
)
def test_value_error_by_type(variable: UserVariable, value: str, ok: bool) -> None:
    assert (value_error(variable, value) is None) is ok


def test_declaration_errors() -> None:
    variables = [
        UserVariable("링크"),
        UserVariable("링크"),
        UserVariable("기수"),
        UserVariable("a:b"),
        UserVariable("반", VariableType.SELECT),
        UserVariable("글", options=("A",)),
        UserVariable("날짜", VariableType.DATE, default="내일"),
    ] + [UserVariable(f"v{i}") for i in range(14)]
    assert declaration_errors(variables) == [
        "사용자 변수는 20개까지 선언할 수 있습니다.",
        "변수 이름에는 { } : + - @ # 를 쓸 수 없습니다: a:b",
        "반: 선택지는 겹치지 않게 1~20개여야 합니다.",
        "글: 선택지는 선택지 유형에만 둘 수 있습니다.",
        "기본값 날짜: 날짜는 YYYY-MM-DD 형식이어야 합니다.",
        "같은 이름의 사용자 변수가 있습니다: 링크",
        "시스템 변수와 이름이 겹칩니다: 기수",
    ]
