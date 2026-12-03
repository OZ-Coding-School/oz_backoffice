"""기수 서버 역할부여 규칙 (decisions G21, 계획 DB-11a, 원본 봇 `role_automation/guild.py`).

- 대상: 봇·서버 관리자(소유자·관리자 권한)·제외 역할·제외 닉네임 키워드를 뺀 멤버 중
  부여할 역할이 아직 없는 멤버.
- 닉네임 `과정코드_기수 2자리_이름`을 지킨 멤버만 명단과 이름으로 대조한다.
  베이스캠프 = 과정 CRM Base '최종선발', 과정-기수 = 우리 수강생 명단(`students`, G21).
- 결과(`summary`)는 원본 형식 그대로 실행 이력 result에 남긴다(대시보드·화면이 읽는다).
"""

import re
import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol

from app.contexts.discord.domain.guilds import (
    ADMINISTRATOR_BIT,
    BASECAMP_ROLE,
    GuildMember,
    GuildRole,
    cohort_role_name,
)
from app.contexts.discord.domain.schedule import RolePhase

NON_TARGET_ROLES = frozenset({"운영진", "관리자", "매니저"})
NON_TARGET_NICKNAME_KEYWORDS = ("멘토", "강사", "매니저", "관리자", "조교")
NICKNAME_REGEX = re.compile(
    r"^(?P<course>[A-Z]+)_(?P<cohort>[0-9]{2})_(?P<name>[가-힣A-Za-z]{2,10})$"
)
DISCORD_MESSAGE_LIMIT = 2000
MEMBER_LIST_LIMIT = 200  # 실행 결과 members에 이유마다 넣을 최대 인원

PHASE_LABELS = {RolePhase.BASECAMP: "베이스캠프", RolePhase.COURSE: "과정-기수"}

# 진행 단계 (progress.stage, 화면 문구는 프론트)
STAGE_FETCH_ROSTER = "FETCH_ROSTER"
STAGE_APPLY_ROLES = "APPLY_ROLES"
STAGE_UPDATE_AIRTABLE = "UPDATE_AIRTABLE"
STAGE_NOTIFY_DM = "NOTIFY_DM"
STAGE_RESULT_LOG = "RESULT_LOG"
# 체크포인트: 역할을 바꾼 멤버(ID → 닉네임), DM을 보낸 멤버, 결과 채널 메시지 ID
GRANTED = "granted"
DM_SENT = "dm_sent"
LOG_MESSAGE_ID = "log_message_id"

# 역할 부여 실패 세부 이유 → 결과 채널 문구
GRANT_FAILURE_REASONS = {
    "MISSING_PERMISSIONS": "봇 권한 부족",
    "ROLE_HIERARCHY": "봇 역할이 부여할 역할보다 아래에 있음",
    "MEMBER_LEFT": "서버를 나간 멤버",
    "UNKNOWN": "기타 오류",
}
UNKNOWN_MEMBER_CODE = 10007

NICKNAME_NOTIFICATION_MESSAGE = """안녕하세요 오즈코딩스쿨입니다.
원활한 캠프 활동을 위해서 아래의 내용을 따라 디스코드 서버 별명 변경을 부탁드립니다!

### [디스코드 프로필 별명 컨벤션 안내]
본인이 지원한 캠프를 확인하고 아래 양식에 따라 별명을 변경해주세요.

`과정_기수_성함` (예시. `{example}`)

### [별명 변경방법]
1. 디스코드의 검색 하기 옆 [멤버목록표시]를 클릭합니다.
2. 자신의 프로필을 찾아 클릭합니다.
3. [프로필 편집]을 누르고 [서버별 프로필 수정하기]를 클릭합니다.
4. 별명란의 별명을 변경해주세요!
5. [변경사항 저장] 을 누르면 완료!
"""

_FAILED_GROUP_TITLES = {
    "grant_failed": "역할 부여에 실패한 멤버",
    "unmatched": "에어테이블에서 찾을 수 없는 멤버",
    "other_cohort": "다른 과정-기수 닉네임을 사용 중인 멤버",
    "invalid_nickname": "닉네임 컨벤션을 지키지 않은 멤버",
    "dm_failed": "닉네임 안내 DM을 받지 못한 멤버",
}
_MARKDOWN_SPECIAL = re.compile(r"([\\*_~`|>])")


@dataclass(frozen=True, slots=True)
class MemberRef:
    """결과에 남기는 멤버 (디스코드 ID, 실행 시점 닉네임, 역할 부여 실패 이유)."""

    user_id: str
    name: str
    reason: str | None = None

    @classmethod
    def of(cls, member: GuildMember, reason: str | None = None) -> "MemberRef":
        return cls(user_id=member.id, name=member.name, reason=reason)

    def to_dict(self) -> dict[str, str]:
        data = {"user_id": self.user_id, "name": self.name}
        if self.reason is not None:
            data["reason"] = self.reason
        return data


@dataclass
class RoleUpdateResult:
    target_count: int = 0
    matched: list[str] = field(default_factory=list)  # 명단과 일치 (dry run이면 부여 예정)
    granted: list[str] = field(default_factory=list)
    grant_failed: list[MemberRef] = field(default_factory=list)
    unmatched: list[MemberRef] = field(default_factory=list)  # 규칙은 지켰지만 명단에 없음
    other_cohort: list[MemberRef] = field(default_factory=list)  # 다른 과정-기수 닉네임
    invalid_nickname: list[MemberRef] = field(default_factory=list)
    dm_sent: int | None = None
    dm_failed: list[MemberRef] = field(default_factory=list)
    airtable_updated: int = 0
    airtable_failed: int = 0

    def failed_groups(self) -> dict[str, list[MemberRef]]:
        """실패 이유 5가지 (화면·결과 채널에 이 순서로)."""
        return {
            "grant_failed": self.grant_failed,
            "unmatched": self.unmatched,
            "other_cohort": self.other_cohort,
            "invalid_nickname": self.invalid_nickname,
            "dm_failed": self.dm_failed,
        }

    def summary(self, *, limit: int = MEMBER_LIST_LIMIT) -> dict[str, Any]:
        """실행 이력 result: 집계와 이유별 멤버(이유마다 limit명, 넘친 수는 members_truncated)."""
        groups = self.failed_groups()
        return {
            "target_count": self.target_count,
            "matched_count": len(self.matched),
            "granted_count": len(self.granted),
            "grant_failed_count": len(self.grant_failed),
            "unmatched_count": len(self.unmatched),
            "other_cohort_count": len(self.other_cohort),
            "invalid_nickname_count": len(self.invalid_nickname),
            "dm_sent": self.dm_sent,
            "dm_failed": len(self.dm_failed),
            "airtable_updated": self.airtable_updated,
            "airtable_failed": self.airtable_failed,
            "members": {key: [r.to_dict() for r in refs[:limit]] for key, refs in groups.items()},
            "members_truncated": {
                key: len(refs) - limit for key, refs in groups.items() if len(refs) > limit
            },
        }


def grant_role_name(phase: RolePhase, bootcamp_code: str, cohort_number: int) -> str:
    if phase is RolePhase.BASECAMP:
        return BASECAMP_ROLE
    return cohort_role_name(bootcamp_code, cohort_number)


def find_role(roles: Iterable[GuildRole], name: str) -> GuildRole | None:
    return next((r for r in roles if r.name == name), None)


def is_non_target(
    member: GuildMember,
    roles: Mapping[str, GuildRole],
    *,
    guild_id: str,
    owner_id: str | None,
    excluded_roles: frozenset[str] = NON_TARGET_ROLES,
) -> bool:
    """제외: 서버 소유자, 관리자 권한(@everyone 포함), 제외 역할, 제외 닉네임 키워드."""
    if member.id == owner_id:
        return True
    everyone = roles.get(guild_id)
    permissions = everyone.permissions if everyone else 0
    names: list[str] = []
    for role_id in member.role_ids:
        role = roles.get(role_id)
        if role is not None:
            permissions |= role.permissions
            names.append(role.name)
    return (
        bool(permissions & ADMINISTRATOR_BIT)
        or any(name in excluded_roles for name in names)
        or any(keyword in member.name for keyword in NON_TARGET_NICKNAME_KEYWORDS)
    )


def classify_members(
    members: Iterable[GuildMember], bootcamp_code: str, cohort_number: int, result: RoleUpdateResult
) -> tuple[list[tuple[GuildMember, str]], list[GuildMember]]:
    """닉네임 규칙으로 나눈다 → ([(규칙을 지킨 이 기수 멤버, 이름)], [규칙 미준수 멤버]).
    다른 과정-기수 닉네임은 result.other_cohort에 넣는다."""
    parsed: list[tuple[GuildMember, str]] = []
    invalid: list[GuildMember] = []
    for member in members:
        match = NICKNAME_REGEX.fullmatch(member.name)
        if not match:
            invalid.append(member)
            continue
        if match["course"] != bootcamp_code or int(match["cohort"]) != cohort_number:
            result.other_cohort.append(MemberRef.of(member))
            continue
        parsed.append((member, match["name"]))
    return parsed, invalid


def merge_previous_granted(
    result: RoleUpdateResult, previous: Mapping[str, str], current_targets: set[str]
) -> dict[str, str]:
    """이전 시도에서 역할을 바꾼 멤버(이미 역할이 있어 이번 대상에서 빠짐)를
    대상·일치·성공 수에 더한다. 합친 멤버 {ID: 닉네임}."""
    merged = {uid: name for uid, name in previous.items() if uid not in current_targets}
    names = list(merged.values())
    result.target_count += len(names)
    result.matched = names + result.matched
    result.granted = names + result.granted
    return merged


def record_ids(nicknames: Iterable[str], students: Mapping[str, list[str]]) -> list[str]:
    """역할을 부여한 멤버 닉네임 → '디코' 체크가 필요한 레코드 ID (중복 제거)."""
    ids: list[str] = []
    for nickname in nicknames:
        match = NICKNAME_REGEX.fullmatch(nickname)
        if match:
            ids.extend(students.get(match["name"], []))
    return list(dict.fromkeys(ids))


def grant_failure_reason(
    status: int | None, code: int | None, *, bot_top_position: int | None, role_position: int
) -> str:
    """역할 부여 실패 → 세부 이유. status는 Discord HTTP 상태(Discord 오류가 아니면 None)."""
    if status == 404 and code == UNKNOWN_MEMBER_CODE:
        return "MEMBER_LEFT"
    if status == 403:
        if bot_top_position is not None and bot_top_position <= role_position:
            return "ROLE_HIERARCHY"
        return "MISSING_PERMISSIONS"
    return "UNKNOWN"


def nickname_message(bootcamp_code: str, cohort_number: int) -> str:
    return NICKNAME_NOTIFICATION_MESSAGE.format(
        example=f"{bootcamp_code}_{cohort_number:02d}_홍길동"
    )


def escape_markdown(text: str) -> str:
    return _MARKDOWN_SPECIAL.sub(r"\\\1", text)


def format_members(refs: Iterable[MemberRef]) -> str:
    lines = []
    for ref in refs:
        name = escape_markdown(ref.name)
        reason = GRANT_FAILURE_REASONS.get(ref.reason or "", ref.reason)
        lines.append(f"  - {name} ({reason})" if ref.reason else f"  - {name}")
    return "\n".join(lines)


def _not_granted_text(result: RoleUpdateResult) -> str:
    """역할을 받지 못한 인원 — 닉네임 규칙 미준수 멤버도 센다 (원본 사용자 결정)."""
    invalid = len(result.invalid_nickname)
    total = len(result.grant_failed) + invalid
    return f"{total} (닉네임 컨벤션 미준수 {invalid}명 포함)" if invalid else str(total)


def build_log_message(
    label: str, phase: RolePhase, grant_role: str, result: RoleUpdateResult, now_kst: datetime
) -> str:
    lines = [
        f"## [{now_kst.strftime('%Y년 %m월 %d일 %H:%M')}] {label} {PHASE_LABELS[phase]} "
        "역할부여 자동화 내역",
        f"- 부여 역할: {grant_role}",
        f"- 역할 미부여 멤버 수: {result.target_count}",
        f"- 역할 부여 성공: {len(result.granted)}",
        f"- 역할 부여 실패: {_not_granted_text(result)}",
    ]
    if phase is RolePhase.BASECAMP:
        lines.append(f"- 에어테이블 '디코' 업데이트 성공: {result.airtable_updated}")
        lines.append(f"- 에어테이블 '디코' 업데이트 실패: {result.airtable_failed}")
    lines.append(f"- 닉네임 컨벤션 미준수 멤버 수: {len(result.invalid_nickname)}")
    if result.dm_sent is not None:
        lines.append(f"- 닉네임 컨벤션 안내 DM 전송 성공: {result.dm_sent}")
        lines.append(f"- 닉네임 컨벤션 안내 DM 전송 실패: {len(result.dm_failed)}")
    for key, refs in result.failed_groups().items():
        if refs:
            lines.append(f"- {_FAILED_GROUP_TITLES[key]}\n{format_members(refs)}")
    return "\n".join(lines)


def split_message(message: str, limit: int = DISCORD_MESSAGE_LIMIT) -> list[str]:
    """줄 단위로 limit 안에 나눈다 (한 줄이 넘치면 그 줄을 자른다)."""
    chunks: list[str] = []
    current = ""
    for raw in message.split("\n"):
        line = raw[:limit]
        if current and len(current) + len(line) + 1 > limit:
            chunks.append(current)
            current = line
        else:
            current = f"{current}\n{line}" if current else line
    if current:
        chunks.append(current)
    return chunks


# ------------------------------------------------------------------ 포트
class RosterUnavailableError(Exception):
    """명단(Airtable)을 읽지 못함."""


class RoleRoster(Protocol):
    async def basecamp_students(self, crm_base_id: str, cohort_number: int) -> dict[str, list[str]]:
        """CRM Base '최종선발'의 그 기수 대상자 {이름: '디코' 체크가 필요한 레코드 ID}."""
        ...

    async def mark_discord_joined(self, crm_base_id: str, record_ids: list[str]) -> None: ...

    async def course_students(self, cohort_id: uuid.UUID) -> dict[str, list[str]]:
        """그 기수의 수강생 이름 {이름: []} (G21, 우리 students)."""
        ...


class MemberGateway(Protocol):
    """서버 멤버 조회·역할 변경·DM (봇 토큰). 실패하면 DiscordCallError."""

    async def members(self, guild_id: str) -> list[GuildMember]: ...
    async def add_member_role(
        self, guild_id: str, user_id: str, role_id: str, *, reason: str
    ) -> None: ...
    async def remove_member_role(
        self, guild_id: str, user_id: str, role_id: str, *, reason: str
    ) -> None: ...
    async def send_direct_message(self, user_id: str, content: str) -> None: ...
