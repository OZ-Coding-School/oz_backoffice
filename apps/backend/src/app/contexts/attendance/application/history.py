"""기수 출결 감시 설정 변경 이력 (decisions T29, 계획 AT-3b).

- 출처는 `audit_logs`: 그 기수 설정(`attendance_settings`의 `attendance.settings.*`)과
  기수가 속한 과정의 알림 채널 변경(`bootcamp`의 `academy.bootcamp.attendance_channel`).
- 최신순, uuid7 커서(`before`)로 페이지를 나눈다.
- 항목마다 바뀐 칸을 한국어 이름과 보기 좋은 값으로 요약한다. 처음 저장은 기본값과 비교한다.
- 복원은 하지 않는다(보기만, T29).
"""

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal, Protocol

from app.contexts.attendance.application.settings_service import AttendanceDirectory, snapshot
from app.contexts.attendance.domain.enums import DM_CATEGORIES
from app.contexts.attendance.domain.repositories import AttendanceSettingsRepository
from app.contexts.attendance.domain.settings import AttendanceSettings
from app.contexts.audit.domain.entities import AuditLog
from app.shared.errors import NotFoundError

SETTINGS_TARGET = "attendance_settings"
BOOTCAMP_TARGET = "bootcamp"
CHANNEL_ACTION = "academy.bootcamp.attendance_channel"
CHANNEL_FIELD = "attendance_slack_channel_id"

HistoryKind = Literal["update", "start", "stop", "status", "alert_channel"]
KINDS: dict[str, HistoryKind] = {
    "attendance.settings.update": "update",
    "attendance.settings.start": "start",
    "attendance.settings.stop": "stop",
    "attendance.settings.status": "status",
    CHANNEL_ACTION: "alert_channel",
}

STATUS_LABELS = {
    "DRAFT": "준비 중",
    "RUNNING": "감시 중",
    "PAUSED": "중지",
    "COMPLETED": "종료",
    "ARCHIVED": "보관",
}
ADMIN_BASIS_LABELS = {"PER_BREAK": "회당 휴식시간 초과", "DAILY_TOTAL": "휴식시간 총량 초과"}
DM_LABELS = {
    "LATE_ENTRY": "지각 입실",
    "NO_ENTRY": "미입실",
    "EARLY_EXIT": "조기 퇴실",
    "BREAK_OVER_LIMIT": "회당 휴식시간 초과",
    "DAILY_BREAK_OVER_LIMIT": "휴식시간 총량 초과",
}
WEEKDAYS = "월화수목금토일"
CLOSED_DAYS_SHOWN = 3


def _clock(value: Any) -> str:
    return f"{int(value) // 60:02d}:{int(value) % 60:02d}"


def _minutes(value: Any) -> str:
    return f"{int(value)}분"


def _switch(value: Any) -> str:
    return "켜짐" if value else "꺼짐"


def _days(value: Any) -> str:
    return ", ".join(WEEKDAYS[int(d) - 1] for d in sorted(value))


def _dates(value: Any) -> str:
    days = sorted(str(d) for d in value)
    if not days:
        return "없음"
    shown = ", ".join(days[:CLOSED_DAYS_SHOWN])
    rest = len(days) - CLOSED_DAYS_SHOWN
    return f"{shown} 외 {rest}일" if rest > 0 else shown


def _label_of(labels: dict[str, str]) -> Callable[[Any], str]:
    return lambda value: labels.get(str(value), str(value))


# 스냅샷 칸 → (이름, 값 표시). 없는 칸(revision 등)은 요약하지 않는다.
FIELDS: dict[str, tuple[str, Callable[[Any], str]]] = {
    "status": ("운영 상태", _label_of(STATUS_LABELS)),
    "monitoring_enabled": ("감시", _switch),
    "notifications_enabled": ("발송", _switch),
    "notify_slack": ("Slack 알림", _switch),
    "notify_discord": ("Discord DM", _switch),
    "zep_log_channel_id": ("ZEP 로그 채널", str),
    "class_days": ("수업 요일", _days),
    "entry_minute": ("일정 시작", _clock),
    "exit_minute": ("일정 종료", _clock),
    "late_grace_minutes": ("ZEP 미입실 유예", _minutes),
    "checkout_deadline_minutes": ("퇴실 마감(종료 후)", _minutes),
    "lunch_start_minute": ("점심 시작", _clock),
    "lunch_end_minute": ("점심 종료", _clock),
    "closed_days": ("출결 휴강일", _dates),
    "break_limit_minutes": ("1회 휴식 제한", _minutes),
    # T37에서 지운 칸: 예전 이력을 읽을 수 있게 이름만 남긴다
    "daily_break_limit_minutes": ("하루 휴식 총량", _minutes),
    "admin_basis": ("행정 처리 기준", _label_of(ADMIN_BASIS_LABELS)),
    "reentry_wait_minutes": ("재입실 대기", _minutes),
    CHANNEL_FIELD: ("과정 알림 채널", str),
}


@dataclass(frozen=True, slots=True)
class FieldChange:
    field: str  # 스냅샷 칸 (DM 문구는 `dm_messages.LATE_ENTRY`)
    label: str
    before: str | None
    after: str | None


@dataclass(frozen=True, slots=True)
class HistoryEntry:
    id: uuid.UUID
    kind: HistoryKind
    actor_user_id: uuid.UUID | None
    created_at: datetime
    changes: tuple[FieldChange, ...]
    before: dict[str, Any] | None
    after: dict[str, Any] | None


@dataclass(frozen=True, slots=True)
class HistoryPage:
    items: tuple[HistoryEntry, ...]
    next_before: uuid.UUID | None  # 다음 페이지 커서 (없으면 끝)


class AuditReader(Protocol):
    async def list_for_targets(
        self,
        targets: list[tuple[str, uuid.UUID]],
        *,
        actions: frozenset[str],
        limit: int = 50,
        before: uuid.UUID | None = None,
    ) -> list[AuditLog]: ...


def _show(field: str, value: Any) -> str | None:
    if value is None:
        return None
    return FIELDS[field][1](value)


def summarize(
    before: dict[str, Any] | None, after: dict[str, Any] | None, *, baseline: dict[str, Any]
) -> tuple[FieldChange, ...]:
    """전·후 스냅샷에서 바뀐 칸. 전이 없으면(처음 저장) baseline(기본값)과 비교한다."""
    old, new = before if before is not None else baseline, after or {}
    changes: list[FieldChange] = []
    for field, (label, _) in FIELDS.items():
        if field not in new and field not in old:
            continue
        a, b = old.get(field), new.get(field)
        if field == "closed_days":
            a, b = sorted(a or []), sorted(b or [])
        if a != b:
            changes.append(FieldChange(field, label, _show(field, a), _show(field, b)))
    old_dm, new_dm = old.get("dm_messages") or {}, new.get("dm_messages") or {}
    for category in DM_CATEGORIES:
        key = str(category)
        if old_dm.get(key) != new_dm.get(key):
            changes.append(
                FieldChange(
                    f"dm_messages.{key}",
                    f"DM 문구 · {DM_LABELS[key]}",
                    old_dm.get(key),
                    new_dm.get(key),
                )
            )
    return tuple(changes)


def _channel_only(data: dict[str, Any] | None) -> dict[str, Any] | None:
    """과정 기록의 스냅샷에서 알림 채널만 보여 준다 (과정의 다른 칸은 이 이력과 무관)."""
    return None if data is None else {CHANNEL_FIELD: data.get(CHANNEL_FIELD)}


class AttendanceHistoryService:
    def __init__(
        self,
        *,
        settings: AttendanceSettingsRepository,
        directory: AttendanceDirectory,
        audit: AuditReader,
    ) -> None:
        self._settings = settings
        self._directory = directory
        self._audit = audit

    async def page(
        self, cohort_id: uuid.UUID, *, limit: int = 50, before: uuid.UUID | None = None
    ) -> HistoryPage:
        cohort = await self._directory.cohort(cohort_id)
        if cohort is None:
            raise NotFoundError("기수를 찾을 수 없습니다.", code="cohort_not_found")
        targets = [(BOOTCAMP_TARGET, cohort.bootcamp_id)]
        current = await self._settings.get_by_cohort(cohort_id)
        if current is not None:
            targets.append((SETTINGS_TARGET, current.id))
        logs = await self._audit.list_for_targets(
            targets, actions=frozenset(KINDS), limit=limit + 1, before=before
        )
        page = logs[:limit]
        baseline = snapshot(AttendanceSettings(cohort_id=cohort_id))
        items = tuple(self._entry(log, baseline) for log in page)
        return HistoryPage(items=items, next_before=page[-1].id if len(logs) > limit else None)

    @staticmethod
    def _entry(log: AuditLog, baseline: dict[str, Any]) -> HistoryEntry:
        kind = KINDS[log.action]
        before, after = log.before, log.after
        if kind == "alert_channel":
            before, after = _channel_only(before), _channel_only(after)
            changes = summarize(before or {CHANNEL_FIELD: None}, after, baseline={})
        else:
            changes = summarize(before, after, baseline=baseline)
        return HistoryEntry(
            id=log.id,
            kind=kind,
            actor_user_id=log.actor_user_id,
            created_at=log.created_at,
            changes=changes,
            before=before,
            after=after,
        )
