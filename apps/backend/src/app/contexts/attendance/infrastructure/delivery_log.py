"""출결 발송 이력 저장소 (FA-6, decisions T97).

목록은 만든 시각 최신순(기존 인덱스 `(cohort_id, created_at)`), 커서는 (만든 시각, id)다.
확인 처리는 상태가 바뀌지 않았을 때만(전송 실패·확인 필요) 한 문장으로 바꾼다.
"""

import json
import uuid
from datetime import date, datetime
from typing import Any

from tortoise import connections

from app.contexts.attendance.domain.delivery import MAX_MANUAL_RETRIES
from app.contexts.attendance.domain.delivery_log import (
    REVIEWABLE_STATUSES,
    VISIBLE_STATUSES,
    DeliveryCounts,
    DeliveryLogEntry,
    DeliveryLogQuery,
    DeliveryTab,
    DeliveryTransition,
    HistoryLink,
    ReviewAction,
    filter_of,
    filter_statuses,
)
from app.contexts.attendance.domain.enums import (
    DeliveryChannel,
    DeliveryKind,
    DeliveryStatus,
    HistoryType,
)
from app.contexts.attendance.infrastructure.repositories import _slack_content

_COLUMNS = """
d.id, d.cohort_id, d.kind, d.channel, d.message, d.status, d.error, d.created_at, d.sending_at,
coalesce(d.student_id, h.student_id, vr.student_id) AS student_id, d.history_id, d.attempts,
d.manual_retries,
d.provider_channel_id, d.reviewed_at, d.reviewed_by_id, d.review_decision
"""

# Slack 즉시 알림은 발송 행에 수강생이 없어 근거 히스토리의 수강생을, 휴가 Slack 알림은 신청한
# 수강생을 쓴다 (V16). 보내지 못한 휴가 Slack 알림은 보낼 예정이던 문구(`draft`)도 찾는다.
# $2 채널, $3 상태들, $4 검색어(ILIKE 패턴, 없으면 NULL), $5 이름이 맞는 수강생 id, $6 그 문자열
_SEARCH = """
d.cohort_id = $1 AND d.status = ANY($3::text[])
AND ($2::text IS NULL OR d.channel = $2::text)
AND ($4::text IS NULL
     OR coalesce(d.student_id, h.student_id, vr.student_id) = ANY($5::uuid[])
     OR coalesce(d.message->'student_ids', '[]'::jsonb) ?| $6::text[]
     OR d.message->>'content' ILIKE $4
     OR (d.message->'slack')::text ILIKE $4
     OR (d.kind = 'VACATION_ALERT' AND NOT (d.message ? 'slack')
         AND (d.message->'draft')::text ILIKE $4))
"""

_LIST = """
SELECT __COLUMNS__, h.attend_date AS history_date
FROM attendance_deliveries d
LEFT JOIN attendance_histories h ON h.id = d.history_id
LEFT JOIN vacation_requests vr ON vr.id = d.vacation_request_id
WHERE __SEARCH__
  AND ($7::timestamptz IS NULL OR (d.created_at, d.id) < ($7::timestamptz, $8::text))
ORDER BY d.created_at DESC, d.id DESC
LIMIT $9
"""

_COUNTS = """
SELECT d.channel, d.status, count(*) AS n
FROM attendance_deliveries d
LEFT JOIN attendance_histories h ON h.id = d.history_id
LEFT JOIN vacation_requests vr ON vr.id = d.vacation_request_id
WHERE __SEARCH__
GROUP BY d.channel, d.status
"""

_GET = """
SELECT __COLUMNS__, d.transitions,
       h.id AS h_id, h.type AS h_type, h.attend_date AS history_date, h.occurred_at AS h_at
FROM attendance_deliveries d
LEFT JOIN attendance_histories h ON h.id = d.history_id
LEFT JOIN vacation_requests vr ON vr.id = d.vacation_request_id
WHERE d.cohort_id = $1 AND d.id = $2
"""

_DELIVERED = """
UPDATE attendance_deliveries
SET status = 'SENT', lease_until = NULL, reviewed_at = $3, reviewed_by_id = $4,
    review_decision = 'DELIVERED',
    transitions = transitions || jsonb_build_array(
        jsonb_build_object('at', $5::text, 'status', 'SENT', 'reason', 'reviewed_delivered'))
WHERE cohort_id = $1 AND id = $2 AND status = ANY($6::text[])
RETURNING id
"""

_RESEND = """
UPDATE attendance_deliveries
SET status = 'PENDING', due_at = $3, attempts = 0, error = NULL, lease_until = NULL,
    manual_retries = manual_retries + 1, reviewed_at = $3, reviewed_by_id = $4,
    review_decision = 'NOT_DELIVERED',
    transitions = transitions || jsonb_build_array(
        jsonb_build_object('at', $5::text, 'status', 'PENDING', 'reason', 'manual_retry'))
WHERE cohort_id = $1 AND id = $2 AND status = ANY($6::text[]) AND manual_retries < $7
RETURNING id
"""
_LIST = _LIST.replace("__COLUMNS__", _COLUMNS).replace("__SEARCH__", _SEARCH)
_COUNTS = _COUNTS.replace("__SEARCH__", _SEARCH)
_GET = _GET.replace("__COLUMNS__", _COLUMNS)


async def _query(sql: str, params: list[Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = await connections.get("default").execute_query_dict(sql, params)
    return rows


def _json(value: Any) -> Any:
    return json.loads(value) if isinstance(value, str) else value


def _like(text: str) -> str:
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _search_params(
    cohort_id: uuid.UUID, channel: DeliveryChannel | None, query: DeliveryLogQuery, statuses: Any
) -> list[Any]:
    ids = list(query.student_ids)
    return [
        cohort_id,
        None if channel is None else channel.value,
        [s.value for s in statuses],
        _like(query.text) if query.text else None,
        ids,
        [str(i) for i in ids],
    ]


def _day(message: dict[str, Any], history_date: date | None) -> date | None:
    if history_date is not None:
        return history_date
    raw = message.get("day")
    return date.fromisoformat(raw) if isinstance(raw, str) else None


def _slack(kind: DeliveryKind, message: dict[str, Any]) -> Any:
    """보낸 Slack 문구. 보내지 못한 휴가 알림은 보낼 예정이던 문구 (V16)."""
    if message.get("slack") is None and kind is DeliveryKind.VACATION_ALERT:
        return message.get("draft")
    return message.get("slack")


def _entry(row: dict[str, Any]) -> DeliveryLogEntry:
    message: dict[str, Any] = _json(row["message"]) or {}
    kind = DeliveryKind(row["kind"])
    raw_ids = message.get("student_ids")
    transitions = tuple(
        DeliveryTransition(
            at=datetime.fromisoformat(t["at"]),
            status=DeliveryStatus(t["status"]),
            reason=t.get("reason"),
        )
        for t in _json(row.get("transitions")) or []
    )
    history = (
        HistoryLink(
            id=row["h_id"],
            type=HistoryType(row["h_type"]),
            attend_date=row["history_date"],
            occurred_at=row["h_at"],
        )
        if row.get("h_id") is not None
        else None
    )
    return DeliveryLogEntry(
        id=row["id"],
        cohort_id=row["cohort_id"],
        kind=kind,
        channel=DeliveryChannel(row["channel"]),
        notice=message.get("notice"),
        status=DeliveryStatus(row["status"]),
        error=row["error"],
        created_at=row["created_at"],
        sent_at=row["sending_at"],
        day=_day(message, row.get("history_date")),
        student_id=row["student_id"],
        student_ids=(tuple(uuid.UUID(i) for i in raw_ids) if isinstance(raw_ids, list) else None),
        history_id=row["history_id"],
        attempts=row["attempts"],
        manual_retries=row["manual_retries"],
        slack=_slack_content(_slack(kind, message)),
        dm_content=message.get("content"),
        provider_channel_id=row["provider_channel_id"],
        reviewed_at=row["reviewed_at"],
        reviewed_by_id=row["reviewed_by_id"],
        review_decision=row["review_decision"],
        transitions=transitions,
        history=history,
    )


class TortoiseDeliveryLog:
    async def list(self, cohort_id: uuid.UUID, query: DeliveryLogQuery) -> list[DeliveryLogEntry]:
        before_at, before_id = query.before if query.before is not None else (None, None)
        rows = await _query(
            _LIST,
            [
                *_search_params(cohort_id, query.tab.channel, query, filter_statuses(query.filter)),
                before_at,
                before_id,
                query.limit,
            ],
        )
        return [_entry(r) for r in rows]

    async def counts(
        self, cohort_id: uuid.UUID, query: DeliveryLogQuery
    ) -> tuple[DeliveryCounts, dict[DeliveryTab, int]]:
        """(이 탭의 필터별 건수, 탭별 전체 건수). 검색어를 따르고 상태 필터는 무시한다."""
        rows = await _query(_COUNTS, _search_params(cohort_id, None, query, VISIBLE_STATUSES))
        by_filter: dict[str, int] = {}
        tabs = dict.fromkeys(DeliveryTab, 0)
        for r in rows:
            tab = DeliveryTab.SLACK if r["channel"] == DeliveryChannel.SLACK else DeliveryTab.DM
            tabs[tab] += r["n"]
            if tab is query.tab:
                key = filter_of(DeliveryStatus(r["status"]))
                if key is not None:
                    by_filter[key.value] = by_filter.get(key.value, 0) + r["n"]
        counts = DeliveryCounts(
            all=tabs[query.tab],
            sent=by_filter.get("SENT", 0),
            failed=by_filter.get("FAILED", 0),
            cancelled=by_filter.get("CANCELLED", 0),
        )
        return counts, tabs

    async def get(self, cohort_id: uuid.UUID, delivery_id: str) -> DeliveryLogEntry | None:
        rows = await _query(_GET, [cohort_id, delivery_id])
        return _entry(rows[0]) if rows else None

    async def review(
        self,
        cohort_id: uuid.UUID,
        delivery_id: str,
        action: ReviewAction,
        *,
        actor_id: uuid.UUID,
        now: datetime,
    ) -> bool:
        """바꿨으면 True. 그사이 상태가 바뀌었거나 다시 보내기 횟수를 다 썼으면 False."""
        statuses = sorted(s.value for s in REVIEWABLE_STATUSES)
        params: list[Any] = [cohort_id, delivery_id, now, actor_id, now.isoformat(), statuses]
        if action is ReviewAction.DELIVERED:
            return bool(await _query(_DELIVERED, params))
        return bool(await _query(_RESEND, [*params, MAX_MANUAL_RETRIES]))
