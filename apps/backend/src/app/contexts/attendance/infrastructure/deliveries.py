"""발송 큐 저장소 (decisions T21·T58, 원본 outbox, 계획 AT-13a).

- 여러 워커가 함께 돌아도 한 건은 한 곳만 잡도록 `FOR UPDATE SKIP LOCKED`로 한 건씩 잡는다.
- 결과는 잡을 때 남긴 표시(보낼 때는 `sending_at`, 고칠 때는 `update_due_at`)가 그대로일 때만
  기록한다. 그사이 다른 곳이 바꿨으면(새 고치기 예약 등) 덮어쓰지 않는다.
- 상태 이력은 행의 `transitions` 배열에 덧붙인다.
- 기수 × 날짜 요약(종료 요약·미퇴실 공유)과 미퇴실 DM은 보낼 시각과 마지막 시각(`until`)을
  정해 넣는다(R-4, T89).
"""

import json
import uuid
from collections.abc import Mapping, Sequence
from datetime import date, datetime
from typing import Any, cast

from tortoise import connections
from tortoise.expressions import Q

from app.contexts.attendance.domain.delivery import (
    EDIT_LEASE,
    SEND_LEASE,
    AlertJob,
    DmJob,
    SendJob,
    SendOutcome,
    SummaryJob,
    UpdateJob,
    entry_dm_id,
)
from app.contexts.attendance.domain.enums import (
    DeliveryKind,
    DeliveryStatus,
    DmKind,
    HistoryType,
    SlackAlertKind,
)
from app.contexts.attendance.domain.history_record import SlackContent
from app.contexts.attendance.domain.notices import DM_TYPES, NOTICE_END_REASONS, SLACK_ALERT_TYPES
from app.contexts.attendance.domain.summaries import summary_delivery_id
from app.contexts.attendance.infrastructure.messaging import CONSOLE_TS
from app.contexts.attendance.infrastructure.models import AttendanceDeliveryModel
from app.contexts.attendance.infrastructure.outing import outing_breaks_sql

# 승인된 휴가 날의 수강생은 출결 알림·DM을 넣지 않는다 (VA-3c-1, V17).
# 신청이 승인되고 그 날이 취소되지 않은 휴가만 본다.
_ON_VACATION = """EXISTS (
      SELECT 1 FROM vacation_days vd
      JOIN vacation_requests vr ON vr.id = vd.request_id AND vr.status = 'APPROVED'
      WHERE vd.student_id = __STUDENT__ AND vd.vacation_date = __DAY__ AND vd.status = 'ACTIVE')"""


def _on_vacation(student: str, day: str) -> str:
    return _ON_VACATION.replace("__STUDENT__", student).replace("__DAY__", day)


# 히스토리 → 종류 (`notices.slack_alert_kind`·`dm_kind`와 같은 규칙).
# $4: 유형 이름이 곧 종류인 유형, 휴식 종료는 끝난 이유($5)와 불참 분으로 가른다.
_NOTICES = """
SELECT h.id, h.cohort_id, h.student_id,
       CASE WHEN h.type = ANY($4::text[]) THEN h.type::text
            WHEN h.type = 'BREAK_END' AND b.end_reason = ANY($5::text[])
                THEN CASE WHEN b.overflow_minutes > 0 THEN $6::text ELSE $7::text END
       END AS notice
FROM attendance_histories h
LEFT JOIN attendance_breaks b ON b.id = h.attendance_break_id
WHERE h.attend_date = $1 AND (h.type = ANY($4::text[]) OR h.type = 'BREAK_END')
"""

_ENQUEUE_ALERTS = """
INSERT INTO attendance_deliveries
    (id, cohort_id, kind, channel, history_id, delivery_revision, message, status, due_at,
     attempts, transitions, update_attempts, manual_retries, created_at)
SELECT encode(sha256(convert_to('HISTORY_ALERT:' || x.id::text || ':SLACK', 'UTF8')), 'hex'),
       x.cohort_id, 'HISTORY_ALERT', 'SLACK', x.id, s.delivery_revision,
       jsonb_build_object('notice', x.notice), 'PENDING',
       $2, 0, jsonb_build_array(jsonb_build_object('at', $3::text, 'status', 'PENDING')),
       0, 0, $2
FROM (NOTICES) x
JOIN attendance_settings s ON s.cohort_id = x.cohort_id AND s.slack_alerts_enabled
    AND NOT (x.notice = ANY(s.slack_alert_kinds_off::text[]))
WHERE x.notice IS NOT NULL
  AND NOT __VACATION__
  AND NOT EXISTS (
      SELECT 1 FROM attendance_deliveries d WHERE d.history_id = x.id AND d.kind = 'HISTORY_ALERT')
ON CONFLICT (id) DO NOTHING
RETURNING id
"""

# 수강생 DM은 1회 초과를 [경고 처리]한 휴식의 '경고 부여 확정'(T88)과, 그 경고가 그달 2번째
# 이상이면 '외출 처리 예정'(수강생·날짜마다 처음 하나, T94 ④)이 더 있다.
# 그 DM의 id는 히스토리 DM id 뒤에 ':종류'를 붙인다.
_DM_NOTICES = (
    _NOTICES
    + """
UNION ALL
SELECT h.id, h.cohort_id, h.student_id, 'WARNING_CONFIRMED' AS notice
FROM attendance_histories h
JOIN attendance_breaks b ON b.id = h.attendance_break_id
WHERE h.attend_date = $1 AND h.type = 'BREAK_OVER_LIMIT' AND b.warning_decision = 'WARNED'
UNION ALL
SELECT h.id, h.cohort_id, h.student_id, 'OUTING_TARGET' AS notice
FROM attendance_histories h
JOIN (
    SELECT o.id, row_number() OVER (PARTITION BY o.student_id ORDER BY o.decided_at, o.id) AS day_n
    FROM __OUTING__ o
    WHERE o.attend_date = $1 AND o.month_n >= 2
) t ON t.id = h.attendance_break_id AND t.day_n = 1
WHERE h.attend_date = $1 AND h.type = 'BREAK_OVER_LIMIT'
""".replace("__OUTING__", outing_breaks_sql("$1"))
)

_ENQUEUE_DMS = """
INSERT INTO attendance_deliveries
    (id, cohort_id, kind, channel, history_id, student_id, delivery_revision, message, status,
     due_at, attempts, transitions, update_attempts, manual_retries, created_at)
SELECT encode(sha256(convert_to('STUDENT_DM:' || x.id::text || ':DISCORD'
           || CASE WHEN x.notice IN ('WARNING_CONFIRMED', 'OUTING_TARGET') THEN ':' || x.notice
                   ELSE '' END,
           'UTF8')), 'hex'),
       x.cohort_id, 'STUDENT_DM', 'DISCORD', x.id, x.student_id, s.delivery_revision,
       jsonb_build_object('notice', x.notice), 'PENDING',
       $2, 0, jsonb_build_array(jsonb_build_object('at', $3::text, 'status', 'PENDING')),
       0, 0, $2
FROM (NOTICES) x
JOIN attendance_settings s ON s.cohort_id = x.cohort_id AND s.student_dm_enabled
    AND NOT (x.notice = ANY(s.dm_kinds_off::text[]))
WHERE x.notice IS NOT NULL
  AND NOT __VACATION__
  AND NOT EXISTS (
      SELECT 1 FROM attendance_deliveries d
      WHERE d.history_id = x.id AND d.kind = 'STUDENT_DM' AND d.message->>'notice' = x.notice)
ON CONFLICT (id) DO NOTHING
RETURNING id
"""
_ENQUEUE_ALERTS = _ENQUEUE_ALERTS.replace("NOTICES", _NOTICES).replace(
    "__VACATION__", _on_vacation("x.student_id", "$1")
)
_ENQUEUE_DMS = _ENQUEUE_DMS.replace("NOTICES", _DM_NOTICES).replace(
    "__VACATION__", _on_vacation("x.student_id", "$1")
)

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
RETURNING d.id, d.cohort_id, d.history_id, d.attempts, d.sending_at, d.manual_retries
"""

_CLAIM_DM = _CLAIM_ALERT.replace("kind = 'HISTORY_ALERT'", "kind = 'STUDENT_DM'").replace(
    "d.history_id, d.attempts",
    "d.history_id, d.student_id, d.message->>'notice' AS notice,"
    " d.message->>'until' AS until, d.message->>'day' AS day, d.message->>'at' AS at,"
    " d.attempts",
)

_CLAIM_SUMMARY = _CLAIM_ALERT.replace("kind = 'HISTORY_ALERT'", "kind = 'DAILY_SUMMARY'").replace(
    "d.history_id, d.attempts", "d.message, d.attempts"
)

# 기수 × 날짜 요약 한 건 ($1 id, $2 기수, $3 종류, $4 보낼 시각, $5 문구 값, $6 상태 이력 시각,
# $7 만든 시각)
_ENQUEUE_SUMMARY = """
INSERT INTO attendance_deliveries
    (id, cohort_id, kind, channel, delivery_revision, message, status, due_at,
     attempts, transitions, update_attempts, manual_retries, created_at)
SELECT $1, s.cohort_id, 'DAILY_SUMMARY', 'SLACK', s.delivery_revision, $5::jsonb, 'PENDING',
       $4, 0, jsonb_build_array(jsonb_build_object('at', $6::text, 'status', 'PENDING')),
       0, 0, $7
FROM attendance_settings s
WHERE s.cohort_id = $2 AND s.slack_alerts_enabled
  AND NOT ($3::text = ANY(s.slack_alert_kinds_off::text[]))
ON CONFLICT (id) DO NOTHING
RETURNING id
"""

# 미퇴실 공유: 아직 보내지 않았으면 대상 목록을 지금 미퇴실 전부로 고친다
# ($7 날짜, $8 만든 시각, 나머지는 위와 같음)
_ENQUEUE_NO_CHECKOUT_SHARE = """
INSERT INTO attendance_deliveries
    (id, cohort_id, kind, channel, delivery_revision, message, status, due_at,
     attempts, transitions, update_attempts, manual_retries, created_at)
SELECT $1, s.cohort_id, 'DAILY_SUMMARY', 'SLACK', s.delivery_revision,
       $5::jsonb || jsonb_build_object('history_ids', x.ids), 'PENDING',
       $4, 0, jsonb_build_array(jsonb_build_object('at', $6::text, 'status', 'PENDING')),
       0, 0, $8
FROM attendance_settings s
CROSS JOIN (
    SELECT jsonb_agg(h.id::text ORDER BY h.id) AS ids
    FROM attendance_histories h
    WHERE h.cohort_id = $2 AND h.attend_date = $7 AND h.type = 'NO_CHECKOUT'
      AND NOT __VACATION__
) x
WHERE s.cohort_id = $2 AND s.slack_alerts_enabled AND x.ids IS NOT NULL
  AND NOT ($3::text = ANY(s.slack_alert_kinds_off::text[]))
ON CONFLICT (id) DO UPDATE SET message = EXCLUDED.message
    WHERE attendance_deliveries.status = 'PENDING'
RETURNING id
""".replace("__VACATION__", _on_vacation("h.student_id", "$7"))

# 미퇴실 DM: 히스토리마다 한 번 ($1 기수, $2 날짜, $3 보낼 시각, $4 마지막 시각, $5 이력 시각,
# $6 만든 시각)
_ENQUEUE_NO_CHECKOUT_DMS = """
INSERT INTO attendance_deliveries
    (id, cohort_id, kind, channel, history_id, student_id, delivery_revision, message, status,
     due_at, attempts, transitions, update_attempts, manual_retries, created_at)
SELECT encode(sha256(convert_to('STUDENT_DM:' || h.id::text || ':DISCORD', 'UTF8')), 'hex'),
       h.cohort_id, 'STUDENT_DM', 'DISCORD', h.id, h.student_id, s.delivery_revision,
       jsonb_build_object('notice', 'NO_CHECKOUT', 'until', $4::text), 'PENDING',
       $3, 0, jsonb_build_array(jsonb_build_object('at', $5::text, 'status', 'PENDING')),
       0, 0, $6
FROM attendance_histories h
JOIN attendance_settings s ON s.cohort_id = h.cohort_id AND s.student_dm_enabled
    AND NOT ('NO_CHECKOUT' = ANY(s.dm_kinds_off::text[]))
WHERE h.cohort_id = $1 AND h.attend_date = $2 AND h.type = 'NO_CHECKOUT'
  AND NOT __VACATION__
ON CONFLICT (id) DO NOTHING
RETURNING id
""".replace("__VACATION__", _on_vacation("h.student_id", "$2"))

# 입실 점검 DM: 히스토리 없이 수강생 × 날짜 × 종류 하나 (T94 ③)
# ($1 id들, $2 기수, $3 수강생들, $4 종류들, $5 문구 값(날짜·시각), $6 보낼 시각, $7 이력 시각)
_ENQUEUE_ENTRY_DMS = """
INSERT INTO attendance_deliveries
    (id, cohort_id, kind, channel, student_id, delivery_revision, message, status,
     due_at, attempts, transitions, update_attempts, manual_retries, created_at)
SELECT x.id, s.cohort_id, 'STUDENT_DM', 'DISCORD', x.student_id, s.delivery_revision,
       $5::jsonb || jsonb_build_object('notice', x.notice), 'PENDING',
       $6, 0, jsonb_build_array(jsonb_build_object('at', $7::text, 'status', 'PENDING')),
       0, 0, $6
FROM unnest($1::text[], $3::uuid[], $4::text[]) AS x(id, student_id, notice)
JOIN attendance_settings s ON s.cohort_id = $2 AND s.student_dm_enabled
    AND NOT (x.notice = ANY(s.dm_kinds_off::text[]))
WHERE NOT __VACATION__
ON CONFLICT (id) DO NOTHING
RETURNING id
""".replace("__VACATION__", _on_vacation("x.student_id", "($5::jsonb->>'day')::date"))

_ENTRY_DM_STUDENTS = """
SELECT student_id FROM attendance_deliveries
WHERE cohort_id = $1 AND kind = 'STUDENT_DM' AND history_id IS NULL
  AND message->>'notice' = $2 AND message->>'day' = $3
"""

_RECORD_DM = """
UPDATE attendance_deliveries
SET message = message || jsonb_build_object('content', $2::text)
WHERE id = $1 AND kind = 'STUDENT_DM' AND sending_at = $3
"""


_FINISH_ALERT = """
UPDATE attendance_deliveries
SET status = $2::varchar, error = $3::text, due_at = COALESCE($4, due_at), lease_until = NULL,
    provider_channel_id = COALESCE($5, provider_channel_id),
    provider_message_id = COALESCE($6, provider_message_id),
    message = CASE WHEN $9::jsonb IS NULL THEN message
                   ELSE message || jsonb_build_object('slack', $9::jsonb) END
              || CASE WHEN $10::jsonb IS NULL THEN '{}'::jsonb
                      ELSE jsonb_build_object('student_ids', $10::jsonb) END,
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
SET update_due_at = $3, update_error = $4, edit_lease_until = NULL,
    message = CASE WHEN $5::jsonb IS NULL THEN message
                   ELSE message || jsonb_build_object('slack', $5::jsonb) END
WHERE id = $1 AND update_due_at = $2
"""


def _slack_json(content: SlackContent | None) -> str | None:
    """보낸 Slack 메시지를 발송 행 `message.slack`에 둘 JSON (T96)."""
    if content is None:
        return None
    return json.dumps(
        {
            "text": content.text,
            "blocks": content.blocks,
            "color": content.color,
            "mention_names": content.mention_names,
        },
        ensure_ascii=False,
    )


async def _query(sql: str, params: list[Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = await connections.get("default").execute_query_dict(sql, params)
    return rows


def _notice_params(
    day: date,
    now: datetime,
    types: frozenset[HistoryType],
    overflow: str,
    no_overflow: str | None,
) -> list[Any]:
    return [
        day,
        now,
        now.isoformat(),
        sorted(t.value for t in types),
        sorted(r.value for r in NOTICE_END_REASONS),
        str(overflow),
        None if no_overflow is None else str(no_overflow),
    ]


class TortoiseDeliveryStore:
    async def enqueue_alerts(self, day: date, now: datetime) -> int:
        params = _notice_params(
            day,
            now,
            SLACK_ALERT_TYPES,
            SlackAlertKind.NON_PARTICIPATION,
            None,
        )
        return len(await _query(_ENQUEUE_ALERTS, params))

    async def enqueue_dms(self, day: date, now: datetime) -> int:
        params = _notice_params(day, now, DM_TYPES, DmKind.BREAK_OVERUSE, DmKind.BREAK_REMAINING)
        return len(await _query(_ENQUEUE_DMS, params))

    async def claim_dm(self, now: datetime) -> DmJob | None:
        rows = await _query(_CLAIM_DM, [now, now + SEND_LEASE, now.isoformat()])
        if not rows:
            return None
        row = rows[0]
        return DmJob(
            id=row["id"],
            cohort_id=row["cohort_id"],
            student_id=row["student_id"],
            history_id=row["history_id"],
            attempts=row["attempts"],
            claimed_at=row["sending_at"],
            manual=row["manual_retries"] > 0,
            notice=row["notice"],
            until=datetime.fromisoformat(row["until"]) if row["until"] else None,
            day=date.fromisoformat(row["day"]) if row["day"] else None,
            at=datetime.fromisoformat(row["at"]) if row["at"] else None,
        )

    async def enqueue_entry_dms(
        self,
        cohort_id: uuid.UUID,
        day: date,
        found: Mapping[uuid.UUID, DmKind],
        *,
        at: datetime,
        now: datetime,
    ) -> int:
        if not found:
            return 0
        items = sorted(found.items())
        rows = await _query(
            _ENQUEUE_ENTRY_DMS,
            [
                [entry_dm_id(kind, sid, day) for sid, kind in items],
                cohort_id,
                [sid for sid, _ in items],
                [kind.value for _, kind in items],
                json.dumps({"day": day.isoformat(), "at": at.isoformat()}),
                now,
                now.isoformat(),
            ],
        )
        return len(rows)

    async def entry_dm_students(
        self, cohort_id: uuid.UUID, day: date, kind: DmKind
    ) -> set[uuid.UUID]:
        rows = await _query(_ENTRY_DM_STUDENTS, [cohort_id, kind.value, day.isoformat()])
        return {cast(uuid.UUID, r["student_id"]) for r in rows}

    async def enqueue_end_summary(
        self, cohort_id: uuid.UUID, day: date, *, due_at: datetime, until: datetime, now: datetime
    ) -> bool:
        kind = SlackAlertKind.END_SUMMARY
        message = {"notice": kind.value, "day": day.isoformat(), "until": until.isoformat()}
        rows = await _query(
            _ENQUEUE_SUMMARY,
            [
                summary_delivery_id(kind, cohort_id, day),
                cohort_id,
                kind.value,
                due_at,
                json.dumps(message),
                now.isoformat(),
                now,
            ],
        )
        return bool(rows)

    async def enqueue_no_checkout(
        self, cohort_id: uuid.UUID, day: date, *, due_at: datetime, until: datetime, now: datetime
    ) -> int:
        dms = await _query(
            _ENQUEUE_NO_CHECKOUT_DMS,
            [cohort_id, day, due_at, until.isoformat(), now.isoformat(), now],
        )
        kind = SlackAlertKind.NO_CHECKOUT_SHARE
        message = {"notice": kind.value, "day": day.isoformat(), "until": until.isoformat()}
        await _query(
            _ENQUEUE_NO_CHECKOUT_SHARE,
            [
                summary_delivery_id(kind, cohort_id, day),
                cohort_id,
                kind.value,
                due_at,
                json.dumps(message),
                now.isoformat(),
                day,
                now,
            ],
        )
        return len(dms)

    async def claim_summary(self, now: datetime) -> SummaryJob | None:
        rows = await _query(_CLAIM_SUMMARY, [now, now + SEND_LEASE, now.isoformat()])
        if not rows:
            return None
        row = rows[0]
        message = row["message"]
        if isinstance(message, str):
            message = json.loads(message)
        return SummaryJob(
            id=row["id"],
            cohort_id=row["cohort_id"],
            notice=message["notice"],
            day=date.fromisoformat(message["day"]),
            until=datetime.fromisoformat(message["until"]),
            history_ids=tuple(uuid.UUID(i) for i in message.get("history_ids", [])),
            attempts=row["attempts"],
            claimed_at=row["sending_at"],
            manual=row["manual_retries"] > 0,
        )

    async def record_dm(self, job: DmJob, content: str) -> None:
        await _query(_RECORD_DM, [job.id, content, job.claimed_at])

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
            manual=row["manual_retries"] > 0,
        )

    async def finish_alert(
        self,
        job: SendJob,
        outcome: SendOutcome,
        *,
        channel_id: str | None,
        ts: str | None,
        now: datetime,
        content: SlackContent | None = None,
        student_ids: Sequence[uuid.UUID] | None = None,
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
                _slack_json(content),
                None if student_ids is None else json.dumps([str(i) for i in student_ids]),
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
        self,
        job: UpdateJob,
        *,
        error: str | None,
        retry_at: datetime | None,
        content: SlackContent | None = None,
    ) -> None:
        await _query(
            _FINISH_UPDATE, [job.id, job.claimed_until, retry_at, error, _slack_json(content)]
        )
