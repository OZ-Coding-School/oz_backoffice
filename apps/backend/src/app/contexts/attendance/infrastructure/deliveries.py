"""발송 큐 저장소 (decisions T21·T58, 원본 outbox, 계획 AT-13a).

- 여러 워커가 함께 돌아도 한 건은 한 곳만 잡도록 `FOR UPDATE SKIP LOCKED`로 한 건씩 잡는다.
- 결과는 잡을 때 남긴 표시(보낼 때는 `sending_at`, 고칠 때는 `update_due_at`)가 그대로일 때만
  기록한다. 그사이 다른 곳이 바꿨으면(새 고치기 예약 등) 덮어쓰지 않는다.
- 상태 이력은 행의 `transitions` 배열에 덧붙인다.
"""

import json
import uuid
from collections.abc import Sequence
from datetime import date, datetime
from typing import Any

from tortoise import connections
from tortoise.expressions import Q

from app.contexts.attendance.domain.alerts import IN_CLASS_ALERT_TYPES
from app.contexts.attendance.domain.delivery import (
    EDIT_LEASE,
    SEND_LEASE,
    AlertJob,
    DmJob,
    SendOutcome,
    SummaryJob,
    UpdateJob,
)
from app.contexts.attendance.domain.enums import DeliveryKind, DeliveryStatus, DmKind
from app.contexts.attendance.domain.student_dm import DmTrigger
from app.contexts.attendance.infrastructure.messaging import CONSOLE_TS
from app.contexts.attendance.infrastructure.models import AttendanceDeliveryModel

_ENQUEUE = """
INSERT INTO attendance_deliveries
    (id, cohort_id, kind, channel, history_id, delivery_revision, message, status, due_at,
     attempts, transitions, update_attempts, manual_retries, created_at)
SELECT encode(sha256(convert_to('HISTORY_ALERT:' || h.id::text || ':SLACK', 'UTF8')), 'hex'),
       h.cohort_id, 'HISTORY_ALERT', 'SLACK', h.id, s.delivery_revision, '{}'::jsonb, 'PENDING',
       $2, 0, jsonb_build_array(jsonb_build_object('at', $3::text, 'status', 'PENDING')),
       0, 0, $2
FROM attendance_histories h
JOIN attendance_settings s ON s.cohort_id = h.cohort_id AND s.slack_alerts_enabled
WHERE h.attend_date = $1
  AND h.needs_check
  AND h.type = ANY($4::text[])
  AND NOT EXISTS (SELECT 1 FROM attendance_deliveries d WHERE d.history_id = h.id)
ON CONFLICT (id) DO NOTHING
RETURNING id
"""

_ENQUEUE_SUMMARIES = """
INSERT INTO attendance_deliveries
    (id, cohort_id, kind, channel, history_id, delivery_revision, message, status, due_at,
     attempts, transitions, update_attempts, manual_retries, created_at)
SELECT encode(sha256(convert_to(
           'DAILY_SUMMARY:' || t.cohort_id::text || ':' || t.day::text || ':SLACK', 'UTF8')),
           'hex'),
       t.cohort_id, 'DAILY_SUMMARY', 'SLACK', NULL, s.delivery_revision,
       jsonb_build_object('date', t.day::text), 'PENDING',
       $3, 0, jsonb_build_array(jsonb_build_object('at', $4::text, 'status', 'PENDING')),
       0, 0, $3
FROM unnest($1::uuid[], $2::date[]) AS t(cohort_id, day)
JOIN attendance_settings s ON s.cohort_id = t.cohort_id
ON CONFLICT (id) DO NOTHING
RETURNING id
"""

_ENQUEUE_DMS = """
INSERT INTO attendance_deliveries
    (id, cohort_id, kind, channel, history_id, student_id, delivery_revision, message, status,
     due_at, attempts, transitions, update_attempts, manual_retries, created_at)
SELECT t.id, $1, 'STUDENT_DM', 'DISCORD', t.history_id, $2, $3, t.message, 'PENDING',
       $4, 0, jsonb_build_array(jsonb_build_object('at', $5::text, 'status', 'PENDING')),
       0, 0, $4
FROM unnest($6::varchar[], $7::uuid[], $8::jsonb[]) AS t(id, history_id, message)
ON CONFLICT (id) DO NOTHING
RETURNING id
"""

_CLAIM_DM = """
UPDATE attendance_deliveries d
SET status = 'SENDING', attempts = d.attempts + 1, sending_at = $1, lease_until = $2,
    transitions = d.transitions || jsonb_build_array(
        jsonb_build_object('at', $3::text, 'status', 'SENDING'))
WHERE d.id = (
    SELECT id FROM attendance_deliveries
    WHERE status = 'PENDING' AND kind = 'STUDENT_DM' AND due_at <= $1
    ORDER BY due_at, id
    LIMIT 1
    FOR UPDATE SKIP LOCKED
)
RETURNING d.id, d.cohort_id, d.student_id, d.history_id, d.message, d.attempts, d.sending_at
"""

_RECORD_DM = """
UPDATE attendance_deliveries
SET message = message || jsonb_build_object('template', $2::text, 'predicted', $3::text)
WHERE id = $1 AND kind = 'STUDENT_DM'
RETURNING id
"""

# 보낸 수강생 DM 중 '예정 출결'을 알린 것 (히스토리마다 가장 최근 하나)
_PREDICTED_DMS = """
SELECT DISTINCT ON (history_id) history_id, message->>'predicted' AS predicted
FROM attendance_deliveries
WHERE kind = 'STUDENT_DM' AND status = 'SENT' AND history_id = ANY($1::uuid[])
  AND message->>'predicted' IS NOT NULL
ORDER BY history_id, created_at DESC
"""

_EXPIRE = """
UPDATE attendance_deliveries
SET status = 'UNCERTAIN', error = 'lease_expired', lease_until = NULL,
    transitions = transitions || jsonb_build_array(
        jsonb_build_object('at', $2::text, 'status', 'UNCERTAIN', 'reason', 'lease_expired'))
WHERE status = 'SENDING' AND lease_until < $1
RETURNING id
"""

_CLAIM_ALERT = """
UPDATE attendance_deliveries d
SET status = 'SENDING', attempts = d.attempts + 1, sending_at = $1, lease_until = $2,
    transitions = d.transitions || jsonb_build_array(
        jsonb_build_object('at', $3::text, 'status', 'SENDING'))
WHERE d.id = (
    SELECT id FROM attendance_deliveries
    WHERE status = 'PENDING' AND kind = 'HISTORY_ALERT' AND due_at <= $1
    ORDER BY due_at, id
    LIMIT 1
    FOR UPDATE SKIP LOCKED
)
RETURNING d.id, d.cohort_id, d.history_id, d.attempts, d.sending_at
"""

_CLAIM_SUMMARY = """
UPDATE attendance_deliveries d
SET status = 'SENDING', attempts = d.attempts + 1, sending_at = $1, lease_until = $2,
    transitions = d.transitions || jsonb_build_array(
        jsonb_build_object('at', $3::text, 'status', 'SENDING'))
WHERE d.id = (
    SELECT id FROM attendance_deliveries
    WHERE status = 'PENDING' AND kind = 'DAILY_SUMMARY' AND due_at <= $1
    ORDER BY due_at, id
    LIMIT 1
    FOR UPDATE SKIP LOCKED
)
RETURNING d.id, d.cohort_id, (d.message ->> 'date')::date AS day, d.attempts, d.sending_at
"""

_FINISH_ALERT = """
UPDATE attendance_deliveries
SET status = $2::varchar, error = $3::text, due_at = COALESCE($4, due_at), lease_until = NULL,
    provider_channel_id = COALESCE($5, provider_channel_id),
    provider_message_id = COALESCE($6, provider_message_id),
    transitions = transitions || jsonb_build_array(jsonb_strip_nulls(
        jsonb_build_object('at', $7::text, 'status', $2::varchar, 'reason', $3::text)))
WHERE id = $1 AND sending_at = $8 AND status IN ('SENDING', 'UNCERTAIN')
"""

_CLAIM_UPDATE = """
UPDATE attendance_deliveries d
SET update_due_at = $2, edit_lease_until = $2, update_attempts = d.update_attempts + 1
WHERE d.id = (
    SELECT id FROM attendance_deliveries
    WHERE kind = 'HISTORY_ALERT' AND status = 'SENT' AND update_due_at <= $1
      AND provider_message_id IS NOT NULL AND provider_message_id <> $3
      AND provider_channel_id IS NOT NULL
    ORDER BY update_due_at, id
    LIMIT 1
    FOR UPDATE SKIP LOCKED
)
RETURNING d.id, d.cohort_id, d.history_id, d.provider_channel_id, d.provider_message_id,
          d.update_attempts, d.update_due_at
"""

_FINISH_UPDATE = """
UPDATE attendance_deliveries
SET update_due_at = $3, update_error = $4, edit_lease_until = NULL
WHERE id = $1 AND update_due_at = $2
"""


def _dm_message(t: DmTrigger) -> dict[str, Any]:
    message: dict[str, Any] = {"kind": t.kind.value, "at": t.at.isoformat()}
    if t.break_id is not None:
        message["break_id"] = str(t.break_id)
    if t.expires_at is not None:
        message["expires_at"] = t.expires_at.isoformat()
    if t.values:
        message["values"] = dict(t.values)
    if t.correction_id is not None:
        message["correction_id"] = str(t.correction_id)
    return message


async def _query(sql: str, params: list[Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = await connections.get("default").execute_query_dict(sql, params)
    return rows


class TortoiseDeliveryStore:
    async def enqueue_alerts(self, day: date, now: datetime) -> int:
        types = sorted(t.value for t in IN_CLASS_ALERT_TYPES)
        return len(await _query(_ENQUEUE, [day, now, now.isoformat(), types]))

    async def enqueue_summaries(
        self, targets: Sequence[tuple[uuid.UUID, date]], now: datetime
    ) -> int:
        if not targets:
            return 0
        cohort_ids = [c for c, _ in targets]
        days = [d for _, d in targets]
        return len(await _query(_ENQUEUE_SUMMARIES, [cohort_ids, days, now, now.isoformat()]))

    async def enqueue_dms(
        self,
        cohort_id: uuid.UUID,
        student_id: uuid.UUID,
        triggers: Sequence[DmTrigger],
        *,
        revision: int,
        now: datetime,
    ) -> int:
        if not triggers:
            return 0
        ids = [t.delivery_id for t in triggers]
        histories = [t.history_id for t in triggers]
        messages = [json.dumps(_dm_message(t)) for t in triggers]
        params = [cohort_id, student_id, revision, now, now.isoformat(), ids, histories, messages]
        return len(await _query(_ENQUEUE_DMS, params))

    async def claim_dm(self, now: datetime) -> DmJob | None:
        rows = await _query(_CLAIM_DM, [now, now + SEND_LEASE, now.isoformat()])
        if not rows:
            return None
        row = rows[0]
        message = row["message"]
        if isinstance(message, str):
            message = json.loads(message)
        return DmJob(
            id=row["id"],
            cohort_id=row["cohort_id"],
            student_id=row["student_id"],
            kind=DmKind(message["kind"]),
            at=datetime.fromisoformat(message["at"]),
            history_id=row["history_id"],
            break_id=uuid.UUID(message["break_id"]) if message.get("break_id") else None,
            expires_at=(
                datetime.fromisoformat(message["expires_at"]) if message.get("expires_at") else None
            ),
            attempts=row["attempts"],
            claimed_at=row["sending_at"],
            values=tuple(message.get("values", {}).items()),
            correction_id=(
                uuid.UUID(message["correction_id"]) if message.get("correction_id") else None
            ),
        )

    async def record_dm(self, delivery_id: str, template: str, predicted: str | None) -> None:
        await _query(_RECORD_DM, [delivery_id, template, predicted])

    async def predicted_dms(self, history_ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, str]:
        if not history_ids:
            return {}
        rows = await _query(_PREDICTED_DMS, [list(history_ids)])
        return {row["history_id"]: row["predicted"] for row in rows}

    async def expire_leases(self, now: datetime) -> int:
        return len(await _query(_EXPIRE, [now, now.isoformat()]))

    async def claim_alert(self, now: datetime) -> AlertJob | None:
        rows = await _query(_CLAIM_ALERT, [now, now + SEND_LEASE, now.isoformat()])
        if not rows:
            return None
        row = rows[0]
        return AlertJob(
            id=row["id"],
            cohort_id=row["cohort_id"],
            history_id=row["history_id"],
            attempts=row["attempts"],
            claimed_at=row["sending_at"],
        )

    async def claim_summary(self, now: datetime) -> SummaryJob | None:
        rows = await _query(_CLAIM_SUMMARY, [now, now + SEND_LEASE, now.isoformat()])
        if not rows:
            return None
        row = rows[0]
        return SummaryJob(
            id=row["id"],
            cohort_id=row["cohort_id"],
            day=row["day"],
            attempts=row["attempts"],
            claimed_at=row["sending_at"],
        )

    async def finish_alert(
        self,
        job: AlertJob | SummaryJob | DmJob,
        outcome: SendOutcome,
        *,
        channel_id: str | None,
        ts: str | None,
        now: datetime,
    ) -> None:
        due_at = outcome.due_at if outcome.status is DeliveryStatus.PENDING else None
        await _query(
            _FINISH_ALERT,
            [
                job.id,
                outcome.status.value,
                outcome.error,
                due_at,
                channel_id,
                ts,
                now.isoformat(),
                job.claimed_at,
            ],
        )

    async def request_updates(self, history_ids: Sequence[uuid.UUID], now: datetime) -> None:
        if not history_ids:
            return
        await (
            AttendanceDeliveryModel.filter(
                history_id__in=list(history_ids), kind=DeliveryKind.HISTORY_ALERT
            )
            .filter(Q(provider_message_id__isnull=True) | Q(provider_message_id__not=CONSOLE_TS))
            .update(update_due_at=now, update_attempts=0, update_error=None)
        )

    async def claim_update(self, now: datetime) -> UpdateJob | None:
        rows = await _query(_CLAIM_UPDATE, [now, now + EDIT_LEASE, CONSOLE_TS])
        if not rows:
            return None
        row = rows[0]
        return UpdateJob(
            id=row["id"],
            cohort_id=row["cohort_id"],
            history_id=row["history_id"],
            channel_id=row["provider_channel_id"],
            ts=row["provider_message_id"],
            attempts=row["update_attempts"],
            claimed_until=row["update_due_at"],
        )

    async def finish_update(
        self, job: UpdateJob, *, error: str | None, retry_at: datetime | None
    ) -> None:
        await _query(_FINISH_UPDATE, [job.id, job.claimed_until, retry_at, error])
