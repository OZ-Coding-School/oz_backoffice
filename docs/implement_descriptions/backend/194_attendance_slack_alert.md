# 194. 출결 Slack 즉시 알림·발송 큐 (AT-13a)

- 상태: PR 진행 중
- 관련 PR: #336
- 관련 결정: `docs/decisions.md` **T58**(①②④⑤⑨⑪⑫⑬), T21(원본 outbox 규칙)
- 계획: `docs/implement_plans/attendance_backend.md` AT-13a
- 이전 기록: [193](193_attendance_correction.md)

## 배경
AT-12까지 확인 필요 히스토리와 출결 정정 기록을 만들었다. 그런데 운영진에게 알리는 길은 아직 없었다. AT-13을 시작하며 알림 규칙을 사용자에게 하나씩 확인했다(T58). PR은 셋으로 나눴다. 이 PR(AT-13a)은 첫 번째로, 발송 큐를 정리하고 Slack 운영진 즉시 알림을 보낸다. 화면에서 처리하면 보낸 메시지도 고친다. Slack 버튼·아침 요약은 AT-13b, 수강생 DM은 AT-13c에서 한다.

## 구현 내용
- **기수 설정** (T58 ⑨)
  - `notifications_enabled`·`notify_slack` 두 스위치를 `slack_alerts_enabled`(기본 꺼짐) 하나로 바꿨다.
  - `notify_discord`·`dm_messages`는 AT-4b 시험 DM이 쓰고 있어 AT-13c에서 정리한다.
  - 설정 변경 이력의 이름은 'Slack 운영진 알림'이다.
- **발송 큐 테이블** (마이그레이션 64, DBML)
  - 예전 발송 행은 지운다. 종류 `LOG_ALERT`는 `HISTORY_ALERT`(수업 중 확인 필요 히스토리 즉시 알림)로 바꿨다.
  - `history_id`: 즉시 알림의 히스토리다. 히스토리를 지우면 함께 지운다(CASCADE). CHECK로 즉시 알림에는 반드시 있게 했다.
  - `resolution_update`(예전 사유 처리용)를 없앴다. 대신 보낸 메시지 고치기 예약 칸 `update_due_at`·`update_attempts`·`update_error`를 더했다.
  - 인덱스는 `history_id`, `update_due_at`이다.
- **알림 문구** `domain/alerts.py` (T58 ①②④⑫)
  - 대상: ZEP 입실 지연·1회 휴식 초과(그달 2번째부터)·하루 휴식 초과·조기 퇴실·재입실 중 확인 필요인 것.
  - 모양:
    - 한 줄 제목(유형·수강생·기수).
    - 근거 줄(시각·구간·제한).
    - 담당 조교 태그(Slack ID가 있는 사람만).
  - 확인 대기면 [정정 처리 ↗] 링크 버튼을 단다. 주소는 `/admin/attendance/corrections?cohort=&history=`(FA 화면)다.
  - 처리됐으면 버튼 대신 처리 줄을 붙인다. 처리 줄은 '✅ 정정 불필요'·'☕ 휴식으로 처리'·'📝 정정 요청함'에 처리자·시각을 붙인 것이다.
  - 발송 id는 `sha256('HISTORY_ALERT:' || 히스토리 id || ':SLACK')`이다. 히스토리마다 하나뿐이다.
- **발송 규칙** `domain/delivery.py` (원본 outbox)
  - lease는 30초다.
  - Slack이 끝까지 429면 1분 뒤 다시 보낸다. 4번째 시도에서도 429면 실패다.
  - 네트워크 오류·5xx·이상한 응답은 전달됐을 수도 있다. 그래서 '전달 불명'(UNCERTAIN)으로 두고 자동으로 다시 보내지 않는다.
  - 그 밖의 Slack 오류(채널 없음·봇이 채널에 없음 등)는 실패다.
  - 메시지 고치기는 1분 간격으로 5번까지 한다.
- **저장소** `infrastructure/deliveries.py` `TortoiseDeliveryStore`
  - 큐 넣기: INSERT … SELECT 한 번이다. Slack 알림을 켠 기수의 오늘 확인 필요 즉시 알림 대상을 넣고, 이미 있으면 건너뛴다.
  - 한 건씩 잡는다(`FOR UPDATE SKIP LOCKED`).
    - 보낼 알림은 SENDING으로 두고 시도 수를 올린 뒤 lease를 건다.
    - 고칠 메시지는 `update_due_at`을 lease 끝으로 미룬다.
  - 결과는 잡을 때의 표시(`sending_at`·`update_due_at`)가 그대로일 때만 기록한다.
    - 고치는 사이 새 예약이 오면 그 예약을 지우지 않는다.
    - lease가 지나 전달 불명이 된 뒤 보냈다는 결과가 오면 SENT로 기록한다.
  - 상태 이력은 `transitions`에 덧붙인다.
  - console 드라이버로 보낸 메시지(`ts=console`)는 고치지 않는다.
- **발송 서비스** `application/alert_sender.py` `AlertSender`
  - 순서: lease 지난 행을 전달 불명으로 → 큐 넣기 → 보낼 알림(최대 50건) → 고칠 메시지(최대 50건).
  - 보내기 전에 다시 본다.
    - 알림을 껐으면 취소(`alerts_off`).
    - 날이 지났으면 취소(`day_passed`). 아침 요약이 다룬다.
    - 히스토리가 없으면 취소.
    - 과정 알림 채널이 없으면 실패(`no_channel`).
  - 메시지는 지금 히스토리 상태로 만든다. 보내기 전에 처리됐으면 처리 줄과 함께 보낸다(T58 ⑫).
  - 기수 정보(설정·채널·조교 Slack ID·수강생 이름)는 한 번 돌 때 기수마다 한 번만 읽는다.
- **작업** `workers/tasks/attendance.py`
  - `attendance.deliveries.send`는 매분 돈다. Slack 설정이 없으면 건너뛰고, console 드라이버면 로그만 남긴다.
  - 바로 깨우는 곳은 셋이다.
    - ZEP 수신: Slack 알림을 켠 기수에 확인 필요 히스토리가 생겼을 때. `IngestResult.alert`로 판단한다.
    - `attendance.tick`이 끝났을 때.
    - 화면 처리를 커밋한 뒤. `TaskiqAlertKicker`를 `app.state.attendance_alerts`에 둔다.
- **처리 뒤 메시지 고치기** (T58 ④)
  - 히스토리 확인: 그 히스토리의 보낸 알림을 다시 그리도록 예약한다.
  - 출결 정정 만들기·수정·취소: 묶거나 푼 근거 히스토리마다 예약한다. 취소하면 버튼이 돌아온다.
  - 둘 다 커밋 뒤에 발송 작업을 깨운다.
- **히스토리 확인 사유 필수** (T58 ⑤, AT-12a 변경)
  - `POST …/histories/{id}/check`의 `memo`가 필수가 됐다.
  - 빈 값은 422, 공백뿐이면 `attendance_memo_required`다.
- **Slack 클라이언트**: `post_message`(chat.postMessage, 링크 미리보기 끔)·`update_message`(chat.update)를 더했다. 게이트웨이 `SlackPosterGateway`와 개발용 `ConsoleSlackPoster`도 더했다.
- 프론트엔드 `openapi.json`·`schema.gen.ts`를 다시 만들었다.

## 주요 결정 (사용자 결정, T58)
- 수업 중 생기는 확인 필요 항목은 즉시 보낸다. 마감 항목은 아침 요약에 넣는다.
- 태그는 유형에 따라 다르다. 즉시 알림은 조교만 태그한다.
- 알림이 늦어도 그날 안이면 보낸다.
- 보내기 전에 이미 처리된 알림은 처리 줄을 붙여 보낸다.
- 알림 모양은 한 줄 제목 + 근거 줄이다.
- 화면에서 처리해도 Slack 메시지의 버튼을 지우고 처리 줄을 붙인다.
- 화면에서 확인할 때도 사유가 필수다.
- 스위치는 Slack·DM 따로 둔다.
- 발송 이력 조회는 AT-14 운영 경고와 함께 만든다.

## 발견한 문제와 해결
- raw SQL에서 `status = $2`와 `jsonb_build_object(…, $2::text)`를 함께 쓰면 asyncpg가 "inconsistent types deduced for parameter"를 낸다. 같은 파라미터에 두 타입이 추론되어서다. 둘 다 `$2::varchar`로 맞췄다.
- Slack 클라이언트는 429를 받으면 안에서 최대 3번까지 기다렸다 다시 부른다(한 번에 30초까지). 그러면 30초 lease를 넘길 수 있다.
  - 한 번에 한 건씩 잡게 했다.
  - 결과 기록은 잡을 때의 `sending_at`으로 맞춘다. 그래서 전달 불명이 된 뒤에도 SENT는 기록된다.
- 매 이벤트마다 발송 작업을 깨우면 작업이 너무 많아진다. 그래서 확인 필요 히스토리가 생겼고 Slack 알림을 켠 기수일 때만 깨운다.

## 검증
- 전체 검사:
  - `ruff check`·`ruff format --check`
  - `mypy`·`mypy tests`
  - `lint-imports`(12 계약)
  - `pytest` 1,784개 통과(통합·API 포함)
- 새 테스트:
  - 알림 문구 7개
  - 발송 규칙(429 재시도·전달 불명·실패·고치기 횟수)
  - Slack 보내기·고치기
  - 저장소 8개(큐 대상·중복 없음·한 건씩 잡기·재시도 시각·lease 경계·다른 잡기 무시·고치기 예약·새 예약 보존·console 제외)
  - 발송 서비스 11개(채널·태그·링크, 처리 줄, 취소·실패 5가지, 그날 늦게, 결과 분류, 고치기·포기)
  - DB 제약(즉시 알림은 히스토리 필수·CASCADE·종류·고치기 횟수)
  - API: ZEP 수신이 깨우는지, 확인·정정 뒤 고치기 예약·깨우기, 사유 필수
- 마이그레이션 64: `aerich upgrade` → `aerich migrate`("No changes detected") → `aerich downgrade -v 64` → `upgrade`.
- DBML: `@dbml/core`(dbmlv2) 파싱 61개 테이블.
- 프론트엔드: `typecheck`·`format:check`.
- 실제 Slack 채널로 보내 보지는 않았다. 개발 환경은 `SLACK_DRIVER=console`이다. 실제 발송은 사용자가 채널·터널을 준비한 뒤 확인한다.

## 남은 작업
- AT-13b: Slack 버튼([정정 불필요]·[휴식으로 처리] + 사유 창, `POST /integrations/slack/interactions`)과 08:00 아침 요약.
- AT-13c: 수강생 Discord DM. 여기서 `notify_discord`·`dm_messages`를 정리한다.
- AT-14: 발송 이력·전달 불명 확인과 운영 경고.
