# 출결 감시(Auto_monitor 이전) 백엔드 상세 구현계획

> 상태: **보류** (2026-12-02, T16): ZEP 웹훅 직접 수집으로 바꾸기로 했으나 ZEP이 자체 서버 웹훅 주소를 받지 않아 ZEP 문의 답변까지 멈춤. AT-1·AT-2 완료. 재개 때 수집 부분(AT-5~AT-12)을 웹훅 기준으로 고친다
> 결정: `docs/decisions.md` §2-2 **T1~T16** (다르면 decisions가 우선)
> 원본: `prev_tools/Auto_monitor-main` 클라우드판(`src/cloud/*`, `src/monitor.ts` 등), 분석 `docs/analysis/Auto_monitor.md`(로컬 전용)
> 화면 계획: `docs/implement_plans/attendance_frontend.md`

---

## 0. 범위

### 포함 (T1)
- Slack Events 웹훅으로 ZEP 로그·사전 공유(출결 공지) 메시지 수집, 당일 이력 복구·1분 보정 동기화, 수정·삭제 메시지 반영(당일 재생)
- 감시 엔진 Python 포팅(T2): 미접속·카메라 OFF 누적, 카메라 ON 확인(3분), 점심·수업 시간 밖·주말·공휴일·휴강일 제외, 첫 입실 전 미접속, 조기 퇴실 스냅샷, 일일 지표
- 알림 단계 20분(조교 Slack + 수강생 Discord) / 25분(Slack) / 30분(조교+매니저 Slack), 복귀 알림과 원본 경고 수정, Slack '안내 완료' 버튼
- 수강생 Discord 안내(DM, 실패 시 채널), 재발송 간격(cooldown), 문구 치환 `{이름} {시간} {기준} {시작}`
- 사전 공유 공지 파싱(지각·외출·조퇴·휴가·병원·기타)과 그 시간대 알림 억제·사유 표시
- 수업 종료 2분 뒤 집계(15/20/30분 이상 목록)와 Slack 요약 발송
- 발송 큐(outbox)·상태 머신(`pending → sending → sent | failed | uncertain | cancelled`)·운영진 확인 처리(수동 재발송 최대 3회)
- 기수 출결 설정·변경 이력·복원, 감시 시작·중지·운영 상태, ZEP 계정 자동 연결·닉네임 변경 확인, 운영 경고
- Firestore 가져오기 CLI(T8)

### 제외
- 로컬 앱 전용 기능(T1): 자동 업데이트, Socket Mode, 설정 파일 내보내기·가져오기, `/zep/events` 개발용 웹훅, 로컬 JSON 저장
- 기수 생성·일괄 등록(기수는 학사가 원천), 공통 봇 토큰 화면 입력(T5), 기수 담당자 등록(조직 설정의 담당 배정을 쓴다)
- 운영진 홈 '처리할 일'에 출결 항목 추가 — 필요하면 화면 작업 때 따로 결정한다

---

## 1. 기존 구현 보호 원칙 (반드시 지킨다, T13)

멘토링 1단계에서 만든 **기능 동작**을 바꾸지 않는다. 출결에 필요한 **스키마 변경(기존 테이블 칸·제약 추가)은 한다.** PR마다 아래를 확인한다.

1. **새 컨텍스트 `app/contexts/attendance/`에 담는다.** 기존 컨텍스트(academy·organization·identity·mentoring·educator·access·audit)의 기존 동작·검증·응답 필드는 바꾸지 않는다. 필요한 칸 추가와 그 칸을 다루는 코드는 해당 컨텍스트에 넣는다. 다른 컨텍스트 데이터가 필요하면 그 컨텍스트의 **공개 조회 함수(application 계층)를 읽기 전용으로** 쓰거나 `app/composition`에서 조합한다(`lint-imports` 계층 규칙 유지).
2. **스키마 변경은 필요한 만큼 한다.** 기존 테이블 변경은 `students.zep_nickname`·`discord_user_id`(T3), `employees.slack_member_id`(T4)다. 새 칸은 NULL 허용으로 더해 기존 데이터·동작에 영향이 없게 하고, 명단 동기화(A10·A19)는 새 칸을 덮어쓰지 않는다. 기존 API 응답에는 새 필드만 더하고(생성 타입 갱신) 기존 필드는 그대로 둔다. `cohorts.discord_guild_id`는 그대로 쓴다(T10).
3. **권한은 카탈로그에 추가만** 한다(`access/domain/catalog.py`). 시드는 없는 권한만 넣는다(A84). 기존 권한 코드·직위 권한은 건드리지 않는다.
4. **공휴일은 `public_holidays`를 읽기만** 한다(T7). 멘토링 추가 휴일·금지 시간대와 섞지 않는다.
5. **알림 발송은 출결 전용 큐**를 쓴다. 기존 메일·SMS 드라이버, 멘토링 알림 작업·`after_commit` 흐름은 바꾸지 않는다.
6. **워커 작업은 새 모듈 `app/workers/tasks/attendance.py`**에 둔다. 기존 정기 작업 시각(00:00·00:05·03:00 등)과 겹치지 않게 정리 작업 시각을 고른다.
7. 공용 부품(`core/*`, `shared/*`)을 고쳐야 하면 **기존 호출부 동작이 그대로인지 테스트로 확인**하고 PR 본문에 적는다.
8. 매 PR에서 **기존 테스트 전체(현재 995개)**가 그대로 통과해야 한다. 기존 테스트를 고쳐서 통과시키지 않는다.

---

## 2. 공통 규약

### 2.1 API
- 기수 단위: `/api/v1/admin/cohorts/{cohort_id}/attendance/...` (멘토링의 `/admin/cohorts/{cohort_id}/mentoring/...`과 같은 모양)
- 기수 무관(연결 상태·디렉터리): `/api/v1/admin/attendance/...`
- 외부 웹훅: `/api/v1/integrations/slack/events`, `/api/v1/integrations/slack/interactions` (인증 없음, Slack 서명 검증)
- 응답·오류·페이지는 기존 규약(C 규칙, `{items, next_cursor}` 또는 `{items, total, limit, offset}`)을 따른다. 외부 ID(Slack·Discord)는 문자열(C4).
- 시각은 `timestamptz`, 날짜 키는 KST `date`. 원본의 epoch ms·ISO 혼용은 정리한다.

### 2.2 권한표 (T9)
| 코드 | 동작 | 범위 |
| --- | --- | --- |
| `attendance.monitor.read` | 현황·운영 경고·수업 종료 집계 조회 | 기수 담당 |
| `attendance.monitor.manage` | 감시 시작·중지 | 기수 담당 |
| `attendance.settings.read` | 출결 설정·변경 이력·봇 연결 상태 조회 | 기수 담당 |
| `attendance.settings.manage` | 설정 수정(채널·시간표·휴강일·Discord·문구), 운영 상태 전환, 변경 이력 복원 | 기수 담당 |
| `attendance.roster.read` | 수강생 연결·미등록 닉네임 조회 | 기수 담당 |
| `attendance.roster.manage` | ZEP·Discord 연결, 감시 제외, 제외 닉네임, 닉네임 변경 확인, Discord 시험 발송 | 기수 담당 |
| `attendance.delivery.read` | 발송 이력 조회 | 기수 담당 |
| `attendance.delivery.manage` | 불확실·실패 건 확인 처리(전달됨 / 재발송) | 기수 담당 |

- 카탈로그 area는 '출결 감시'. 관리는 조회를 포함한다(A86). 최고 관리자는 모두.
- 원본의 'admin 전용'(채널·서버 배정, 운영 상태, 복원)은 `attendance.settings.manage`에 포함한다. 직위별로 나눠 주면 된다.

### 2.3 외부 연동 어댑터·드라이버 (T5·T10)
| 연동 | 위치 | 드라이버 | 환경 변수 |
| --- | --- | --- | --- |
| Slack Web API | `integrations/slack/client.py` | `SLACK_DRIVER=console|slack` | `SLACK_BOT_TOKEN`, `SLACK_SIGNING_SECRET`, `SLACK_TEAM_ID` |
| Slack 서명 검증 | `integrations/slack/signature.py` | - | `SLACK_SIGNING_SECRET` (±300초) |
| Discord REST v10 | `integrations/discord/client.py` | `DISCORD_DRIVER=console|discord` | `DISCORD_BOT_TOKEN` |
- 포트(프로토콜)는 `contexts/attendance/domain/ports.py`, 구현은 `integrations/`, 조립은 `core`의 build 함수(메일·SMS 드라이버와 같은 방식). 운영에서 console이면 발송만 503(A29 방식).
- Slack 호출 간격(채널별 1.1초), Discord(0.22초), 429 `retry-after` 존중은 어댑터가 한다.
- 설정 추가는 `core/config.py`에 새 필드만 더한다. `docs/operations/production_notes.md`·`external_setup.md`에 Slack 앱(스코프 `channels:history groups:history channels:read groups:read users:read chat:write`, Events·Interactivity URL)과 Discord 봇(SERVER MEMBERS INTENT) 준비를 적는다.

### 2.4 백그라운드 작업 (taskiq)
| 작업 | 주기 | 내용 |
| --- | --- | --- |
| `attendance.tick` | 1분 | Redis 락(단일 실행, 150초)으로 감싼다. ① 감시 중 기수를 돌아가며(최대 15, 동시 4): 이력 복구 2페이지 → 배치 처리 최대 10회(55초) → ZEP 자동 연결 ② 만료된 `sending` → `uncertain` ③ 대기 발송(95초) ④ 복귀 표시 수정 ⑤ 안내 완료 수정 |
| `attendance.cleanup` | 매일 04:30 KST | 7일 넘게 남은 수집 이벤트, 기수 종료 + 90일 지난 발송 이력 삭제(T6). 영수증·수정 기록·일일 마커는 Redis TTL로 사라짐 |
- 웹훅은 **저장 후 즉시 200**(Slack 3초 제한). 처리는 tick이 한다.
- 시간 예산·순환(`last_cohort_id`)·락은 원본과 같게 둔다. 워커 상태(시작·완료 시각, 마지막 오류)는 Redis 해시 `attendance:worker`에 둔다.

### 2.5 멱등·동시성 (원본 규칙 유지)
- 결정적 해시 키를 PK·UNIQUE로 유지하고 `INSERT … ON CONFLICT DO NOTHING`: 이벤트 `sha256(generation:channel:ts:version:text|deleted)`, 발송 `sha256(cohort:delivery:[recovered:]stage:alertKey)`, 요약 `sha256(cohort:slack:daily_summary:date:part)`.
- 이벤트 영수증·수정 기록·일일 마커는 Redis `SET NX EX`(§3.1). 기수 처리는 `attendance_cohort_states` 행 `SELECT … FOR UPDATE`. 발송은 `SELECT … FOR UPDATE SKIP LOCKED`.
- 설정은 `revision` 낙관적 잠금(409). 발송 유효성은 `delivery_revision`(발송 조건이 바뀔 때만 +1)으로 따로 판정.
- `uncertain`은 자동 재발송하지 않는다. 운영진 확인 처리로만 `sent` 또는 `pending`(최대 3회).

---

## 3. 데이터 모델 (마이그레이션 43~, T14: 기존 스키마 최대 활용)

원본 Firestore의 문서·하위 컬렉션을 테이블로 1:1 옮기지 않는다. **기존 테이블과 기존 인프라(Redis·`audit_logs`·`public_holidays`)를 먼저 쓰고**, 새 테이블은 아래 5개만 둔다.

### 3.1 기존 테이블·인프라 재사용
| 필요한 것 | 쓰는 곳 | 비고 |
| --- | --- | --- |
| 기수·과정·담당 범위 | `cohorts`, `bootcamps`, `cohort_staffs`·`bootcamp_staffs` | 담당 범위 판정은 기존 권한 규칙 그대로 |
| **알림 담당 (조교·매니저)** | `cohort_staffs`(조교), `bootcamp_staffs` + `employees.position` = '운영 매니저'(매니저) | **저장하지 않고 조회 때 계산** (T4). 조교 = 그 기수의 기수 담당자, 매니저 = 그 기수 과정의 과정 담당자 중 직위 '운영 매니저'. 태그할 사람은 발송 직전에 다시 읽어서 담당 배정이 바뀌면 다음 발송부터 바로 반영한다. 직위 이름 '운영 매니저'는 상수 하나로 두고, 그 직위가 없거나 이름이 바뀌면 운영 경고로 알린다 |
| 감시 명단 | `students` (+ 칸 추가) | `zep_nickname`, `discord_user_id` NULL 허용, UNIQUE(cohort, 값) (T3). 명단 동기화가 덮어쓰지 않음 |
| 감시 제외 | `students.status`(수강 중이 아니면 자동 제외) + `students` 칸 추가 `attendance_paused_from`·`attendance_paused_until`·`attendance_pause_reason` (기간을 정한 일시 제외) | 원본 `monitoring{status: paused·withdrawn}`은 수강생당 하나였다. 하차(withdrawn)는 학사 수강 상태가 이미 갖고 있어 칸을 만들지 않는다 |
| 알림 담당의 Slack 태그 | `employees` (+ 칸 추가) | `slack_member_id` UNIQUE, NULL 허용 (T4) |
| Discord 서버 | `cohorts.discord_guild_id` | 그대로 (T10) |
| 공휴일 | `public_holidays` | 읽기만 (T7) |
| 설정 변경 이력·복원, 발송 확인 처리 기록, 닉네임 연결 출처(수동·자동·가져오기) | `audit_logs` | target_type `attendance_settings`(target_id = 기수, before/after 전체 스냅샷, action save·start·stop·status·restore·auto_zep_match, 시스템은 actor NULL)·`attendance_delivery`·`student`(ZEP 연결, before/after) (M25와 같은 방식) |
| 닉네임 변경 확인 후보 | `attendance_cohort_states.dashboard` | 원본처럼 엔진이 관측 닉네임으로 계산해 대시보드에 둔다. 확인하면 `students.zep_nickname`을 바꾸고 재생 |
| 처리 영수증(3일), 수정·삭제 기록(7일), 일일 고유 이벤트 마커(7일) | **Redis** (`SET NX EX`, 키 접두 `attendance:`) | 중복 방지·당일 재생용 단기 데이터라 DB에 두지 않는다. Redis를 잃으면 당일 재생으로 복구 |
| 워커 lease·상태(시작·완료 시각, 마지막 오류, 순환 위치) | **Redis** | 운영 경고가 읽는다 |

### 3.2 새 테이블 (5개)
| 테이블 | 내용 | 핵심 제약 |
| --- | --- | --- |
| `attendance_settings` | 기수 출결 설정 1행: `cohort_id`(PK, FK cohorts), `status`(DRAFT·RUNNING·PAUSED·COMPLETED·ARCHIVED), `monitoring_enabled`, `notify_slack`, `notify_discord`, `activated_at`, 채널 `zep_channel_ids`·`notice_channel_ids` text[], 시간표(`class_days` smallint[], `class_start`, `class_end`, `tracking_delay_minutes`, `lunch_start`, `lunch_end`, `camera_on_confirm_minutes`), 휴강일 `closed_days` date[] (T7), `ignored_zep_nicknames` text[], Discord(`discord_mode` OFF·DM·CHANNEL, `discord_channel_id`, `fallback_to_channel`, `cooldown_minutes`, `notify_absence`, `notify_camera_off`, `absence_message`, `camera_off_message`), `revision`, `delivery_revision`, `updated_at` | 원본도 기수 문서 하나에 담던 값이라 한 행에 둔다. 배열 길이(채널 종류별 5, 제외 닉네임 300)는 CHECK. **ZEP 채널은 한 기수만**: 저장 때 기수 행 잠금 안에서 배열 겹침(`&&`)을 검사(409), 웹훅 라우팅은 GIN 인덱스로 조회. 기본값은 원본(평일, 10:00~18:50, 점심 11:50~12:50, 확인 3분, 기준 20분 고정) |
| `attendance_inbox_events` | 처리 대기 이벤트: `event_key`(PK, 해시), `cohort_id`, `generation`, `channel_id`, `ts`, `text`, `is_notice`, `deleted`, `version`, `order_key`, `received_at` | 처리하면 지운다(영수증은 Redis). 남은 행은 7일 뒤 정리. 인덱스 (cohort, generation, order_key) |
| `attendance_cohort_states` | 기수 엔진 상태 1행: `cohort_id`(PK), `checkpoint`·`dashboard`·`pending_alerts`·`cooldowns`·`daily_counters`·`observed_names`·`unregistered_names`·`alert_audit`·`summary_snapshot` JSONB, `generation`, `log_version`, `processed_at`, `caught_up`, **이력 복구 진행 `history` JSONB**(mode·complete·channels·cursor·next_at·next_sync_at·next_notice_at·last_synced_at·error·notice_snapshots) | 원본의 state·history·events 문서를 한 행으로. 기수 처리 때 `FOR UPDATE` |
| `attendance_daily_reports` | 수업 종료 집계: (`cohort_id`, `date`) PK, `report` JSONB, `generation`, `revision`, `log_version`, `created_at` | 영구 (T6) |
| `attendance_deliveries` | 발송 큐 겸 이력: `id`(해시 PK), `cohort_id`, `kind`(ALERT·DAILY_SUMMARY), `channel`(SLACK·DISCORD), `delivery_revision`, `message` JSONB, `status`, `due_at`, `attempts`, `lease_until`, `sending_at`, `error`, `provider_message_id`, `provider_channel_id`, `message_url`, `transitions` JSONB(상태 이력 배열, 원본과 같음), `slack_confirmation`·`recovery_confirmation`·`guidance_completion`·`guidance_update` JSONB, `edit_lease_until`, `manual_retries`, `reviewed_by`, `reviewed_at`, `review_decision`, `created_at` | 인덱스 (status, due_at), (status, lease_until), (cohort, created_at desc), (cohort, status, created_at). 기수 종료 + 90일 뒤 삭제 (T6) |

- 원본에서 테이블로 만들지 않는 것: `routes`(→ 설정의 채널 배열 + GIN), `events/current`(→ 상태 행 `log_version`), `history/current`(→ 상태 행 `history`), `receipts`·`overrides`·`dailySources`(→ Redis), `changes`·`reviews`(→ `audit_logs`), `views/operations`(→ 매번 계산, 필요하면 Redis 캐시), `system/*`(→ 환경 변수·Redis·권한 표), 기수 `staff`·`managerEmails`(→ 담당 배정에서 계산), 수강생 `users[]`·`monitoring`(→ `students` 칸).
- `docs/database_schema_v2.dbml`에 같은 내용을 추가하고 `@dbml/core`로 검증한다.

### 3.3 새 테이블이 꼭 필요한 이유 (기존 테이블로 안 되는 까닭)
| 테이블 | 기존 테이블에 넣지 않는 이유 |
| --- | --- |
| `attendance_settings` | 기수당 출결 설정이 20여 칸이다. `cohorts`에 넣으면 학사 테이블이 출결 칸으로 커지고, 출결 저장의 `revision` 잠금·변경 이력 스냅샷이 학사 기수 수정과 섞인다. 멘토링도 같은 이유로 `cohort_mentoring_settings`를 따로 둔다 |
| `attendance_inbox_events` | Slack 웹훅은 3초 안에 응답해야 해서 받은 이벤트를 먼저 저장하고 1분 작업이 처리한다. 처리 결과(엔진 상태)와 **같은 DB 트랜잭션에서 지워야** 중복·누락 없이 처리되므로 Redis가 아닌 DB에 둔다. 처리 대기 동안만 행이 있다 |
| `attendance_cohort_states` | 엔진 체크포인트·대시보드를 **매분 덮어쓰는** 행이다. 설정 행과 합치면 운영진 설정 저장과 1분 작업이 같은 행을 잠그고, 변경 이력 스냅샷에 엔진 상태가 섞인다. 이력 복구 진행·로그 버전은 이 행의 칸으로 합쳤다 |
| `attendance_daily_reports` | 날짜별로 영구 보관하는 집계(T6)라 기수 행이나 상태 행에 쌓을 수 없다 |
| `attendance_deliveries` | Slack·Discord 발송 큐 겸 이력. 기존에는 발송 큐 테이블이 없고(메일·SMS는 즉시 발송), `pending → sending → sent·failed·uncertain` 상태 머신·lease·재시도·확인 처리를 건마다 잠그며 다뤄야 한다(`SKIP LOCKED`). 상태 이력은 원본처럼 이 행의 JSONB 배열로 둔다 |

---

## 4. 엔진 포팅 (T2)

`contexts/attendance/domain/engine/` — 프레임워크·DB에 의존하지 않는 순수 모듈.

| 원본 | Python 모듈 | 내용 |
| --- | --- | --- |
| `src/slackEvents.ts` `parseSlackZepMessage` | `zep_parser.py` | 한/영 입장·퇴장·카메라 ON/OFF, `[HH:MM]` 시각 |
| `src/attendanceNotices.ts` | `notice_parser.py` | `OO기 \| 이름 … 일자/기간 … 시간` 공지, 6분류 |
| `src/nameMatching.ts`, `src/zepMatching.ts` | `names.py` | `이름`·`이름/조` 동일 판정, 자동 연결 후보 |
| `src/calendar.ts`, `src/cloud/calendar.ts` | `calendar.py` | 수업 시간·점심·주말·공휴일(포트로 주입)·휴강일 |
| `src/monitor.ts` | `monitor.py` | 타이머(bankedMs·runSince·countedSince), 카메라 ON 확인, 첫 입실 전 미접속, 복귀, 조기 퇴실, 일일 지표 |
| `src/alertStages.ts`, `src/alertKeys.ts` | `stages.py` | 20/25/30분 단계, alertKey |
| `src/cloud/eligibility.ts`, `deliveryWindow.ts` | `eligibility.py` | 발송 직전 재검증, 점심 연기, 10분 대기 초과 |
| `src/cloud/dailySummary.ts`, `dailyCountGroups.ts` | `daily_report.py` | 수업 종료 집계와 Slack 요약 분할 |
| `src/slackAlert.ts`, `src/discordBot.ts` 문구 | `messages.py` | Slack 블록(3인칭·담당 태그·버튼), Discord 2인칭·치환, 대상 분리 |
| `src/cloud/core.ts` `runCohortBatch` | `batch.py` | 체크포인트 복원 → 공지 먼저 → ZEP 이벤트 재생 → 평가 → 발송 후보 |

- **골든 테스트**: 원본 `tests/` 중 클라우드·엔진 관련 파일(monitor·monitorDaily·monitorRestDays·countingStart·earlyDeparture·eventOrdering·sameMinuteOrder·historyReplay·replayAlertSuppression·morningEntryRecovery·nameMatching·zepMatching·schedule·attendanceCategory·attendanceNoticeAlerts·audienceSeparation·cloudCore·cloudStages·cloudEligibility·cloudInitialAbsence·cloudOutings·cloudRecovery·cloudReturnAlerts·cloudDailySummary·cloudConservativeTime·cloudCorrections·cloudMatchingSafety·cloudCalendar 등)의 시나리오와 기대값을 `tests/unit/attendance/`로 옮긴다. 로컬 전용(launcher·updates·settingsTransfer·UI) 테스트는 옮기지 않는다. 옮긴 목록과 옮기지 않은 이유를 구현 기록에 남긴다.
- 원본에서 '확인 필요'로 남은 조기 퇴실(18:40 기준) 세부 규칙은 포팅하면서 원본 코드 그대로 옮기고 테스트로 고정한다.
- 기준 시간은 원본처럼 20분 고정(설정 칸 없음).

---

## 5. PR 계획

순서는 T12(백엔드 전부 → 화면). 🔒는 외부 준비물이 필요한 PR(실제 확인은 준비 후, 테스트는 가짜 어댑터로).

### AT-1. 출결 모델·마이그레이션·권한 코드
- §3.2 새 테이블 5개 + Tortoise 모델(`contexts/attendance/infrastructure/models/`), 칸 추가 `students`(`zep_nickname`·`discord_user_id`·`attendance_paused_from`·`attendance_paused_until`·`attendance_pause_reason`)·`employees.slack_member_id`(각 컨텍스트 모델), 마이그레이션 43
- 명단 동기화(`save`·`save_many`)가 새 칸을 덮어쓰지 않는지 테스트
- 권한 카탈로그에 §2.2 8개 추가(area '출결 감시'), 개발 시드 직위 묶음: 조교는 현황·연결·발송 관리 + 설정 조회, 운영 매니저·러닝 코치·팀리드는 8개 전부(시드는 권한이 없는 직위에만 넣는다)
- DBML 갱신·검증
- 테스트: 제약(배열 길이·시간 범위·enum 값, 기수 안 닉네임·Discord ID 유일, 일시 제외 기간), 마이그레이션 왕복(upgrade → migrate 변경 없음 → downgrade → upgrade)

### AT-2. Slack·Discord 어댑터와 연결 상태 🔒
- `integrations/slack`(Web API, 서명 검증), `integrations/discord`(REST v10), console 드라이버, `core/config.py` 새 환경 변수
- `GET /admin/attendance/connection`: Slack `auth.test`(팀·봇 이름, 팀 ID 일치), Discord 봇 확인 — 토큰은 돌려주지 않음 (`attendance.settings.read`)
- `GET /admin/attendance/slack/channels`·`/slack/members`, `GET /admin/attendance/discord/guilds/{guild_id}/channels` (설정 화면 고르기용)
- 테스트: 서명 ±300초·위조, 429 재시도, console 드라이버, 운영 console 503

### AT-3. 출결 설정 API
- `GET/PUT /admin/cohorts/{id}/attendance/settings` — 시간표·Discord·문구·채널(ZEP·공지)·휴강일을 한 문서로(제외 닉네임은 같은 행이지만 AT-4 API에서 `roster.manage`로 고친다), `revision` 409. 처음 조회하면 기본값(DRAFT)으로 보여 주고 처음 저장할 때 행을 만든다
- 알림 담당 계산 함수(조교 = 기수 담당자, 매니저 = 과정 담당자 중 '운영 매니저')를 organization 컨텍스트의 조회 함수로 추가(기존 함수는 그대로, AT-1에서 옮김)
- 조회 응답에 **알림 담당(계산값, 읽기 전용)**: 조교·매니저 목록과 각자의 Slack ID 유무. 바꾸려면 조직 설정의 담당 배정·직원 Slack ID를 고친다(T4)
- 직원 수정 API(`PATCH /admin/employees/{id}`)와 직원 응답에 `slack_member_id` 추가(기존 필드·검증 그대로, T13)
- 감시 시작·중지 `POST …/attendance/start|stop` (`attendance.monitor.manage`), 운영 상태 `POST …/attendance/status`(DRAFT·COMPLETED·ARCHIVED, `settings.manage`)
- 설정 점검 `POST …/attendance/setup-check`(봇 채널 참여·Discord 채널 확인)
- 변경 이력 `GET …/attendance/changes`, 복원 `POST …/attendance/changes/{audit_id}/restore`(복원하면 감시·발송 꺼짐, 원본 규칙)
- `delivery_revision`은 발송 조건(채널·담당·Discord·시간표·휴강일)이 바뀔 때만 올림
- 테스트: 권한·담당 범위, 409, 이력 스냅샷·복원, ZEP 채널 중복 409

### AT-4. 수강생 연결 API
- `GET …/attendance/roster`: 기수 `students`(ZEP·Discord·일시 제외 칸 포함) + 연결 상태(연결됨·대기·닉네임 변경 확인 필요·감시 제외 — 수강 중 아님 또는 일시 제외 기간) + 엔진 상태의 변경 확인 후보
- `PUT …/attendance/roster/{student_id}`(ZEP 닉네임·Discord ID·일시 감시 제외 기간·사유 → `students` 칸, 연결 출처는 `audit_logs`), `POST …/roster/{student_id}/connection-review`(변경된 닉네임 확인)
- 제외 닉네임 `GET/PUT …/attendance/ignored-nicknames`
- 관측 닉네임 `GET …/attendance/nicknames`(오늘 ZEP 로그 닉네임·미등록, 상태 변경 없음)
- Discord 멤버 `GET …/attendance/discord/members`(기수 서버만), 시험 발송 `POST …/attendance/discord/test`
- 연결 변경은 `delivery_revision`·당일 재생을 일으킨다(원본 규칙)
- 테스트: 유일성, 수강 종료 자동 제외, 다른 기수 학생 404

### AT-5. 엔진 포팅 ① 파서·이름·달력
- §4의 `zep_parser`·`notice_parser`·`names`·`calendar`와 골든 테스트
- 공휴일 포트는 `public_holidays` 조회 함수로 구현(읽기 전용)

### AT-6. 엔진 포팅 ② 감시·단계·집계·문구
- §4의 `monitor`·`stages`·`eligibility`·`daily_report`·`messages`·`batch`와 골든 테스트

### AT-7. 수집: Slack 웹훅·이력 복구 🔒
- `POST /integrations/slack/events`: 서명·팀 ID 검증, `url_verification`, 메시지 정규화(일반·수정·삭제), 채널 → 기수 라우팅, 휴일·감시 꺼짐·`activated_at` 이전 제외, 중복 제외, 수정·삭제·과거 이벤트면 새 generation(당일 재생)
- 이력 복구 서비스(rebuild·sync, 공지 채널 10분 스냅샷, 429 지연)
- 테스트: 서명·중복·재생 시작, 가짜 Slack history

### AT-8. 처리 배치·tick
- `attendance.tick`(Redis 락·순환·시간 예산), 기수 배치(최대 100건, 공지 먼저), 상태 저장, 일일 카운터, 발송 후보 생성(75건 + 대기), Discord cooldown, ZEP 자동 연결(audit `auto_zep_match` + 재생), 닉네임 변경 확인 보류, 수업 종료 2분 뒤 집계·요약 후보
- 테스트: 파이프라인 끝까지(원본 `cloudPipelineE2E` 시나리오), 늦게 온 이벤트 재생, 같은 분 순서

### AT-9. 발송·상태 머신 🔒
- 만료 `sending` → `uncertain`, 대기 발송(Slack 채널별·Discord 직렬), 발송 직전 재검증(eligibility·점심 연기·10분 초과 취소·30분이면 20/25분 취소), Slack `chat.postMessage` + permalink, Discord DM(nonce) → 실패 시 채널, 429·5xx 처리, transitions 기록
- `GET …/attendance/deliveries?date=&status=&cursor=`(`delivery.read`), `POST …/attendance/deliveries/{id}/review`(delivered | not_delivered, 최대 3회, `delivery.manage`)
- 테스트: 상태 머신 전 경로, 중복 없음, 수동 재발송 한도

### AT-10. Slack 인터랙션: 안내 완료·복귀 표시 🔒
- `POST /integrations/slack/interactions`: `zep_guidance_complete` → 누른 사람이 그 기수 알림 담당인지 확인 → 완료 표시 예약
- tick에서 `chat.update`(버튼 제거 + 완료 줄, 복귀 정보 덧붙임), 편집 lease·최대 5회
- 테스트: 담당 아닌 사람 거부, 동시 수정 방지

### AT-11. 현황·집계·운영 경고 API와 정리 작업
- `GET …/attendance/status`: 대시보드(수강생별 상태·남은 시간·사유·연결 대기), 요약, 감시 중 여부·중지 사유 (`monitor.read`)
- `GET …/attendance/operations`: 원본 경고(3분 지연, 미처리 로그, 복구 오류, 발송 대기, 불확실·실패, 알림 누락 의심, 공휴일 데이터 없음 — 원본의 '달력 갱신'은 `public_holidays`에 내년 데이터가 없을 때로 바꿈)
- `GET …/attendance/daily-reports`(날짜 목록), `GET …/attendance/daily-reports/{date}`, CSV는 화면에서 만든다(필요하면 화면 PR 직전 보완)
- `attendance.cleanup`(T6 보관 기간)
- 테스트: 담당 범위, 경고 조건, 보관 기간 삭제

### AT-12. Firestore 가져오기 CLI와 전환 절차
- `python -m app.cli import-auto-monitor <export.json> [--dry-run] [--cohort-map map.json]`: 기수 이름 → 백오피스 기수 매핑(파일로 지정), 설정·채널·휴강일·Discord·문구·제외 닉네임, 수강생 이름 → `students` 매칭(동명이인·공백 이름 보고), ZEP·Discord 연결·일시 감시 제외(원본 '하차'는 학사 수강 상태와 다르면 보고만). 원본 담당자는 이메일 → 직원으로 매칭해 **Slack ID만** `employees`에 넣는다(알림 담당은 담당 배정에서 계산, T4 — 원본 담당자와 담당 배정이 다르면 보고). 결과 보고(넣음·건너뜀·못 맞춤). 감시·발송은 꺼진 상태(DRAFT)로 넣는다
- `docs/operations/`에 전환 절차: Firebase 감시·발송 끄기 → 가져오기 → 확인 → 백오피스 감시 시작(같은 대상에 동시 발송 금지), Slack 앱 Events·Interactivity URL 교체, 토큰 재발급 권장
- 테스트: 레거시 필드 정규화(`alertMentionIds`↔`assistantMentionIds`, `managerEmails`↔`staff`, 라우트 2형식), dry-run 무변경

---

## 6. 선행 준비물 (외부)
- [ ] Slack 앱(봇 토큰·Signing Secret·팀 ID), Events·Interactivity URL을 받을 공개 주소(개발은 터널)
- [ ] Discord 봇 토큰(T10 공유), SERVER MEMBERS INTENT, 기수 서버 초대
- [ ] Firestore 내보내기 JSON(T8)
- [ ] 전환 일정(기존 Firebase 중지 시점)

## 7. 리스크
- 엔진 포팅 차이 → 골든 테스트 + 전환 전 같은 날 로그로 원본·새 엔진 결과 비교(가능하면 기존 Firebase와 병행 계산, 발송은 한쪽만)
- 매분 상태 JSONB 덮어쓰기 비용 → 감시 중 기수만, 변경 없으면 쓰지 않음
- Slack 레이트 리밋 → 어댑터 간격·429 존중, 기수 순환
- 동명이인·이름 변경 → ZEP 닉네임은 수동 확인 우선, 자동 연결은 정확히 한 명일 때만(원본 규칙)
- 공개 웹훅 → 서명·팀 ID·타임스탬프 검증, 레이트 리밋
- 매니저 판별이 직위 이름 '운영 매니저'에 묶임(T4) → 상수 하나로 두고, 직위가 없거나 기수에 매니저·조교가 없거나 Slack ID가 빠지면 운영 경고·출결 설정에 표시

## 8. 진행 체크리스트
- [x] AT-1 출결 모델·마이그레이션·권한 코드 (#229, 구현 기록 backend/130)
- [x] AT-2 Slack·Discord 어댑터와 연결 상태 🔒 (#230, 구현 기록 backend/131, 실제 연결은 준비물 뒤)
- [ ] AT-3 출결 설정 API
- [ ] AT-4 수강생 연결 API
- [ ] AT-5 엔진 포팅 ① 파서·이름·달력
- [ ] AT-6 엔진 포팅 ② 감시·단계·집계·문구
- [ ] AT-7 수집: Slack 웹훅·이력 복구 🔒
- [ ] AT-8 처리 배치·tick
- [ ] AT-9 발송·상태 머신 🔒
- [ ] AT-10 Slack 인터랙션: 안내 완료·복귀 표시 🔒
- [ ] AT-11 현황·집계·운영 경고 API와 정리 작업
- [ ] AT-12 Firestore 가져오기 CLI와 전환 절차
