# 출결 감시(Auto_monitor 이전) 백엔드 상세 구현계획

> 상태: **재개** (2026-12-10): ZEP 로그는 Slack Events API로 실시간 수신하고(T17, 채널 이력 읽기 없음), 원본 감시 엔진 대신 새 판정 규칙(T20)으로 `zep_daily_logs`에 기록한다. AT-1·AT-2 완료(그대로 둠), 남은 작업은 AT-3a~AT-10(T26·T27)
> 결정: `docs/decisions.md` §2-2 **T1~T33** (다르면 decisions가 우선. T2·T8·T16은 T17~T25로 바뀜)
> 원본: `prev_tools/Auto_monitor-main` 클라우드판(발송·Slack·Discord 부분만 참고), 분석 `docs/analysis/Auto_monitor.md`(로컬 전용)
> 화면 계획: `docs/implement_plans/attendance_frontend.md`
> 이전 계획(2026-12-02, Slack Events·이력 복구·엔진 포팅)은 git 이력에 있다

---

## 0. 범위

### 포함
- **수집**: Slack Events API → `POST /integrations/slack/events` (T17). 원본 이벤트는 저장하지 않는다
- **수강생 연결**: ZEP 닉네임(저장값 또는 기본값 `과정코드_기수_이름`) → 수강생, 확인 필요 닉네임(동명이인) (T18)
- **기수 감시 설정**: 입실·퇴실 시간, 지각 유예, 회당·하루 휴식 제한, 행정 처리 기준, 점심, 재입실 대기, ZEP 로그 채널, 수업 요일·휴강일, Discord DM 문구 5개. 과정별 Slack 알림 채널 (T19)
- **판정**: 정상/지각 입실·미입실, 정상/조기 퇴실, 정상 휴식·회당 초과·총량 초과 → `zep_daily_logs` (T20·T23)
- **알림**: 정상이 아니면 과정 Slack 채널(조교/조교+매니저 태그) + 수강생 Discord DM, 발송 큐·상태 머신·확인 처리, 수업 종료 요약 (T21)
- **사유 처리**: Slack 버튼·관리 API로 사유 선택 → 처리 완료 (T22)
- 과정 알림 채널·기수 ZEP 로그 채널 만들기(비공개, 고정 이름, 과정 운영진 초대)와 ZEP 연결 안내 (T27)
- 감시 시작·중지·운영 상태, 설정 변경 이력(보기만, T29), 설정 점검, 현황·기록 조회, 운영 경고, 정리 작업, 전환 절차 문서

### 제외
- Slack 채널 이력 읽기(`conversations.history`)·1분 보정 동기화·당일 재생·메시지 수정/삭제 반영 (T17)
- Slack 워크플로우·커스텀 앱 함수 수집(처음 결정, 같은 날 Events API로 바꿈)
- 원본 감시 엔진 포팅·골든 테스트, 미접속·카메라 OFF 누적 타이머, 20/25/30분 단계, 카메라 ON 확인, 복귀 알림 (T20)
- 사전 공유(출결 공지) 채널 읽기·반영 (T20)
- 제외 닉네임, 닉네임 변경 확인 후보 (T18), Discord 채널 대체 발송·재발송 간격 (T21)
- Firestore 가져오기 CLI (T25)
- 로컬 앱 전용 기능(T1), 기수 생성·일괄 등록, 봇 토큰 화면 입력(T5), 운영진 홈 '처리할 일'의 출결 항목

---

## 1. 기존 구현 보호 원칙 (반드시 지킨다, T13)

멘토링·디스코드 등 기존 **기능 동작**을 바꾸지 않는다. 출결에 필요한 **스키마 변경은 한다.** PR마다 아래를 확인한다.

1. **새 컨텍스트 `app/contexts/attendance/`에 담는다.** 기존 컨텍스트의 동작·검증·응답 필드는 바꾸지 않는다. 다른 컨텍스트 데이터는 그 컨텍스트의 공개 조회 함수(application)를 읽기 전용으로 쓰거나 `app/composition`에서 조합한다(`lint-imports` 유지).
2. **기존 테이블 변경은 새 칸만**: `bootcamps.attendance_slack_channel_id`(AT-3a), 이미 있는 `students` 출결 칸·`employees.slack_member_id`(AT-1). 새 칸은 NULL 허용, 명단 동기화(A10·A19)는 출결 칸을 덮어쓰지 않는다. 기존 API 응답에는 새 필드만 더한다.
3. **AT-1의 출결 테이블은 운영 데이터가 없어 새 마이그레이션으로 고친다**(T24). 커밋된 마이그레이션 43은 고치지 않는다.
4. **권한은 카탈로그에 이미 있는 8개**(T9)를 그대로 쓰고 설명 문구만 새 기능에 맞춘다. 권한 코드·직위 권한은 건드리지 않는다.
5. **공휴일은 `public_holidays`를 읽기만** 한다(T7).
6. **알림 발송은 출결 전용 큐**(`attendance_deliveries`)를 쓴다. 메일·SMS·멘토링 알림·디스코드 작업 흐름은 바꾸지 않는다.
7. **워커 작업은 새 모듈 `app/workers/tasks/attendance.py`**(compose의 worker·scheduler 명령에 추가). 기존 정기 작업 시각과 겹치지 않게 정리 작업 시각을 고른다.
8. 공용 부품(`core/*`, `shared/*`, `integrations/*`)을 고치면 기존 호출부 동작이 그대로인지 테스트로 확인하고 PR 본문에 적는다.
9. 매 PR에서 **기존 테스트 전체**가 고치지 않은 채 통과해야 한다.

---

## 2. 공통 규약

### 2.1 API
- 기수 단위: `/api/v1/admin/cohorts/{cohort_id}/attendance/...`
- 과정 단위: `/api/v1/admin/bootcamps/{bootcamp_id}/attendance/...` (과정 알림 채널)
- 기수 무관: `/api/v1/admin/attendance/...` (연결 상태·Slack/Discord 디렉터리, AT-2)
- 외부(인증 없음, Slack 서명 ±300초 + 팀 ID): `POST /api/v1/integrations/slack/events`(ZEP 로그, T17), `POST /api/v1/integrations/slack/interactions`(사유 버튼, T22)
- 응답·오류·페이지는 기존 규약. 외부 ID(Slack·Discord)는 문자열. 시각은 `timestamptz`, 날짜는 KST `date`, 하루 중 시각은 자정부터 지난 분(`smallint`).

### 2.2 권한 (T9, 코드 그대로)
| 코드 | 조회 | 관리 |
| --- | --- | --- |
| `attendance.monitor` | 현황·판정 기록·수업 종료 요약·운영 경고 | 감시 시작·중지 |
| `attendance.settings` | 감시 설정·변경 이력·과정 알림 채널·봇 연결 상태 | 설정 수정, 운영 상태 전환, 과정 알림 채널 수정 (복원 없음, T29) |
| `attendance.roster` | 수강생 ZEP·Discord 연결·확인 필요 닉네임 | ZEP 닉네임 저장, Discord ID, 일시 감시 제외, Discord 시험 발송 |
| `attendance.delivery` | 발송 이력 | 발송 확인 처리·다시 보내기, **판정 기록 사유 처리**(T22) |
- 모두 기수에 속한 권한(담당 범위). 과정 알림 채널은 그 과정에 속한 기수 중 하나라도 담당이면 조회, 수정은 데이터 범위 전체 또는 과정 담당(구현 때 기존 `bootcamp_param` 범위 규칙을 따른다).
- 관리는 조회를 포함(A86), 최고 관리자는 모두.

### 2.3 외부 연동 (T5·T10, AT-2에서 만든 것)
| 연동 | 위치 | 환경 변수 |
| --- | --- | --- |
| Slack Web API (`chat.postMessage`·`chat.update`·`chat.getPermalink`·`conversations.info`·`conversations.create`·`conversations.invite`·`users.info`) | `integrations/slack/client.py` | `SLACK_DRIVER`, `SLACK_BOT_TOKEN`, `SLACK_SIGNING_SECRET`, `SLACK_WORKSPACE_ID` |
| Slack 서명 검증(이벤트·인터랙션) | `integrations/slack/signature.py` | `SLACK_SIGNING_SECRET` |
| Discord REST v10 (DM) | `integrations/discord/client.py` | `DISCORD_DRIVER`, `DISCORD_BOT_TOKEN` |
- Slack 앱 하나가 **ZEP 로그 이벤트 수신 + 과정 알림 채널 발송 + 사유 버튼**을 맡는다. 스코프: `channels:history`(비공개 로그 채널이면 `groups:history`) — 채널을 읽어 오려는 게 아니라 메시지 이벤트를 받는 데 필요, `chat:write`, `channels:read`, `groups:read`, `users:read`, `groups:write`(비공개 채널 만들기·초대, T27). Event Subscriptions(봇 이벤트 `message.channels`·`message.groups`)와 Interactivity의 Request URL. 봇은 ZEP 로그 채널과 과정 알림 채널에 초대한다. 앱마다 URL이 하나라 개발(터널)·운영은 Slack 앱을 나눈다.
- 봇은 자기가 들어간 모든 채널의 메시지를 이벤트로 받으므로 **채널 필터(등록된 ZEP 로그 채널만)와 자기 `bot_id` 필터**가 반드시 필요하다.
- Slack 앱 설정 방법은 `external_setup.md` §9를 이 내용으로 고친다(AT-6).

### 2.4 Redis (T24)
| 키 | 내용 | 수명 |
| --- | --- | --- |
| `oz:attendance:student:{cohort_id}:{student_id}` (해시) | 날짜, 상태 앎 여부, 접속 여부, 카메라 ON 여부, 입실 시각, 현재 휴식 시작·`zep_daily_logs` 행 ID, 마지막 `message_ts`, 확정된 하루 휴식 누계(분), 조기 퇴실 대기 시작, 이번 휴식에 보낸 알림 구분 | 2일 TTL |
| `oz:attendance:due` (정렬 집합) | 멤버 `{cohort_id}:{student_id}`, 점수 = 다음에 확인할 시각(휴식 제한·총량 도달, 재입실 대기 끝) | 처리하면 지움 |
| `oz:attendance:lock:{cohort_id}:{student_id}` | 수강생별 잠금(이벤트·1분 작업 공용, 짧은 만료) | 10초 |
| `oz:attendance:unresolved:{cohort_id}:{date}` (해시) | 확인 필요 닉네임(동명이인) | 2일 TTL |
| `oz:attendance:worker` (해시) | 1분 작업 시작·완료 시각, 마지막 오류 | - |
| `oz:attendance:ingest` (해시) | 마지막 수신 시각, 오늘 받은 수·버린 수(사유별) | 2일 TTL |
- Redis를 잃으면 수강생은 '상태 모름'이 되고 다음 이벤트부터 판정한다. 하루 휴식 누계는 `zep_daily_logs`에서 다시 계산한다(T20 ⑦).

### 2.5 백그라운드 작업 (taskiq)
| 작업 | 주기 | 내용 |
| --- | --- | --- |
| `attendance.tick` | 1분 | 단일 실행 락. ① `due`에서 시각이 된 수강생 처리(휴식 초과 기록·알림, 조기 퇴실 확정) ② 감시 중 기수의 `입실 시간 + 유예` 미입실 판정 ③ 수업 종료 요약 후보 ④ 만료된 `sending` → `uncertain` ⑤ 대기 발송 ⑥ Slack 사유 처리 표시 수정 |
| `attendance.cleanup` | 매일 04:30 KST | 기수 종료 + 90일 지난 발송 이력 삭제(T6). `zep_daily_logs`는 영구(T23) |
- 이벤트 수신은 판정까지 바로 하고 200을 준다(Slack 3초 제한. 수강생 하나 잠금 + 행 1~2개라 짧다). 커밋에 실패하면 5xx를 줘 Slack 재시도(즉시·1분·5분)를 받는다. 알림은 발송 큐에 넣고 tick이 보낸다.

### 2.6 멱등·동시성
- 같은 수강생 이벤트는 잠금 안에서 하나씩. 마지막 반영 `message_ts`보다 이르거나 같으면 버린다(중복 수신 포함, T20 ⑥).
- 발송 키는 결정적 해시 PK + `ON CONFLICT DO NOTHING`: 판정 알림 `sha256(cohort:log_id:category:channel)`, 요약 `sha256(cohort:daily_summary:date:part)`. 발송은 `SELECT … FOR UPDATE SKIP LOCKED`.
- 설정은 `revision` 낙관적 잠금(409), 발송 유효성은 `delivery_revision`(채널·담당·DM 설정·시간표가 바뀔 때만 +1).
- `uncertain`은 자동 재발송하지 않는다. 운영진 확인 처리로만 `sent` 또는 `pending`(최대 3회).

---

## 3. 데이터 모델 (마이그레이션 55~, T24)

### 3.1 그대로 쓰는 것
| 필요한 것 | 쓰는 곳 |
| --- | --- |
| 기수·과정·담당 범위 | `cohorts`, `bootcamps`(`code` = 닉네임 과정코드), `cohort_staffs`·`bootcamp_staffs` |
| 알림 담당 (T4) | 조교 = 기수 담당자, 매니저 = 과정 담당자 중 직위 '운영 매니저'. 발송 직전에 계산 |
| 수강생·감시 제외 | `students`(수강 상태, `zep_nickname`(기본값과 다를 때만), `discord_user_id`, `attendance_paused_from·until·reason`) |
| 담당자 Slack 태그 | `employees.slack_member_id` |
| 공휴일 | `public_holidays` (읽기만) |
| 설정 변경 이력(보기만), 발송 확인 처리, 닉네임 저장 기록 | `audit_logs` (target_type `attendance_settings`·`attendance_delivery`·`student`) |

### 3.2 바꾸는 것 (마이그레이션 55)
| 대상 | 변경 |
| --- | --- |
| `attendance_inbox_events`, `attendance_cohort_states`, `attendance_daily_reports` | **삭제** |
| `attendance_settings` | 지움: `zep_channel_ids`, `notice_channel_ids`, `class_start_minute`, `class_end_minute`, `tracking_delay_minutes`, `camera_on_confirm_minutes`, `ignored_zep_nicknames`, `discord_mode`, `discord_channel_id`, `fallback_to_channel`, `cooldown_minutes`, `notify_absence`, `notify_camera_off`, `absence_message`, `camera_off_message`. 더함: `zep_log_channel_id varchar(32) null`, `entry_minute`(610 = 10:10), `exit_minute`(1120 = 18:40), `late_grace_minutes`(10), `break_limit_minutes`(20), `daily_break_limit_minutes`(60), `admin_basis`(`PER_BREAK`·`DAILY_TOTAL`, 기본 `DAILY_TOTAL`), `reentry_wait_minutes`(10), `dm_messages jsonb`(구분 5개 → 문구, 기본 문구). 그대로: `status`, `monitoring_enabled`, `notifications_enabled`, `notify_slack`, `notify_discord`, `activated_at`, `class_days`, `lunch_start_minute`, `lunch_end_minute`, `closed_days`, `revision`, `delivery_revision`. CHECK: 입실 < 퇴실, 점심 범위, 분 값 ≥ 0, `break_limit_minutes` ≥ 1, `daily_break_limit_minutes` ≥ 1, DM 문구 키 5개, `zep_log_channel_id`에 인덱스(수신 때 확인) |
| `bootcamps` | 더함: `attendance_slack_channel_id varchar(32) null` (과정 Slack 알림 채널, T19) |
| `zep_daily_logs` | **새로** (§3.3) |
| `attendance_deliveries` | 칸 정리: `kind`(`LOG_ALERT`·`DAILY_SUMMARY`), `zep_daily_log_id uuid null`(FK), 원본 전용 칸(`recovery_confirmation`, `slack_confirmation`, `guidance_completion`)은 지우고 `resolution_update jsonb`(사유 처리 표시 수정 예약)로 바꾼다. 상태 머신·`transitions`·lease·확인 처리 칸은 그대로 |

### 3.3 `zep_daily_logs` (T23)
| 칸 | 내용 |
| --- | --- |
| `id` | uuid7 PK |
| `cohort_id`, `student_id` | FK, 인덱스 (cohort, log_date), (student, log_date) |
| `log_date` | KST 날짜 |
| `event_type` | `ATTENDANCE`(입/퇴실) · `CAMERA`(카메라) |
| `category` | `NORMAL_ENTRY` · `LATE_ENTRY` · `NO_ENTRY` · `NORMAL_EXIT` · `EARLY_EXIT` · `NORMAL_BREAK` · `BREAK_OVER_LIMIT` · `DAILY_BREAK_OVER_LIMIT` |
| `status` | `NORMAL` · `CHECK_REQUIRED` · `ACTION_REQUIRED` · `RESOLVED` |
| `judged_status` | 판정 때 상태(처리 완료 뒤에도 남김) |
| `started_at`, `ended_at` | 입실·퇴실은 그 시각(`ended_at` NULL, 조기 퇴실은 다시 들어온 시각), 휴식은 꺼진 때~켠 때 |
| `break_minutes` | 휴식 분(감시 시간 안, 점심 제외). 진행 중이면 그때까지 |
| `daily_break_minutes` | 이 휴식까지 하루 누계 |
| `ongoing` | 진행 중인 휴식·조기 퇴실 |
| `start_message_ts`, `start_message_text` | 시작 근거 Slack 메시지 ts·원문 (T28): 입실은 입장·카메라 ON, 퇴실은 퇴장, 휴식은 카메라 OFF. 미입실은 없음 |
| `end_message_ts`, `end_message_text` | 끝 근거 메시지 ts·원문: 휴식은 카메라 ON, 조기 퇴실·미입실은 다시 들어온 입장. 채널은 기수 ZEP 로그 채널, 링크는 채널 ID + ts로 만든다 |
| `resolution_reason` | `NETWORK` · `PRE_APPROVED` · `OUTING_ADMIN` · `BREAK_HANDLED` · `OTHER` (T22) |
| `resolution_memo`, `resolved_by`(FK users), `resolved_at` | `OTHER`면 메모 필수(CHECK) |
| `created_at`, `updated_at` | |
- 부분 UNIQUE: (student_id, log_date) WHERE category IN (`NORMAL_ENTRY`, `LATE_ENTRY`) 처음 입실 하나, (student_id, log_date) WHERE category = `NO_ENTRY`, (student_id, log_date) WHERE category = `NORMAL_EXIT`.
- 인덱스 (cohort_id, log_date, status) — 현황·요약·확인 필요 목록.
- `docs/database_schema_v2.dbml`도 같은 커밋에서 고치고 `@dbml/core`로 검증한다.

---

## 4. 판정 규칙 (T20, `contexts/attendance/domain/`)

프레임워크·DB에 의존하지 않는 순수 모듈로 만들고 상태 전이표와 경계값을 단위 테스트로 고정한다.

| 모듈 | 내용 |
| --- | --- |
| `zep_log.py` | Slack 메시지 이벤트(`event.text`·`event.ts`·`channel`·`subtype`) 정규화, 네 종류 파서(한국어 형식 + 원본의 영어 형식). 퇴장과 카메라 OFF는 이모지가 같아 문구로 가른다 |
| `nickname.py` | 저장된 ZEP 닉네임으로 수강생 찾기(대소문자 무시, T33). 닉네임은 학사가 `과정코드_기수(2자리)_이름` + 동명이인 A·B·C로 채워 둔다 |
| `schedule.py` | 그날이 감시일인지(수업 요일·공휴일·휴강일·일시 제외), 감시 구간 `[입실 + 유예, 퇴실]` − 점심, 구간 길이 계산 |
| `state.py` | 수강생 상태 값 객체와 이벤트별 전이 |
| `judgement.py` | 입실·퇴실·휴식 판정, 상태(정상·확인 필요·조치 필요), 다음 확인 시각 |
| `messages.py` | Discord DM 문구 치환 (Slack 블록(3인칭, 담당자 태그, 사유 버튼)·수업 종료 요약은 AT-8, T34) |

### 4.1 이벤트별 처리
| 이벤트 | 상태 변화 | 기록 |
| --- | --- | --- |
| 입장 | 접속, 카메라 OFF로 봄 | 그날 첫 입실이면 입실 판정(정상·지각). 미입실 행이 있으면 지각 입실을 따로. 조기 퇴실 대기 중이면 대기 취소(기록 없음). 조기 퇴실로 확정된 뒤면 그 행에 `ended_at`. 감시 구간 안이면 휴식 시작(이미 진행 중이면 이어 감) |
| 카메라 OFF | 카메라 OFF | 감시 구간 안이고 휴식 중이 아니면 휴식 시작(행 만들기, `NORMAL_BREAK` 진행 중), `due`에 회당 제한·총량 도달 시각 |
| 카메라 ON | 접속, 카메라 ON | 정규 시작 이후 그날 첫 입실 신호면 입실 판정. 진행 중 휴식을 닫고 감시 구간 안 시간으로 확정(구분 최종, 하루 누계 갱신), `due`에서 뺌 |
| 퇴장 | 미접속, 카메라 OFF | 퇴실 시간 이후면 정상 퇴실(하루 하나). 그 전이면 조기 퇴실 대기 시작(`due` = 퇴장 + 재입실 대기, 입실 시간 전·점심은 세지 않음 T34). 감시 구간 안이면 휴식 시작(이미 진행 중이면 이어 감) |
- 휴식이 감시 구간 밖으로 걸치면 구간 안 시간만 센다. 점심 시작 때 진행 중이던 휴식은 점심 동안 멈춘 것으로 계산하고, 점심 끝에 카메라가 아직 꺼져 있으면 같은 휴식으로 이어진다.
- 퇴실 시간에 진행 중인 휴식은 퇴실 시간으로 닫는다.
- 상태를 모르는 수강생(그날 Redis 상태 없음 + 감시 시작이 그날 입실 판정 시각 뒤, 또는 Redis 손실)은 첫 이벤트로 상태만 알고, 그 이벤트가 입장·카메라 ON이면 입실로 본다. 미입실 판정은 하지 않는다.

### 4.2 시간 기준 처리 (1분 작업)
- 휴식 중 `due`가 되면: 회당 제한을 넘었으면 `BREAK_OVER_LIMIT`, 하루 누계(확정분 + 진행분)가 총량을 넘었으면 `DAILY_BREAK_OVER_LIMIT`으로 올리고 알림(구분마다 한 번). 다음 `due`는 총량 도달 시각.
- 하루 총량을 이미 넘긴 뒤 시작한 휴식은 시작 즉시 `DAILY_BREAK_OVER_LIMIT`(알림 한 번).
- 조기 퇴실 대기가 끝났는데 돌아오지 않았으면 `EARLY_EXIT`(확인 필요).
- `입실 시간 + 지각 유예`가 지나면 감시 대상(수강 중·일시 제외 아님·감시일) 중 입실 신호가 없는 수강생에게 `NO_ENTRY`(확인 필요). 감시 시작이 그 시각 뒤인 날은 하지 않는다.
- 상태: 회당 초과·총량 초과 중 `admin_basis`로 고른 쪽 = 조치 필요, 다른 쪽 = 확인 필요. 한 행에 둘 다 해당하면 무거운 쪽(조치 필요).

### 4.3 수업 종료 요약
- `퇴실 시간 + 재입실 대기`가 지나 그날 판정이 확정되면, 그날 정상이 아닌 행(처리 완료 포함, 사유 표시)을 구분별로 모아 과정 알림 채널에 보낸다. 첫 부분에 조교·매니저 태그. 길면 여러 부분으로 나눈다(원본 분할 규칙).
- 이미 보냈거나 `uncertain`이면 다시 보내지 않는다. 전날 요약은 다음 날 보내지 않는다(원본).

---

## 5. PR 계획 (T26)

순서는 T12(백엔드 전부 → 화면). 🔒는 실제 확인에 외부 준비물이 필요한 PR(테스트는 가짜 어댑터).

### AT-3a. 테이블 정리·감시 설정·시작/중지·알림 담당·과정 알림 채널
- 마이그레이션 55(§3.2) + 모델·DBML, 지운 테이블의 모델·테스트 정리
- `GET/PUT /admin/cohorts/{id}/attendance/settings` — 감시 설정 한 문서(T19), `revision` 409, 처음 조회는 기본값(DRAFT), 처음 저장 때 행 생성. 응답에 **알림 담당(계산값, 읽기 전용)**: 조교·매니저와 Slack ID 유무, 과정 알림 채널 지정 여부
- `GET/PUT /admin/bootcamps/{id}/attendance/slack-channel` (과정 알림 채널, `attendance.settings`)
- 알림 담당 계산 함수(organization 공개 조회)
- 직원 수정 API·직원 응답에 `slack_member_id`(기존 필드·검증 그대로)
- `POST …/attendance/start|stop`(`monitor.manage`), `POST …/attendance/status`(운영 상태, `settings.manage`), 발송 켜기·끄기(T15). [감시 시작] 조건: ZEP 로그 채널 ID·과정 알림 채널 있음, 운영 상태가 종료·보관 아님, Slack 봇 `connected`
- 권한 설명 문구 갱신, `external_setup.md` §9 Slack 스코프 정리
- 테스트: 마이그레이션 왕복, 제약, 권한·담당 범위, 409, 시작 조건

### AT-3b. 변경 이력·설정 점검 (T29: 복원 없음)
- `GET …/attendance/changes?limit=&before=`(`settings.read`): 기수 설정 기록 + 과정 알림 채널 변경을 합쳐 최신순, 50개씩 uuid7 커서, 항목마다 종류(update·start·stop·status·alert_channel)·처리자 이름·바뀐 칸 요약·전/후 스냅샷
- `POST …/attendance/setup-check`(`settings.read`, 저장된 설정 기준): Slack 봇 연결, ZEP 로그 채널·과정 알림 채널(`conversations.info`로 봇이 볼 수 있고 들어가 있는지), 알림 담당 Slack ID, Discord DM을 켰으면 기수 서버에 봇이 있는지 → 항목별 `ok`·`error`·`skipped`
- 테스트: 이력 합치기·요약·커서, 점검 결과(가짜 Slack·Discord), 권한

### AT-3c. Slack 채널 만들기 (T27) 🔒
- `POST /admin/bootcamps/{id}/attendance/slack-channel`: 비공개 채널 `{과정코드}-출결알림` 만들기 → 만든 사람 + 과정 운영진 전체(과정 담당자 + 그 과정 모든 기수의 기수 담당자, Slack ID 있는 사람) 초대 → `bootcamps.attendance_slack_channel_id` 저장 (`attendance.settings.manage`)
- `POST /admin/cohorts/{id}/attendance/zep-log-channel`: 비공개 채널 `{과정코드}-{기수}기-zep-monitoring` 만들기 → 같은 초대 → 기수 감시 설정 `zep_log_channel_id` 저장(`revision` +1, 변경 이력). 응답에 채널 이름·ID·초대 결과(초대 못 한 사람과 사유) — 화면이 ZEP 연결 안내를 보여 준다
- 지정된 채널이 이미 있으면 만들지 않는다(409 `attendance_channel_already_set`, T30). ZEP 로그 채널은 요청에 `revision`을 받아 채널을 만들기 전에 확인한다
- 같은 이름이 있으면(`name_taken`) 409 `slack_channel_name_taken`, 채널 만들기가 막힌 워크스페이스(`restricted_action`)·스코프 없음은 422 `slack_restricted_action`·`slack_missing_scope`, console·설정 없음은 503. 한글 채널 이름이 되는지 개발 앱으로 먼저 확인
- 테스트: 가짜 Slack으로 만들기·초대·저장, 초대 일부 실패, 이름 중복, 권한·담당 범위

### AT-4. 수강생 연결 (PR 세 개, T31·T33)
- **AT-4a 목록·수정**
  - `GET …/attendance/roster`: 기수 `students`(원본 삭제 제외) + ZEP 닉네임(저장값 또는 기본값, 출처 `saved`·`default`) + Discord + 감시 제외(`not_enrolled`·`paused`) + `needs_nickname`(동명이인), 건수 `total`·`monitored`·`needs_nickname`. 오늘 마지막 관측·확인 필요 닉네임 API는 없앰(T31)
  - `PUT …/attendance/roster/{student_id}`: ZEP 닉네임(기본값과 같으면 비움)·Discord ID·일시 감시 제외 기간·사유(`audit_logs`), 기수 안 닉네임 유일(저장값과 다른 수강생의 기본값 충돌 포함 409), Discord ID 유일 409
  - 테스트: 기본값 계산, 유일성, 수강 종료 자동 제외, 동명이인 표시, 다른 기수 학생 404, 권한
- **AT-4b 디스코드**
  - `GET …/attendance/discord/members`(기수 서버), `POST …/attendance/discord/test`(시험 DM — 운영진 본인에게만, 고른 구분의 문구, T31)

- **AT-4c ZEP 닉네임 자동 채우기 (T33)**
  - 마이그레이션 56: `students.zep_nickname_source`(AUTO·MANUAL, 닉네임과 함께)·`zep_nickname_changed_at`
  - 학사 `domain/zep_nickname.py`(`과정코드_기수(2자리)_이름` + 동명이인 A·B·C, 명단 순서, MANUAL 유지, 원천 삭제는 비움), `ZepNicknameRefresher`(명단 동기화 끝·자동으로 되돌릴 때), CLI `fill-zep-nicknames`
  - 수강생 연결 응답: 닉네임·출처(auto·manual)·자동 변경 시각·`duplicate_name`, 건수 `duplicate_name`·`no_nickname`. 비워 저장하면 자동으로 되돌림, 지금 값 그대로면 출처 유지, 닉네임 충돌은 대소문자 무시

### AT-5. 판정 도메인 (PR 두 개, T32)
- AT-5a: `zep_log.py`(시각은 Slack `ts`만, 종류는 문구로)·`nickname.py`·`schedule.py`
- AT-5b: `state.py`·`judgement.py`·`messages.py`(DM 문구 치환만, Slack 블록·수업 종료 요약은 AT-8, T34), 재입실 대기는 입실 전·점심 제외(T34)
- §4의 순수 모듈과 단위 테스트(상태 전이표 전 경로, 지각 유예·재입실 대기·회당·총량 경계값, 점심·구간 밖 걸침, 상태를 모를 때, 순서·중복)

### AT-6. Slack 이벤트 수신·Redis 상태·`zep_daily_logs` 기록 🔒
- `POST /integrations/slack/events`: 원문으로 서명 확인(AT-2) → `url_verification`이면 challenge → 팀 ID → 채널·`bot_id`·subtype 필터 → 파서 → 닉네임 해석(기수·수강생) → 그 기수 감시 중·감시일·`channel_id` 일치 확인 → 수강생 잠금 → 상태 전이·판정 → `zep_daily_logs` 저장(한 트랜잭션) → Redis 상태·`due` 갱신(커밋 후) → 정상이 아니면 발송 후보. 버린 사유는 `oz:attendance:ingest`에 센다
- `external_setup.md` §9 Slack 앱 설정(스코프·Event Subscriptions·Interactivity·채널 초대·개발/운영 앱 분리)
- 테스트: 서명 401·팀 403·`url_verification`, 재시도 헤더(`X-Slack-Retry-Num`) 중복, 다른 채널·우리 봇·수정/삭제 subtype 무시, 형식 아닌 닉네임·다른 채널·감시 꺼짐 무시, 동명이인 확인 필요, 순서 뒤바뀜·중복, 이벤트별 행 생성(원본 `cloudCore` 테스트의 Slack 이벤트 본문 형식 사용)

### AT-7. 1분 작업
- `attendance.tick` ①~③(§2.5): 휴식 초과·총량 초과, 조기 퇴실 확정, 미입실, 수업 종료 요약 후보
- worker·scheduler 명령에 모듈 추가
- 테스트: `FixedClock`으로 시각을 옮기며 전 시나리오, 단일 실행 락

### AT-8. 발송·상태 머신 🔒
- `messages.py`에 Slack 알림 블록(3인칭, 담당자 태그, 사유 버튼)·수업 종료 요약(분할) 추가 (T34)
- 발송 후보 → 큐: Slack(과정 알림 채널, 태그 T21, 사유 버튼) + Discord DM(켜짐·ID 있음, 구분별 문구). DM 실패는 `failed` + Slack 알림에 'DM 못 보냄' 줄
- tick ④⑤: 만료 `sending` → `uncertain`, 대기 발송(Slack 채널별 1.1초·Discord 0.22초 간격, 429 `retry-after`), 발송 직전 재검증(감시·발송 켜짐, `delivery_revision`, 기록이 아직 정상이 아님), `chat.getPermalink`
- `GET …/attendance/deliveries?date=&status=&cursor=`, `POST …/attendance/deliveries/{id}/review`(전달됨 | 다시 보내기, 최대 3회)
- 테스트: 상태 머신 전 경로, 중복 없음, DM 실패 표시, 수동 재발송 한도

### AT-9. 사유 처리 🔒
- `POST /integrations/slack/interactions`: 사유 선택(버튼 → 선택 메뉴, '기타'는 메모 입력 모달) → 누른 사람이 그 알림에 태그된 담당자인지 확인 → 기록 처리 완료 → 표시 수정 예약
- `POST …/attendance/logs/{log_id}/resolution`(관리 페이지, `delivery.manage`). 처리 완료된 기록도 관리 페이지에서 사유·메모를 다시 고를 수 있다(덮어쓰기, 전·후는 `audit_logs`). Slack 버튼은 처리하면 사라진다. 처리 취소는 없다(T22)
- tick ⑥: `chat.update`(버튼 지우고 '✅ 사유 | @처리자 | 시각' 줄), 편집 lease·최대 5회
- 테스트: 담당 아닌 사람 거부, 기타 메모 필수, 동시 처리, 이미 처리된 기록

### AT-10. 현황·기록 조회·운영 경고·정리·전환 절차
- `GET …/attendance/status`: 수강생별 지금 상태(접속·카메라·진행 중 휴식·오늘 휴식 누계/남은 총량·확인 필요 건수·감시 제외·상태 모름), 요약 (`monitor.read`)
- `GET …/attendance/logs?date=&status=&category=&student_id=&cursor=`: 판정 기록 목록·건수, `GET …/attendance/daily-summaries/{date}`(요약 발송 상태)
- `GET …/attendance/operations`: 운영 경고 — 오늘 수신 없음(수업 중 N분), 버린 이벤트 급증, 확인 필요 닉네임, 담당자·Slack ID·알림 채널 없음, 발송 대기·불확실·실패, 1분 작업 지연, 공휴일 데이터 없음
- `attendance.cleanup`
- `docs/operations/attendance_cutover.md`: 원본 Firebase 감시·발송 끄기 → 감시 설정·알림 채널·Discord ID·Slack ID 등록 → Slack 앱 Request URL 교체·로그 채널 수신 확인 → 감시 시작(같은 대상 동시 발송 금지)
- 테스트: 담당 범위, 경고 조건, 보관 기간 삭제

---

## 6. 선행 준비물 (외부)
- [ ] Slack 앱(개발용·운영용): 스코프(`channels:history`·`groups:history`·`chat:write`·`channels:read`·`groups:read`·`users:read`·`groups:write`), 봇 토큰·Signing Secret·팀 ID, Event Subscriptions(`message.channels`·`message.groups`)·Interactivity Request URL(개발은 터널), ZEP 로그 채널·과정 알림 채널에 봇 초대
- [ ] Discord 봇(T10 공유), SERVER MEMBERS INTENT, 기수 서버 초대
- [ ] 수강생 ZEP 닉네임을 `과정코드_기수_이름` 형식으로 쓰도록 안내
- [ ] 전환 일정(기존 Firebase 중지 시점)

## 7. 리스크
- **Slack 재시도(최대 5분)를 넘겨 빠진 메시지는 다시 받을 수 없다**(이력 읽기 없음) → 운영 경고(수업 중 수신 없음), 실패가 오래 이어지면 Slack이 이벤트 전달을 잠시 끄므로 같은 경고로 알아챈다, 판정은 받은 것만 하고 상태를 모르면 보류(T20 ⑦)
- 순서 뒤바뀜(동시 전달·재시도) → 수강생별 잠금 + 이른 것 버림. 퇴장·카메라 OFF처럼 같은 상태로 가는 쌍은 결과가 같다
- 닉네임 형식을 지키지 않는 수강생 → 이벤트가 버려지므로 운영 경고의 '버린 이벤트'와 수강생 연결 화면의 '오늘 관측 없음'으로 찾게 한다
- 동명이인 → 자동 연결하지 않고 확인 필요
- 매니저 판별이 직위 이름 '운영 매니저'에 묶임(T4) → 상수 하나, 없으면 운영 경고
- 공개 수신 주소 → Slack 서명·팀 ID·타임스탬프 검증

## 8. 진행 체크리스트
- [x] AT-1 출결 모델·마이그레이션·권한 코드 (#229, 구현 기록 backend/130 — 테이블 일부는 AT-3a에서 정리)
- [x] AT-2 Slack·Discord 어댑터와 연결 상태 (#230, 구현 기록 backend/131)
- [x] AT-3a 테이블 정리·감시 설정·시작/중지·알림 담당·과정 알림 채널 (#313, 구현 기록 backend/173)
- [x] AT-3b 변경 이력·설정 점검 (#314)
- [x] AT-3c Slack 채널 만들기 (#316)
- [x] AT-4a 수강생 연결 목록·수정 (#317)
- [x] AT-4b 디스코드 서버 멤버·시험 DM (#318)
- [x] AT-4c ZEP 닉네임 자동 채우기 (#319)
- [x] AT-5a 파서·닉네임 조회·감시 구간 (#320, 구현 기록 179)
- [x] AT-5b 상태 전이·판정 (#321, 구현 기록 180)
- [ ] AT-6 수신 API·Redis 상태·`zep_daily_logs` 기록 🔒
- [ ] AT-7 1분 작업
- [ ] AT-8 발송·상태 머신 🔒
- [ ] AT-9 사유 처리 🔒
- [ ] AT-10 현황·기록 조회·운영 경고·정리·전환 절차
