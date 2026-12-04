"""메시지 본문 변수 (decisions G12, 원본 `${key}` 체계를 다시 설계).

본문에 한글 이름 그대로 `{기수}`를 쓰고 그대로 저장한다. 중괄호 글자는 `{{`·`}}`.

- 날짜 변수: 기본 형식 `M월 D일`, `:` 뒤에 형식(`{개강일:M/D(요일)}`), `+`·`-`로 일·주 계산
  (`{개강일+2주:M/D}`). D-day는 `{종강까지}`와 `{D-day:날짜 변수}`.
- 멘션은 역할·채널만: `{@역할:이름}`·`{#채널:이름}`·`{기수 역할}`은
  `<@&role:이름>`·`<#channel:이름>` 토큰으로 두고 보낼 때 그 서버에서 이름으로 찾는다
  (없으면 `@이름`·`#이름` 글자, `resolve_mentions`).
- 담당자 변수 `{운영 매니저}`·`{조교}`는 태그(`<@디스코드 ID>`, ID가 없으면 이름 글자),
  여러 명이면 쉼표. 담당자가 없으면 변수 이름 글자(`조교`) 그대로 (G29).
- 사용자 변수는 템플릿에 선언한다(유형 텍스트·링크·날짜·숫자·선택지, 20개, 작업 공통·대상 기수별).
"""

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from enum import StrEnum

from app.shared.time import business_date

MESSAGE_LIMIT = 2000
MAX_USER_VARIABLES = 20
MAX_VALUE_LENGTH = 500
MAX_NAME_LENGTH = 20
MAX_OPTIONS = 20
MAX_OPTION_LENGTH = 50
DEFAULT_DATE_FORMAT = "M월 D일"
ROLE_MENTION = "<@&role:{name}>"
CHANNEL_MENTION = "<#channel:{name}>"
_NAME_FORBIDDEN = set("{}:+-@#")
_WEEKDAYS = ("월요일", "화요일", "수요일", "목요일", "금요일", "토요일", "일요일")
_CALC = re.compile(r"^(?P<name>.*?)\s*(?:(?P<sign>[+-])\s*(?P<n>\d{1,3})\s*(?P<unit>일|주))?$")
_NUMBER = re.compile(r"^-?\d{1,15}(\.\d{1,6})?$")
ROLE_PREFIX, CHANNEL_PREFIX, DDAY_PREFIX = "@역할:", "#채널:", "D-day:"


class VariableKind(StrEnum):
    COHORT = "COHORT"  # 기수 정보
    SEND_TIME = "SEND_TIME"  # 발송 시점
    STAFF = "STAFF"  # 기수 담당자 (태그)


class ValueKind(StrEnum):
    TEXT = "TEXT"
    DATE = "DATE"  # 형식·계산·D-day를 쓸 수 있다
    MENTION = "MENTION"


class VariableType(StrEnum):
    """사용자 변수 유형."""

    TEXT = "TEXT"
    URL = "URL"
    DATE = "DATE"  # 값은 YYYY-MM-DD
    NUMBER = "NUMBER"
    SELECT = "SELECT"


class VariableInput(StrEnum):
    TASK = "TASK"  # 작업 공통: 작업 등록·수정에서 한 번
    COHORT = "COHORT"  # 대상 기수별: 대상 기수마다


@dataclass(frozen=True, slots=True)
class SystemVariable:
    name: str
    kind: VariableKind
    value_kind: ValueKind
    description: str


SYSTEM_VARIABLES: tuple[SystemVariable, ...] = (
    SystemVariable("과정 코드", VariableKind.COHORT, ValueKind.TEXT, "예: AH"),
    SystemVariable("과정명", VariableKind.COHORT, ValueKind.TEXT, "예: AI 헬스케어"),
    SystemVariable("기수", VariableKind.COHORT, ValueKind.TEXT, "예: 3기"),
    SystemVariable(
        "기수 역할", VariableKind.COHORT, ValueKind.MENTION, "기수 역할 태그 (예: @AH 3기)"
    ),
    SystemVariable("개강일", VariableKind.COHORT, ValueKind.DATE, "예: 3월 2일"),
    SystemVariable("종강일", VariableKind.COHORT, ValueKind.DATE, "예: 8월 28일"),
    SystemVariable("발송일", VariableKind.SEND_TIME, ValueKind.DATE, "예: 10월 23일"),
    SystemVariable("요일", VariableKind.SEND_TIME, ValueKind.TEXT, "발송일의 요일 (예: 금요일)"),
    SystemVariable(
        "주차", VariableKind.SEND_TIME, ValueKind.TEXT, "개강일 기준 (예: 4주차, 개강 전이면 빈 값)"
    ),
    SystemVariable(
        "일차",
        VariableKind.SEND_TIME,
        ValueKind.TEXT,
        "개강일 기준 (예: 23일차, 개강 전이면 빈 값)",
    ),
    SystemVariable(
        "종강까지", VariableKind.SEND_TIME, ValueKind.TEXT, "예: D-30, 종강일은 D-DAY, 지나면 빈 값"
    ),
    SystemVariable(
        "운영 매니저",
        VariableKind.STAFF,
        ValueKind.MENTION,
        "과정 담당 운영 매니저 태그 (여러 명이면 쉼표)",
    ),
    SystemVariable("조교", VariableKind.STAFF, ValueKind.MENTION, "기수 담당 조교 태그"),
)
SYSTEM_BY_NAME: dict[str, SystemVariable] = {v.name: v for v in SYSTEM_VARIABLES}
DATE_FORMAT_TOKENS = ("YYYY", "YY", "MM", "M", "DD", "D", "요일요일", "요일")


# ------------------------------------------------------------------ 사용자 변수
@dataclass(frozen=True, slots=True)
class UserVariable:
    name: str
    type: VariableType = VariableType.TEXT
    input: VariableInput = VariableInput.TASK
    default: str | None = None
    options: tuple[str, ...] = ()  # 선택지 유형만
    description: str | None = None

    @property
    def value_kind(self) -> ValueKind:
        return ValueKind.DATE if self.type is VariableType.DATE else ValueKind.TEXT


def value_error(variable: UserVariable, value: str) -> str | None:
    """유형별 값 검사. 문제가 없으면 None."""
    if len(value) > MAX_VALUE_LENGTH:
        return f"{variable.name}: {MAX_VALUE_LENGTH}자를 넘을 수 없습니다."
    if variable.type is VariableType.URL and not re.fullmatch(r"https?://\S+", value):
        return f"{variable.name}: http:// 또는 https://로 시작하는 링크여야 합니다."
    if variable.type is VariableType.DATE:
        try:
            date.fromisoformat(value)
        except ValueError:
            return f"{variable.name}: 날짜는 YYYY-MM-DD 형식이어야 합니다."
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            return f"{variable.name}: 날짜는 YYYY-MM-DD 형식이어야 합니다."
    if variable.type is VariableType.NUMBER and not _NUMBER.fullmatch(value):
        return f"{variable.name}: 숫자여야 합니다."
    if variable.type is VariableType.SELECT and value not in variable.options:
        return f"{variable.name}: 선택지 중 하나여야 합니다."
    return None


def name_error(name: str) -> str | None:
    if not name or name != name.strip() or len(name) > MAX_NAME_LENGTH:
        return f"변수 이름은 앞뒤 공백 없이 1~{MAX_NAME_LENGTH}자여야 합니다: {name!r}"
    if _NAME_FORBIDDEN & set(name):
        return f"변수 이름에는 {{ }} : + - @ # 를 쓸 수 없습니다: {name}"
    if name.startswith("D-day"):
        return f"변수 이름은 D-day로 시작할 수 없습니다: {name}"
    return None


def declaration_errors(variables: Sequence[UserVariable]) -> list[str]:
    """사용자 변수 선언 검사: 개수·이름 규칙·중복·시스템 변수와 겹침·선택지·기본값."""
    errors: list[str] = []
    if len(variables) > MAX_USER_VARIABLES:
        errors.append(f"사용자 변수는 {MAX_USER_VARIABLES}개까지 선언할 수 있습니다.")
    names = [v.name for v in variables]
    for variable in variables:
        if (problem := name_error(variable.name)) is not None:
            errors.append(problem)
        if variable.type is VariableType.SELECT:
            opts = variable.options
            if not 1 <= len(opts) <= MAX_OPTIONS or len(set(opts)) != len(opts):
                errors.append(
                    f"{variable.name}: 선택지는 겹치지 않게 1~{MAX_OPTIONS}개여야 합니다."
                )
            elif any(not o.strip() or len(o) > MAX_OPTION_LENGTH for o in opts):
                errors.append(f"{variable.name}: 선택지는 1~{MAX_OPTION_LENGTH}자여야 합니다.")
        elif variable.options:
            errors.append(f"{variable.name}: 선택지는 선택지 유형에만 둘 수 있습니다.")
        if variable.default and (problem := value_error(variable, variable.default)):
            errors.append(f"기본값 {problem}")
    duplicated = sorted({n for n in names if names.count(n) > 1})
    if duplicated:
        errors.append(f"같은 이름의 사용자 변수가 있습니다: {', '.join(duplicated)}")
    reserved = sorted(set(names) & SYSTEM_BY_NAME.keys())
    if reserved:
        errors.append(f"시스템 변수와 이름이 겹칩니다: {', '.join(reserved)}")
    return errors


# ------------------------------------------------------------------ 본문 해석
@dataclass(frozen=True, slots=True)
class VarToken:
    name: str
    offset_days: int = 0
    date_format: str | None = None
    has_calc: bool = False
    source: str = ""  # 원래 글자 (값이 없을 때 그대로 둔다)


@dataclass(frozen=True, slots=True)
class DdayToken:
    name: str
    source: str = ""


@dataclass(frozen=True, slots=True)
class MentionToken:
    kind: str  # "role" | "channel"
    name: str


Part = str | VarToken | DdayToken | MentionToken


def _parse_inner(inner: str, source: str) -> Part:
    """중괄호 안을 토큰으로. 문제가 있으면 ValueError(오류 문장)."""
    text = inner.strip()
    if text.startswith(ROLE_PREFIX) or text.startswith(CHANNEL_PREFIX):
        kind = "role" if text.startswith(ROLE_PREFIX) else "channel"
        name = text[len(ROLE_PREFIX if kind == "role" else CHANNEL_PREFIX) :].strip()
        if not name:
            raise ValueError(
                f"멘션할 {'역할' if kind == 'role' else '채널'} 이름이 없습니다: {source}"
            )
        return MentionToken(kind, name)
    if text.startswith(DDAY_PREFIX):
        name = text[len(DDAY_PREFIX) :].strip()
        if not name:
            raise ValueError(f"D-day를 셀 날짜 변수가 없습니다: {source}")
        return DdayToken(name, source)
    head, sep, fmt = text.partition(":")
    if sep and not fmt.strip():
        raise ValueError(f"':' 뒤에 날짜 형식이 없습니다: {source}")
    match = _CALC.match(head.strip())
    if match is None or not match.group("name"):
        raise ValueError(f"변수 이름이 없습니다: {source}")
    offset = 0
    if match.group("sign"):
        offset = int(match.group("n")) * (7 if match.group("unit") == "주" else 1)
        offset = -offset if match.group("sign") == "-" else offset
    return VarToken(
        name=match.group("name"),
        offset_days=offset,
        date_format=fmt.strip() if sep else None,
        has_calc=bool(match.group("sign")),
        source=source,
    )


def parse_body(body: str) -> tuple[list[Part], list[str]]:
    """본문 → 글자·토큰 목록. 문법 오류는 문장으로 모은다."""
    parts: list[Part] = []
    errors: list[str] = []
    text: list[str] = []
    i = 0
    while i < len(body):
        char = body[i]
        if body.startswith("{{", i) or body.startswith("}}", i):
            text.append(char)
            i += 2
            continue
        if char == "}":
            errors.append("여는 { 없이 } 가 있습니다. } 글자는 }}로 씁니다.")
            i += 1
            continue
        if char != "{":
            text.append(char)
            i += 1
            continue
        end = body.find("}", i + 1)
        nested = body.find("{", i + 1)
        if end == -1 or (nested != -1 and nested < end):
            errors.append("닫는 } 가 없는 변수가 있습니다. { 글자는 {{로 씁니다.")
            text.append(char)
            i += 1
            continue
        source = body[i : end + 1]
        try:
            token = _parse_inner(body[i + 1 : end], source)
        except ValueError as e:
            errors.append(str(e))
        else:
            if text:
                parts.append("".join(text))
                text = []
            parts.append(token)
        i = end + 1
    if text:
        parts.append("".join(text))
    return parts, errors


def _kind_of(name: str, user: Mapping[str, UserVariable]) -> ValueKind | None:
    if name in SYSTEM_BY_NAME:
        return SYSTEM_BY_NAME[name].value_kind
    if name in user:
        return user[name].value_kind
    return None


def body_errors(body: str, variables: Sequence[UserVariable] = ()) -> list[str]:
    """본문 검사: 문법, 없는 변수, 날짜가 아닌 변수의 형식·계산·D-day, 글자 수."""
    parts, errors = parse_body(body)
    user = {v.name: v for v in variables}
    unknown: list[str] = []
    for part in parts:
        if isinstance(part, VarToken | DdayToken):
            kind = _kind_of(part.name, user)
            if kind is None:
                unknown.append(part.name)
            elif kind is not ValueKind.DATE and (
                isinstance(part, DdayToken) or part.has_calc or part.date_format is not None
            ):
                errors.append(f"날짜 변수에만 형식·계산·D-day를 쓸 수 있습니다: {part.source}")
    if unknown:
        errors.append(f"정의되지 않은 변수가 있습니다: {', '.join(dict.fromkeys(unknown))}")
    if len(body) > MESSAGE_LIMIT:
        errors.append(f"본문은 {MESSAGE_LIMIT}자까지 쓸 수 있습니다.")
    return errors


def used_names(body: str) -> set[str]:
    parts, _ = parse_body(body)
    return {p.name for p in parts if isinstance(p, VarToken | DdayToken)}


# ------------------------------------------------------------------ 날짜
def format_date(value: date, fmt: str = DEFAULT_DATE_FORMAT) -> str:
    weekday = _WEEKDAYS[value.weekday()]
    replacements: dict[str, Callable[[], str]] = {
        "YYYY": lambda: f"{value.year:04d}",
        "YY": lambda: f"{value.year % 100:02d}",
        "MM": lambda: f"{value.month:02d}",
        "M": lambda: str(value.month),
        "DD": lambda: f"{value.day:02d}",
        "D": lambda: str(value.day),
        "요일요일": lambda: weekday,
        "요일": lambda: weekday[0],
    }
    out: list[str] = []
    i = 0
    while i < len(fmt):
        token = next((t for t in DATE_FORMAT_TOKENS if fmt.startswith(t, i)), None)
        if token is None:
            out.append(fmt[i])
            i += 1
        else:
            out.append(replacements[token]())
            i += len(token)
    return "".join(out)


def d_day(target: date, today: date) -> str:
    days = (target - today).days
    if days == 0:
        return "D-DAY"
    return f"D-{days}" if days > 0 else ""


# ------------------------------------------------------------------ 치환
@dataclass(frozen=True, slots=True)
class StaffMember:
    name: str
    discord_user_id: str | None


@dataclass(frozen=True, slots=True)
class CohortContext:
    """치환에 쓰는 기수 정보 (과정·기수·담당자)."""

    bootcamp_code: str
    bootcamp_name: str
    cohort_number: int
    start_date: date
    end_date: date
    managers: tuple[StaffMember, ...] = ()
    assistants: tuple[StaffMember, ...] = ()


def _staff(members: Sequence[StaffMember], fallback: str) -> str:
    """담당자 태그. 담당자가 없으면 변수 이름 글자 그대로 (G29: 빈 값 대신 '조교'·'운영 매니저')."""
    if not members:
        return fallback
    return ", ".join(f"<@{m.discord_user_id}>" if m.discord_user_id else m.name for m in members)


_STAFF_MEMBERS: dict[str, Callable[[CohortContext], Sequence[StaffMember]]] = {
    "운영 매니저": lambda c: c.managers,
    "조교": lambda c: c.assistants,
}


def system_values(context: CohortContext, at: datetime) -> dict[str, str | date]:
    """시스템 변수 값. 날짜 변수는 date, 나머지는 글자(멘션은 토큰)."""
    today = business_date(at)
    since_start = (today - context.start_date).days
    return {
        "과정 코드": context.bootcamp_code,
        "과정명": context.bootcamp_name,
        "기수": f"{context.cohort_number}기",
        "기수 역할": ROLE_MENTION.format(name=f"{context.bootcamp_code} {context.cohort_number}기"),
        "개강일": context.start_date,
        "종강일": context.end_date,
        "발송일": today,
        "요일": _WEEKDAYS[today.weekday()],
        "주차": f"{since_start // 7 + 1}주차" if since_start >= 0 else "",
        "일차": f"{since_start + 1}일차" if since_start >= 0 else "",
        "종강까지": d_day(context.end_date, today),
        "운영 매니저": _staff(context.managers, "운영 매니저"),
        "조교": _staff(context.assistants, "조교"),
    }


def preview_values(context: CohortContext, at: datetime) -> dict[str, str]:
    """화면에 보여줄 시스템 변수 값 (날짜는 기본 형식)."""
    return {
        name: format_date(value) if isinstance(value, date) else value
        for name, value in system_values(context, at).items()
    }


def user_values(
    variables: Sequence[UserVariable],
    task_values: Mapping[str, str] | None,
    target_values: Mapping[str, str] | None,
) -> tuple[dict[str, str | date], list[str]]:
    """사용자 변수 값: 입력 방식의 값 → 기본값. (값, 값이 없는 변수 이름)."""
    values: dict[str, str | date] = {}
    missing: list[str] = []
    for variable in variables:
        source = target_values if variable.input is VariableInput.COHORT else task_values
        value = (source or {}).get(variable.name) or variable.default
        if not value or value_error(variable, value) is not None:
            missing.append(variable.name)  # 값이 없거나 유형에 맞지 않으면 채우지 않는다
        elif variable.type is VariableType.DATE:
            values[variable.name] = date.fromisoformat(value)
        else:
            values[variable.name] = value
    return values, missing


@dataclass(frozen=True, slots=True)
class Mentions:
    roles: list[str] = field(default_factory=list)
    channels: list[str] = field(default_factory=list)
    users: list[str] = field(default_factory=list)  # 디스코드 사용자 ID
    user_names: dict[str, str] = field(
        default_factory=dict
    )  # 태그한 담당자 ID → 이름 (미리보기, G27)


@dataclass(frozen=True, slots=True)
class RenderResult:
    body: str  # 값이 없는 변수는 원래 글자 그대로
    missing: list[str]  # 본문에 쓴 변수 중 값이 없는 것
    mentions: Mentions
    warnings: list[str]  # 보낼 수는 있지만 확인할 것 (담당자 없음 등)

    @property
    def length(self) -> int:
        return len(self.body)

    @property
    def too_long(self) -> bool:
        return self.length > MESSAGE_LIMIT

    def error(self) -> str | None:
        """보낼 수 없는 이유 (값 없음·2000자 초과). 보낼 수 있으면 None."""
        if self.missing:
            return f"값이 없는 변수가 있습니다: {', '.join(self.missing)}"
        if self.too_long:
            return f"변수를 채운 본문이 {MESSAGE_LIMIT}자를 넘습니다 ({self.length}자)."
        return None


_USER_MENTION = re.compile(r"<@(\d+)>")


def render_message(
    body: str,
    *,
    context: CohortContext,
    at: datetime,
    variables: Sequence[UserVariable] = (),
    task_values: Mapping[str, str] | None = None,
    target_values: Mapping[str, str] | None = None,
) -> RenderResult:
    """본문을 기수·발송 시점·담당자·사용자 변수로 채운다. 문법은 저장할 때 검사했다고 가정한다."""
    parts, _ = parse_body(body)
    user, missing_user = user_values(variables, task_values, target_values)
    values = {**system_values(context, at), **user}
    today = business_date(at)
    out: list[str] = []
    missing: list[str] = []
    roles: list[str] = []
    channels: list[str] = []
    warnings: list[str] = []
    for part in parts:
        if isinstance(part, str):
            out.append(part)
        elif isinstance(part, MentionToken):
            target = roles if part.kind == "role" else channels
            template = ROLE_MENTION if part.kind == "role" else CHANNEL_MENTION
            target.append(part.name)
            out.append(template.format(name=part.name))
        elif isinstance(part, DdayToken):
            value = values.get(part.name)
            if isinstance(value, date):
                out.append(d_day(value, today))
            else:
                missing.append(part.name)
                out.append(part.source)
        else:
            value = values.get(part.name)
            if value is None or part.name in missing_user:
                missing.append(part.name)
                out.append(part.source)
            elif isinstance(value, date):
                shifted = value + timedelta(days=part.offset_days)
                out.append(format_date(shifted, part.date_format or DEFAULT_DATE_FORMAT))
            else:
                if part.name == "기수 역할":
                    roles.append(f"{context.bootcamp_code} {context.cohort_number}기")
                if part.name in _STAFF_MEMBERS and not _STAFF_MEMBERS[part.name](context):
                    warnings.append(f"{part.name}가 정해지지 않아 '{part.name}' 글자로 나갑니다.")
                out.append(value)
    rendered = "".join(out)
    users = list(dict.fromkeys(_USER_MENTION.findall(rendered)))
    staff = {
        m.discord_user_id: m.name
        for m in (*context.managers, *context.assistants)
        if m.discord_user_id
    }
    return RenderResult(
        body=rendered,
        missing=list(dict.fromkeys(missing)),
        mentions=Mentions(
            roles=list(dict.fromkeys(roles)),
            channels=list(dict.fromkeys(channels)),
            users=users,
            user_names={u: staff[u] for u in users if u in staff},
        ),
        warnings=list(dict.fromkeys(warnings)),
    )


_ROLE_TOKEN = re.compile(r"<@&role:([^>]+)>")
_CHANNEL_TOKEN = re.compile(r"<#channel:([^>]+)>")


def resolve_mentions(body: str, role_ids: Mapping[str, str], channel_ids: Mapping[str, str]) -> str:
    """보낼 때: 역할·채널 이름 토큰을 그 서버의 ID 멘션으로 (없으면 `@이름`·`#이름` 글자)."""
    body = _ROLE_TOKEN.sub(
        lambda m: f"<@&{role_ids[m[1]]}>" if m[1] in role_ids else f"@{m[1]}", body
    )
    return _CHANNEL_TOKEN.sub(
        lambda m: f"<#{channel_ids[m[1]]}>" if m[1] in channel_ids else f"#{m[1]}", body
    )
