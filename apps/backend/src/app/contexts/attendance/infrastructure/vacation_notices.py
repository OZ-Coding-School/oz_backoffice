"""휴가 알림 발송 큐 저장소 (decisions V15, 계획 VA-3b-1).

출결 발송 큐(`attendance_deliveries`)에 휴가 신청을 가리키는 행으로 넣는다. 문구는 일이 생긴 때
만들어 `message.draft`(Slack)·`message.content`(DM)에 두고, 보내면 Slack은 `message.slack`에
옮긴다. 출결 설정의 Slack·DM 스위치와 종류 스위치가 켜진 기수만 넣는다.
"""

import json
import uuid
from dataclasses import asdict
from datetime import datetime
from typing import Any

from tortoise import connections

from app.contexts.attendance.domain.delivery import EDIT_LEASE, SEND_LEASE, SendOutcome
from app.contexts.attendance.domain.enums import DeliveryKind, DeliveryStatus, SlackAlertKind
from app.contexts.attendance.domain.vacation_notices import (
    SlackDraft,
    VacationJob,
    VacationOutcome,
    VacationUpdateJob,
)
from app.contexts.attendance.infrastructure.messaging import CONSOLE_TS

# $1 id, $2 기수, $3 발송 종류, $4 채널, $5 휴가 신청, $6 수강생(DM), $7 message, $8 시각,
# $9 이력 시각, $10 알림 종류
_ENQUEUE = """
INSERT INTO attendance_deliveries
    (id, cohort_id, kind, channel, vacation_request_id, student_id, delivery_revision, message,
     status, due_at, attempts, transitions, update_attempts, manual_retries, created_at)
SELECT $1, s.cohort_id, $3::varchar, $4::varchar, $5, $6, s.delivery_revision, $7::jsonb,
       'PENDING', $8, 0, jsonb_build_array(jsonb_build_object('at', $9::text, 'status', 'PENDING')),
       0, 0, $8
FROM attendance_settings s
WHERE s.cohort_id = $2
  AND CASE WHEN $4::varchar = 'SLACK'
           THEN s.slack_alerts_enabled AND NOT ($10::text = ANY(s.slack_alert_kinds_off::text[]))
           ELSE s.student_dm_enabled AND NOT ($10::text = ANY(s.dm_kinds_off::text[])) END
ON CONFLICT (id) DO NOTHING
RETURNING id
"""

# 새 휴가 신청 알림을 처음 처리 결과로 한 번만 고친다. 보냈거나 보내는 중이면 고치기 예약(보내는
# 중이면 보낸 뒤에 고친다), 아직이면 보낼 문구를 바꾼다. ($1 신청, $2 새 문구, $3 결과, $4 시각,
# $5 알림 종류)
_REVISE = """
UPDATE attendance_deliveries
SET message = message || jsonb_build_object('outcome', $3::text)
              || CASE WHEN status IN ('SENT', 'SENDING', 'UNCERTAIN')
                      THEN jsonb_build_object('edit', $2::jsonb)
                      ELSE jsonb_build_object('draft', $2::jsonb) END,
    update_due_at = CASE WHEN status IN ('SENT', 'SENDING', 'UNCERTAIN') THEN $4
                         ELSE update_due_at END,
    update_attempts = CASE WHEN status IN ('SENT', 'SENDING', 'UNCERTAIN') THEN 0
                           ELSE update_attempts END,
    update_error = CASE WHEN status IN ('SENT', 'SENDING', 'UNCERTAIN') THEN NULL
                        ELSE update_error END
WHERE vacation_request_id = $1 AND kind = 'VACATION_ALERT'
  AND message->>'notice' = $5 AND NOT (message ? 'outcome')
RETURNING id
"""

_CLAIM = """
UPDATE attendance_deliveries d
SET status = 'SENDING', attempts = d.attempts + 1, sending_at = $1, lease_until = $2,
    transitions = d.transitions || jsonb_build_array(
        jsonb_build_object('at', $3::text, 'status', 'SENDING'))
WHERE d.id = (
    SELECT id FROM attendance_deliveries
    WHERE status = 'PENDING' AND kind = ANY($4::text[]) AND due_at <= $1
    ORDER BY due_at, id
    LIMIT 1
    FOR UPDATE SKIP LOCKED
)
RETURNING d.id, d.cohort_id, d.kind, d.student_id, d.message, d.attempts, d.sending_at,
          d.manual_retries
"""

# $9: 보낸 Slack 문구를 `slack`에 옮길지 (취소가 아닐 때)
_FINISH = """
UPDATE attendance_deliveries
SET status = $2::varchar, error = $3::text, due_at = COALESCE($4, due_at), lease_until = NULL,
    provider_channel_id = COALESCE($5, provider_channel_id),
    provider_message_id = COALESCE($6, provider_message_id),
    message = CASE WHEN $9::bool AND message ? 'draft'
                   THEN message || jsonb_build_object('slack', message->'draft')
                   ELSE message END,
    transitions = transitions || jsonb_build_array(jsonb_strip_nulls(
        jsonb_build_object('at', $7::text, 'status', $2::varchar, 'reason', $3::text)))
WHERE id = $1 AND sending_at = $8 AND status IN ('SENDING', 'UNCERTAIN')
"""

_CLAIM_UPDATE = """
UPDATE attendance_deliveries d
SET update_due_at = $2, edit_lease_until = $2, update_attempts = d.update_attempts + 1
WHERE d.id = (
    SELECT id FROM attendance_deliveries
    WHERE kind = 'VACATION_ALERT' AND status = 'SENT' AND update_due_at <= $1
      AND message ? 'edit'
      AND provider_message_id IS NOT NULL AND provider_message_id <> $3
      AND provider_channel_id IS NOT NULL
    ORDER BY update_due_at, id
    LIMIT 1
    FOR UPDATE SKIP LOCKED
)
RETURNING d.id, d.cohort_id, d.message->'edit' AS edit, d.provider_channel_id,
          d.provider_message_id, d.update_attempts, d.update_due_at
"""

# 고치기 성공이면 고친 문구를 `slack`으로 옮긴다
_FINISH_UPDATE = """
UPDATE attendance_deliveries
SET update_due_at = $3, update_error = $4, edit_lease_until = NULL,
    message = CASE WHEN $5::bool
                   THEN (message - 'edit') || jsonb_build_object('slack', message->'edit')
                   ELSE message END
WHERE id = $1 AND update_due_at = $2
"""


async def _query(sql: str, params: list[Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = await connections.get("default").execute_query_dict(sql, params)
    return rows


def _draft_json(draft: SlackDraft) -> dict[str, Any]:
    return asdict(draft)


def _draft(value: Any) -> SlackDraft:
    data = json.loads(value) if isinstance(value, str) else value
    return SlackDraft(
        text=str(data["text"]),
        blocks=list(data["blocks"]),
        color=str(data["color"]),
        mention_names={str(k): str(v) for k, v in (data.get("mention_names") or {}).items()},
    )


class TortoiseVacationNoticeStore:
    async def enqueue_alert(
        self,
        *,
        delivery_id: str,
        cohort_id: uuid.UUID,
        request_id: uuid.UUID,
        notice: SlackAlertKind,
        draft: SlackDraft,
        values: dict[str, Any] | None,
        now: datetime,
    ) -> bool:
        message: dict[str, Any] = {"notice": notice.value, "draft": _draft_json(draft)}
        if values is not None:
            message["values"] = values
        rows = await _query(
            _ENQUEUE,
            [
                delivery_id,
                cohort_id,
                DeliveryKind.VACATION_ALERT.value,
                "SLACK",
                request_id,
                None,
                json.dumps(message, ensure_ascii=False),
                now,
                now.isoformat(),
                notice.value,
            ],
        )
        return bool(rows)

    async def enqueue_dm(
        self,
        *,
        delivery_id: str,
        cohort_id: uuid.UUID,
        request_id: uuid.UUID,
        student_id: uuid.UUID,
        notice: str,
        content: str,
        now: datetime,
    ) -> bool:
        message = {"notice": notice, "content": content}
        rows = await _query(
            _ENQUEUE,
            [
                delivery_id,
                cohort_id,
                DeliveryKind.VACATION_DM.value,
                "DISCORD",
                request_id,
                student_id,
                json.dumps(message, ensure_ascii=False),
                now,
                now.isoformat(),
                notice,
            ],
        )
        return bool(rows)

    async def revise_request_alert(
        self,
        request_id: uuid.UUID,
        draft: SlackDraft,
        outcome: VacationOutcome,
        now: datetime,
    ) -> bool:
        rows = await _query(
            _REVISE,
            [
                request_id,
                json.dumps(_draft_json(draft), ensure_ascii=False),
                outcome.value,
                now,
                SlackAlertKind.VACATION_REQUESTED.value,
            ],
        )
        return bool(rows)

    async def request_alert_values(self, request_id: uuid.UUID) -> dict[str, Any] | None:
        rows = await _query(
            "SELECT message->'values' AS v FROM attendance_deliveries "
            "WHERE vacation_request_id = $1 AND kind = 'VACATION_ALERT' "
            "AND message->>'notice' = $2 AND NOT (message ? 'outcome')",
            [request_id, SlackAlertKind.VACATION_REQUESTED.value],
        )
        if not rows or rows[0]["v"] is None:
            return None
        value = rows[0]["v"]
        data: dict[str, Any] = json.loads(value) if isinstance(value, str) else value
        return data

    async def claim(self, now: datetime, kinds: list[DeliveryKind]) -> VacationJob | None:
        if not kinds:
            return None
        rows = await _query(
            _CLAIM, [now, now + SEND_LEASE, now.isoformat(), [k.value for k in kinds]]
        )
        if not rows:
            return None
        row = rows[0]
        message = row["message"]
        data: dict[str, Any] = json.loads(message) if isinstance(message, str) else message
        return VacationJob(
            id=row["id"],
            cohort_id=row["cohort_id"],
            kind=DeliveryKind(row["kind"]),
            student_id=row["student_id"],
            notice=str(data.get("notice") or ""),
            draft=_draft(data["draft"]) if data.get("draft") else None,
            content=data.get("content"),
            attempts=row["attempts"],
            claimed_at=row["sending_at"],
            manual=row["manual_retries"] > 0,
        )

    async def finish(
        self,
        job: VacationJob,
        outcome: SendOutcome,
        *,
        channel_id: str | None,
        ts: str | None,
        now: datetime,
    ) -> None:
        due_at = outcome.due_at if outcome.status is DeliveryStatus.PENDING else None
        await _query(
            _FINISH,
            [
                job.id,
                outcome.status.value,
                outcome.error,
                due_at,
                channel_id,
                ts,
                now.isoformat(),
                job.claimed_at,
                outcome.status is not DeliveryStatus.CANCELLED,
            ],
        )

    async def claim_update(self, now: datetime) -> VacationUpdateJob | None:
        rows = await _query(_CLAIM_UPDATE, [now, now + EDIT_LEASE, CONSOLE_TS])
        if not rows:
            return None
        row = rows[0]
        return VacationUpdateJob(
            id=row["id"],
            cohort_id=row["cohort_id"],
            draft=_draft(row["edit"]),
            channel_id=row["provider_channel_id"],
            ts=row["provider_message_id"],
            attempts=row["update_attempts"],
            claimed_until=row["update_due_at"],
        )

    async def finish_update(
        self, job: VacationUpdateJob, *, error: str | None, retry_at: datetime | None
    ) -> None:
        await _query(_FINISH_UPDATE, [job.id, job.claimed_until, retry_at, error, error is None])
