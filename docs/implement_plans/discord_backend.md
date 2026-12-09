# 디스코드 관리(oz_discord_admin 이전) 백엔드 상세 구현계획

> 상태: 계획 확정 (2026-12-02), 구현 전
> 결정: `docs/decisions.md` §2-3 **G1~G11** (다르면 decisions가 우선). **2026-12-03 변경: 봇 컨테이너 없이 백엔드 워커가 Discord REST로 실행한다(G2·G3)**
> 원본: `prev_tools/oz_discord_admin` — 어드민 백엔드 `apps/backend`, 봇 `apps/discord_bot`, 설계 `docs/implement_plan/backend/*`(특히 03 API, 04 봇 연동, 07 서버 템플릿, 08 메시지 템플릿, 13 서버 대상 작업, 14 대시보드), 스키마 `docs/backend_db_schema.dbml`
> 화면 계획: `docs/implement_plans/discord_frontend.md`

---

## 0. 범위

### 포함 (G1)
- 디스코드 서버: 봇이 들어간 서버 목록·상세, 연결(기수·수료생·취업지원)·해제, 봇 초대 링크, 봇 상태 점검
- 채널·카테고리·역할 조회·생성·수정·삭제·역할 순서, 역할별 채널 보기/보내기 권한
- 기수 서버 템플릿: 과정별·공통 템플릿, 구성 검증, 적용 미리보기, 적용(백엔드가 Discord REST로, 백그라운드)
- 메시지 템플릿(전체·과정·기수 범위), 메시지 변수, 치환 미리보기
- 봇 작업: 역할부여 자동화(기수 대상), 예약 메시지(단건 예약·즉시·스케줄링), 수료생 서버 역할부여(서버 대상), 대상 지정·on/off, 수동 실행·취소, 실행 이력·상태별 건수
- 정기 실행 스케줄러, 워커 실행(Discord REST, G2·G3) — 역할부여 자동화·예약 메시지·수료생 서버 역할부여의 실행 규칙을 백엔드로 옮김
- 디스코드 대시보드 3종(과정 운영 · 수료생·취업지원 · 서비스 운영)
- 데이터는 가져오기 CLI 없이 운영진이 화면에 직접 등록하고, 전환 절차만 문서로 둔다(G23, G7 변경)

### 제외
- **봇 앱 자체**(G2): 봇 컨테이너·Redis Stream 실행 요청·봇 전용 내부 API·봇 heartbeat·봇 재시작 재처리 약속을 만들지 않는다. 원본 봇 코드는 옮기지 않고 실행 규칙만 다시 짠다
- **봇에만 있던 기능 — 없앤다**(G2): OZ.NEXT 문의하기(FAQ)·집중 지원 신청·검토·과제 제출 View, 임베딩 안내 메시지 자동 게시, 버튼 응답 이벤트, 입장 시 대기자 역할(G11: 대기자 역할 자체를 없앰), 쓰이지 않는 HRD-Net·공공데이터 연동
- **실제 Discord 서버 설정 변경**(G11): OZ.NEXT 대기자 역할 삭제·채널 권한 정리는 운영진이 직접 한다
- 원본의 운영진·과정/기수·HRD 과정·직위 권한·운영진 가입 승인·운영진 관리(백오피스에 있음)
- 설계만 있던 기능(하차자 역할 제거·추방, AI 질의응답, 채용 공고·인사이트 자동화)
- 운영 배포 구성(배포는 최후순위) — 로컬 compose만

---

## 1. 기존 구현 보호·스키마 최소화 (G10)

1. 새 컨텍스트 **`app/contexts/discord/`** 에 담는다. 다른 컨텍스트는 application 공개 함수로만 읽고, 기존 동작·검증·응답 필드는 바꾸지 않는다.
2. 기존 테이블 변경은 칸 추가만: `cohorts.recruitment_start_date`(G5), `bootcamps.crm_base_id`·`employment_sheet_alias`(G6, `employment_sheet_alias`는 G24로 없앰). NULL 허용이라 기존 데이터·동작 영향 없음. 학사 API 응답·수정에 새 필드만 더한다. Airtable 동기화(A20·A21)는 새 칸을 덮어쓰지 않는다.
3. 기수 서버는 기존 `cohorts.discord_guild_id`를 쓴다(G4). 기존 학사 패널의 서버 ID 수정은 그대로 두고, 디스코드 › 서버 화면의 '기수에 연결'도 같은 칸을 바꾼다.
4. 원본 테이블을 1:1로 옮기지 않는다: 서버 대상 작업의 대상(원본 `guild_bot_tasks`, 작업 1 : 서버 1)은 작업 행의 칸으로, 기수·서버 실행 이력(원본 두 테이블)은 한 테이블로, 원본 `course_integration_settings`는 `bootcamps` 칸으로, 원본 `staffs`는 `users`·`employees`로 합친다.
5. 캐시·스케줄러 heartbeat·락은 Redis, 변경 감사는 `audit_logs`.
6. 권한은 카탈로그에 추가만, 시드는 없는 것만.
7. 매 PR에서 기존 테스트 전체가 고치지 않은 채 통과한다(권한 개수처럼 목록을 세는 테스트는 기대값만 갱신).

## 2. 공통 규약

### 2.1 API
- 운영진: `/api/v1/admin/discord/...` (백오피스 규칙: 소문자 오류 코드, `{items, total, limit, offset}`, 외부 ID 문자열 C4)
- 실행(G3): 실행 이력을 `PENDING`으로 만든 뒤 커밋 후 taskiq 작업 `discord.run_execution(execution_id)`를 보낸다. 워커가 `IN_PROGRESS`로 바꾸고 실행·진행 단계 기록 후 `COMPLETED`/`FAILED`(실패 사유 코드)로 끝낸다. 상태 전이는 조건부 UPDATE(취소와 시작이 겹쳐도 하나만). 봇 전용 내부 API·Redis Stream은 없다

### 2.2 권한표 (G9)
| 코드 | 범위 | 내용 |
| --- | --- | --- |
| `discord.guild.read` / `.manage` | 기수에 속함 | 서버 목록·상세·채널/역할·봇 점검 / 연결·해제·채널/역할 변경. 수료생·취업지원·미연결 서버는 데이터 범위 전체 직위만 |
| `discord.task.read` / `.manage` | 기수에 속함 | 봇 작업·대상·실행 이력 / 작업 등록·수정·삭제·대상 on/off·수동 실행·취소. 역할부여 작업 정의·서버 대상 작업은 전체 범위만 |
| `discord.message_template.read` / `.manage` | 기수에 속함 | 템플릿·변수·미리보기 / 추가·수정·삭제. 전체 템플릿 쓰기는 전체 범위만 |
| `discord.guild_template.read` / `.manage` | 기수에 속함 | 서버 템플릿·적용 이력 / 템플릿 추가·수정·삭제·적용. 공통 템플릿 쓰기는 전체 범위만 |
- 위험 권한(관리자·서버 관리·역할 관리·채널 관리·추방·차단·웹훅 관리) 변경, 서비스 운영 대시보드 = **최고 관리자만**.
- 카탈로그 area '디스코드'. 개발 시드 직위 묶음은 DB-1에서 정한다(묻고 결정).

### 2.3 외부 연동
- Discord REST: AT-2의 `integrations/discord/client.py`를 확장한다 — 관리 화면용(채널·역할 CRUD, 서버 상세 `with_counts`, 봇 역할, 애플리케이션 ID, `X-Audit-Log-Reason`)과 실행용(멤버 목록 페이지, 멤버 역할 부여·해제, DM 채널 열기·발송, 채널 생성, 메시지 발송 `allowed_mentions`, 채널 메시지 조회). 토큰은 같은 `DISCORD_BOT_TOKEN`(T10), 드라이버 `DISCORD_DRIVER`. 라우트별 rate limit 버킷·429 대기를 지킨다.
- 실행용 외부 연동: Airtable(기존 `integrations/airtable`, CRM Base 조회·'디코' 체크 업데이트). 과정-기수·수료생 명단은 우리 `students`(G21·G22)라 KDT 시트·Google Sheets는 읽지 않는다.
- 캐시(Redis): 서버 목록·상세 5분, 채널·역할 60초, 변경 성공·연결 변경 때 지움, `refresh=true`.
- 권한 비트·채널 종류 표는 원본 `discord_permissions.py`를 옮긴다.

### 2.4 백그라운드 작업 (taskiq)
| 작업 | 주기 | 내용 (원본 `app/scheduler`) |
| --- | --- | --- |
| `discord.schedule` | 1분, Redis 락 | 정기 실행 생성(최근 30분 안의 예정 시각, cron Asia/Seoul·1회), 역할부여 단계·10시 닉네임 안내, 메시지 본문 치환, 실행 작업 보내기, 자동 꺼짐, **멈춘 실행 다시 보내기**(진행 중인데 `progress.updated_at`(없으면 `started_at`)이 몇 분째 그대로면 시도 2 미만은 `attempt` + 1 후 다시 보내고, 2번째도 멈추면 `FAILED BOT_RESTARTED` — G3, 기준 시간은 DB-8에서 정함), `IN_PROGRESS` 30분 → `FAILED TIMEOUT_NO_REPORT`, `PENDING` 60분 → `FAILED EXPIRED_UNCLAIMED`, 서버 템플릿 적용 10분 넘음 → `FAILED`, heartbeat(`scheduler:heartbeat`) |
| `discord.run_execution` | 요청 시 | 실행 1건(역할부여·예약 메시지·수료생 서버 역할부여)을 Discord REST로 실행. 실행 중 `progress.updated_at`을 갱신하고 단계별 체크포인트(Redis)를 남긴다. 전달은 기존 `ListQueueBroker`(G3) |
| `discord.cleanup` | 매일 04:40 KST | 끝난 실행 이력 180일 지난 것 삭제 |
| `discord.apply_guild_template` | 요청 시 | 서버 템플릿 적용(원본 `BackgroundTasks` → taskiq) |

## 3. 데이터 모델 (마이그레이션 44~)

### 3.1 기존 테이블 칸 추가
| 테이블 | 칸 | 비고 |
| --- | --- | --- |
| `cohorts` | `recruitment_start_date` date NULL | G5. 역할부여 단계·기수 단계·대시보드 일정 |
| `bootcamps` | `crm_base_id` varchar NULL (`employment_sheet_alias`는 G24로 없앰, 마이그레이션 46) | G6·G24 |

### 3.2 새 테이블
| 테이블 | 내용 | 비고 |
| --- | --- | --- |
| `discord_guilds` | 수료생·취업지원 서버 연결: `id`, `discord_guild_id`(UNIQUE), `guild_type`(ALUMNI, 수료생·취업지원 한 종류 G25), `created_at` | 기수 서버는 `cohorts.discord_guild_id`(G4). 같은 서버 ID가 기수 서버로 연결돼 있으면 409 |
| `discord_bot_tasks` | 작업 정의(원본 `bot_tasks`): `id` bigint(원본과 같은 정수 ID, 가져오기 때 유지), `name`, `description`, `task_type`(ROLE_AUTOMATION·RESERVATION_MESSAGE), `target_type`(COHORT·ALUMNI, G25), `schedule_type`(CRON·ONCE), `cron_expression`, `once_scheduled_at`, `result_channel_name`, 메시지 칸(`message_body`, `target_channel_name`, `template_id`, `template_bootcamp_id`, `template_cohort_id`, `message_variables`, `message_values`, `send_stages`, `send_until`, `send_immediately`), `is_active`, **서버 대상 칸**(`guild_id` → `discord_guilds`, `guild_target_active`, `guild_target_channel_id`, `guild_result_disabled`), 시각 | 원본 CHECK(`check_schedule_type`·`check_message_source`·`check_task_template_scope`·`check_task_target_type`) + 서버 대상이면 `guild_id` 필수 |
| `discord_task_targets` | 기수 대상(원본 `cohort_bot_tasks`): `bot_task_id`, `cohort_id`, `is_active`, `message_values`, `target_channel_id`, `result_disabled` | UNIQUE(task, cohort) |
| `discord_bot_executions` | 실행 이력(원본 기수·서버 실행 두 테이블을 하나로): `id` uuid, `bot_task_id`, `target_id`(기수 대상, NULL이면 서버 대상), `cohort_id`, `execution_by`(AUTO·USER), `executed_by`(users, SET NULL), `status`(PENDING·IN_PROGRESS·COMPLETED·FAILED·CANCELED), `scheduled_at`, `dry_run`, `notify_nickname`, `message_body`, `result` jsonb, `error_message`, `failure_reason`, `attempt`, `progress` jsonb, `started_at`, `finished_at`, `created_at` | 부분 UNIQUE(target_id, scheduled_at)·(bot_task_id, scheduled_at WHERE target_id IS NULL) — 같은 실행 중복 생성 방지. 인덱스 (status, created_at), (cohort_id, created_at) |
| `discord_message_templates` | `bootcamp_id`·`cohort_id`(둘 다 NULL = 전체, 하나만), `name`, `description`, `category`, `body`(2000자), `variables` jsonb | 범위별 이름 UNIQUE(전체는 부분 UNIQUE) |
| `discord_guild_templates` | `bootcamp_id`(NULL = 공통), `name`, `description`, `content` jsonb | 과정 안·공통끼리 이름 UNIQUE |
| `discord_guild_template_applications` | `template_id`(SET NULL), `template_name`, `cohort_id`, `guild_id`, `inputs`, `plan`, `result`, `status`, `applied_by`, 시각 | 기수 삭제 시 함께 |

- Redis: `scheduler:heartbeat`, 실행 체크포인트, 디스코드 캐시(`oz:discord:…`), 스케줄러 락.
- `docs/database_schema_v2.dbml`에 반영·검증.

## 4. PR 계획

순서: 백엔드 DB-1~DB-12 → 화면(필요한 보완 API는 화면 PR 앞에, F15·T12와 같음). 🔒 = 외부 준비물(Discord 봇 토큰·테스트 서버) 필요, 테스트는 respx.

### DB-1. 디스코드 모델·마이그레이션·권한 코드
- §3 칸 추가·새 테이블·CHECK·부분 UNIQUE, 모델(`contexts/discord/infrastructure/models/`), import-linter 계약, 권한 8개(area '디스코드'), DBML
- 테스트: DB 제약, Airtable 동기화가 새 칸을 덮어쓰지 않음, 마이그레이션 왕복

### DB-2. 학사 응답·수정에 새 칸
- 기수 응답·수정(`recruitment_start_date`, 모집 시작일 ≤ 개강일), 과정 응답·수정(`crm_base_id`, `employment_sheet_alias`) — 기존 필드·검증 그대로
- 테스트: 기존 학사 API 테스트 그대로 통과 + 새 칸

### DB-3. Discord REST 확장과 서버 API 🔒
- 클라이언트: 서버 상세(`with_counts`), 채널·역할 조회, 봇 멤버 역할, 애플리케이션 ID, 감사 로그 사유, 403/404/400 변환, 캐시
- `GET /admin/discord/guilds`(필터 linked·guild_type·refresh, 권한별로 거름), `GET …/guilds/bot-invite`, `GET …/guilds/{guild_id}`, `POST/DELETE …/guilds/{guild_id}/connection`(기수 연결은 `cohorts.discord_guild_id`, 수료생·취업지원은 `discord_guilds`, 작업이 있으면 해제 409), `GET …/guilds/{guild_id}/bot-health`
- 테스트: 권한·범위(기수 서버 담당 범위, 수료생 서버는 전체 범위만), 캐시 무효화, 오류 변환

### DB-4. 채널·카테고리·역할 관리 🔒
- 채널 트리·생성·수정(역할별 보기/보내기 덮어쓰기, 다른 비트 유지)·삭제(이름 확인), 역할 목록(`manageable`)·생성·수정·삭제(이름 확인, @everyone·연동 역할 불가)·순서, 위험 권한은 최고 관리자만
- 테스트: 권한 비트 보존, 위험 권한 403, 확인 이름 불일치

### DB-5. 메시지 템플릿·변수·미리보기 (G12·G13, PR 두 개)
- **DB-5a 직원 디스코드 ID**(G13): `employees.discord_user_id`(UNIQUE, NULL 허용) 칸·마이그레이션·DBML, 직원 수정 API·응답. 테스트: 형식·중복 409·비우기·다른 수정이 칸을 바꾸지 않음
- **DB-5b 변수 엔진·템플릿**(G12): 범위(전체·과정·기수) 템플릿 CRUD, 한글 이름 변수 `{기수}` 파서(형식·계산·D-day·역할·채널 멘션·`{{`·`}}`), 시스템 변수(담당자 태그 포함), 사용자 변수 유형(텍스트·링크·날짜·숫자·선택지, 20개, 작업 공통·대상 기수별), 본문 검증(문법·없는 변수·2000자), `GET …/message-variables`, `POST …/message-previews`(치환 결과·값 없는 변수·글자 수·멘션 목록). 템플릿을 쓰는 과정·기수 삭제는 409 `in_use`(RESTRICT)
- 테스트: 원본 변수 치환 테스트를 새 문법으로 옮겨 골든으로, 형식·계산 경계(개강 전·종강일·종강 후), 멘션 토큰, 사용자 변수 유형 검사

### DB-6. 봇 작업 정의·대상 (G14, PR 두 개)
- **DB-6a**: 기수 단계(G5·G14: 준비·모집/베이스캠프·진행 중·종료)와 역할부여 단계 함수, 대상 상태(WAITING·IN_PROGRESS·ENDED)·`next_send_at`·다음 실행 5개(`croniter`), 기수 대상 작업(역할부여·메시지) CRUD, 템플릿 복사(G12 형식)·템플릿 범위 밖 대상 409, 작업 공통·대상 기수별 값 검사, 대상 기수 추가·on/off·값·채널·해제, 기수별 작업 목록, 대기·진행 중 실행이 있으면 삭제 409
- **DB-6b**: 서버 대상 작업(수료생 서버 역할부여, 작업 행의 `guild_*` 칸) 등록·대상 서버 켜기/끄기·결과 채널, 취업지원 서버는 보류(422) → G25로 수료생·취업지원 한 종류
- 즉시 발송은 DB-7(G14)
- 테스트: 원본 조합 검증·상태 계산 테스트를 옮겨서

### DB-7. 실행 틀·실행 이력·예약 메시지 실행 🔒 (G15, PR 두 개)
- **DB-7a**: 실행 이력 목록(작업 종류·대상 종류·작업·기수·상태·실패 사유·분류·실행 주체·생성일)·상태별 건수·상세(목록은 역할부여 실패 멤버 목록 뺌)·취소(대기만), 수동 실행 요청(기수 대상·서버 대상, `dry_run`·`notify_nickname`은 역할부여만, 대기·진행 중이면 409, 실행기가 있는 작업 종류만), 커밋 후 `discord.run_execution` 보내기(실패하면 `FAILED QUEUE_PUBLISH_FAILED`), 메시지 본문 치환 저장(보낼 수 없으면 422)
- **DB-7b**: 워커 실행 틀(조건부 상태 전이, 정기 실행 30분 만료, 진행 단계 `progress.updated_at`, Redis 체크포인트로 끝난 단계 건너뛰기, 실패 사유 코드 매핑, **역할부여 실행은 전체 1건씩 Redis 잠금**·그 밖은 동시, G15), **예약 메시지 실행기**(원본 봇 `reservation_message.py` 규칙: 직접 고른 채널 또는 이름으로 찾기·없으면 만들기·같은 이름 여럿이면 실패, `<@&role:이름>`·`<#channel:이름>` → ID(G12 `resolve_mentions`), `allowed_mentions`는 그 역할·담당자 사용자만, 재처리 때 채널 기록으로 이미 보냈는지 확인), 메시지 작업 **즉시 발송**(G14)
- 테스트: 원본 봇 테스트(예약 메시지·체크포인트·소비자)를 옮겨서, 상태 전이·경쟁, respx로 Discord

### DB-8. 정기 실행 스케줄러
- §2.4 `discord.schedule`·`discord.cleanup`, 자동 꺼짐, heartbeat, **멈춘 실행 다시 보내기(G3)**, 원본 스케줄러 테스트를 옮겨서

### DB-9. 기수 서버 템플릿 🔒 (G18, PR 세 개)
- 원본 07 문서 규칙, 변수는 한글 이름 `{기수}`(G18)
- **DB-9a**: 템플릿 CRUD(과정·공통, 이름 범위 고유, 적용한 기수 수), 구성 검증(변수·반복 기준·반복 경로·권한 대상 역할·개수), 위험 권한은 최고 관리자만, 기수에 쓸 수 있는 템플릿
- **DB-9b**: 적용 미리보기(입력 검사, 반복 펼치기, 변수 치환, 서버의 역할·카테고리·채널과 맞춰 CREATE·UPDATE·UNCHANGED·CONFLICT·SKIP, 역할 순서·@everyone, 한도)
- **DB-9c**: 적용(202, taskiq 작업, 같은 서버 진행 중이면 409, 항목별 결과·진행, 비공개 채널의 봇 권한 자동 추가), 적용 이력·상세, 멈춘 적용 10분 정리(스케줄러)
- 테스트: 원본 계획·적용 테스트를 옮겨서

### DB-10. 디스코드 대시보드 API
- 과정 운영(`summary`·역할부여 현황 전체/과정/기수·`upcoming`), 수료생·취업지원(`alumni/summary`·`status`·`role-change-stats`), 서비스 운영(`service/status`·`execution-stats`·`errors`, 최고 관리자만) — 섹션별 권한, 없으면 null
- 원본의 '가입 승인 대기' 섹션은 백오피스 운영진 홈에 있으므로 뺀다
- PR은 탭별 셋(G19): **DB-10a** 과정 운영 → **DB-10b** 수료생·취업지원 → **DB-10c** 서비스 운영. 새 권한 없이 기존 권한으로 섹션별, 원본의 봇 상태 칸은 뺀다
- 서비스 운영 탭은 봇·Stream 대기열 대신 **워커 대기열(대기 수 + 가장 오래된 대기 실행)·DB**만 보여 준다(G20: 봇·스케줄러·Discord 연결 상태 칸 없음). 수료생 현황의 '대기' 인원은 G11 기준(상태 역할 없는 멤버)

- **DB-10d** 과정별 대시보드(G41): `GET /admin/discord/dashboard/bootcamps/{id}?days=` 요약·기수별 현황 행·예약 메시지 성공·실패(합계·날짜별·작업별)
- **DB-10e** 과정 대시보드 다시 설계(G42): 같은 주소(`days` 없앰) 응답을 종료 전 기수 기준 요약(봇 등록 현황·오늘 작업·확인 필요)·확인할 문제·오늘 실행·14일 추이·기수별 현황(서버·명단·마지막 역할부여·마지막 적용)으로 교체, `upcoming`에 `bootcamp_id`·`cohort_id` 필터. 기수 대시보드는 기존 API
- **DB-10f** 대시보드 API 삭제(G43): 화면을 없애면서(F166) DB-10a~e의 API·서비스·집계 코드를 지운다

### DB-11. 역할부여 실행기 (기수·수료생 서버) 🔒
PR 둘(G21): **DB-11a** 기수 서버 → **DB-11b** 수료생 서버.
- **역할부여 자동화**(원본 봇 `role_automation/` 규칙): 멤버 목록(제외 역할·닉네임 키워드), 닉네임 규칙 `과정코드_기수_이름`, 베이스캠프 = CRM Base 최종선발 / 과정-기수 = 우리 `students`(G21, 제외 상태·이동·삭제 행 제외) 대조, 기수 역할·캠프원·별명 수정 요청 역할 만들기·부여, Airtable '디코' 체크, 10시 닉네임 안내 DM, 결과 채널 기록(직접 고른 채널 / 이름으로 찾고 없으면 만들기), dry run, 실패 멤버 이유별 결과
- **수료생 서버 역할부여**(원본 `alumni_role_automation.py` 규칙): 우리 `students`의 수료 계열 등록(G22, 조기취업 제외) → 닉네임 → 수료생·과정 수료생·집중반/도약반(기수 종료일 + 6개월) 부여, 예전 과정·기수 역할 떼기, 역할별·과정별 인원 보고. **대기자 역할은 붙이거나 떼지 않고**(G11) '대기' 인원은 상태 역할 없는 멤버로 센다
- 설정: Airtable 토큰은 기존 `AIRTABLE_TOKEN`에 CRM Base 쓰기 범위 추가(G21) — `.env.example`·`external_setup.md`
- 테스트: 원본 봇 테스트(역할부여·수료생)를 옮겨 같은 결과, Discord·Airtable은 가짜·respx
- 확인: 테스트 서버에서 역할부여 dry run·실제 1건

### DB-12. 전환 절차 (가져오기 CLI 없앰, G23)
- 원본 DB 가져오기 CLI는 만들지 않는다. 서버 연결·모집 시작일·과정 연동 값·봇 작업·메시지 템플릿·서버 템플릿·직원 디스코드 ID는 운영진이 백오피스 화면에 직접 등록하고, 실행 이력·적용 이력은 원본 DB 백업으로만 남긴다
- `docs/operations/discord_cutover.md`: 준비(같은 봇 토큰·Airtable 범위·원본 DB 백업) → 운영진 등록(작업은 끈 상태로) → dry run·미리보기 확인 → 원본 스케줄러·봇 중지 → 30분 기다린 뒤 작업 켜기 → 원본 종료, 변수 문법 대응표(`${key}` → `{이름}`)
- 화면(FD-0~FD-7) 배포 후 진행

## 5. 선행 준비물
- [ ] 개발용 Discord 테스트 서버와 개발용 봇 계정(SERVER MEMBERS INTENT 켜기, 메시지 발송 전 게이트웨이에 한 번 접속 — G2), 운영 봇 토큰과 섞지 않기
- [ ] 실행기가 쓰는 Airtable CRM Base 읽기·쓰기 범위 (`AIRTABLE_TOKEN`, G21). 취업운영시트·Sheets는 쓰지 않음(G22)

## 6. 리스크
- 실행 규칙을 다시 짜며 생기는 차이 → 원본 봇 테스트를 옮겨 같은 결과 확인, 테스트 서버에서 dry run으로 원본과 비교
- 같은 봇 토큰을 원본 봇·새 워커가 동시에 쓰면 두 번 실행 → 전환 절차로 한쪽만
- Discord 한도(전역 초당 50, 라우트별 버킷) → 실행기는 순차·라우트 버킷 대기, 워커 동시 실행 수 제한
- 큰 서버(OZ.NEXT)의 멤버 목록·역할 변경이 오래 걸림 → 진행 단계·체크포인트, 30분 타임아웃
- 기수 단계 축소(G5)로 원본 '베이스캠프' 단계 메시지가 '모집/베이스캠프'로 합쳐짐 → 운영진이 작업을 등록할 때 '모집/베이스캠프'로 고른다(전환 절차)

## 7. 진행 체크리스트
- [x] DB-1 디스코드 모델·마이그레이션·권한 코드 (#233, 구현 기록 backend/132)
- [x] DB-2 학사 응답·수정에 새 칸 (#234, 구현 기록 backend/133)
- [x] DB-3 Discord REST 확장과 서버 API 🔒 (#237, 구현 기록 backend/134)
- [x] DB-4 채널·카테고리·역할 관리 🔒 (#238, 구현 기록 backend/135)
- [x] DB-5a 직원 디스코드 ID (#239, 구현 기록 backend/136)
- [x] DB-5b 메시지 변수 엔진·템플릿·변수 목록·미리보기 (#240, 구현 기록 backend/137)
- [x] DB-6a 기수 대상 봇 작업 정의·대상 (#241, 구현 기록 backend/138)
- [x] DB-6b 서버 대상 봇 작업 (#242, 구현 기록 backend/139)
- [x] DB-7a 실행 이력·수동 실행 요청 (#243, 구현 기록 backend/140)
- [x] DB-7b 워커 실행 틀·예약 메시지 실행기·즉시 발송 🔒 (#244, 구현 기록 backend/141)
- [x] DB-8 정기 실행 스케줄러 (#245, 구현 기록 backend/142)
- [x] DB-9a 서버 템플릿 CRUD·구성 검증 (#246, 구현 기록 backend/143)
- [x] DB-9b 서버 템플릿 적용 미리보기 (#247, 구현 기록 backend/144)
- [x] DB-9c 서버 템플릿 적용·이력 🔒 (#248, 구현 기록 backend/145)
- [x] DB-9e 서버 템플릿 구성 형식 개편 (#279, 구현 기록 backend/160)
- [x] DB-9f 서버 템플릿 적용 구성 조정 (G32·G33: 미리보기·적용 요청의 선택 칸 `content`(구성 전체, 템플릿 저장과 같은 검증·위험 권한 규칙), 이력에 쓴 구성 `content`·`adjusted`, 마이그레이션 49 — 시작 ~ 끝·값 목록 입력은 DB-9e에서)
- [x] DB-9g 서버 템플릿 펼쳐 보기 (G34: `POST /admin/discord/guild-template-expansions` 저장 전 구성 + 예시 기수·입력 → 펼친 역할·카테고리·채널, 조회 권한, 저장·Discord 호출 없음)
- [x] DB-9h 서버 템플릿 구성 조정 없앰 (#286, 구현 기록 backend/164, G35: DB-9f 되돌림 — 요청 `content`·이력 `content`·`adjusted` 제거, 마이그레이션 50)
- [x] DB-9i 서버 템플릿 유형·그룹형 구성 (#290, 구현 기록 backend/165, G36: `kind` BASIC·LEVEL·PROJECT·STUDY·GROUP, 그룹형 `group`(앞말·예시 그룹·그룹 역할·역할 구분)·`per_group`, 권한 `@group`·`@group:<구분>`, 적용 입력 `groups`, 마이그레이션 51)
- [x] DB-9j 그룹 역할 이름 템플릿 (#293, 구현 기록 backend/166, G37: `prefix` 대신 `group.role_name`·`role_kinds[].role_name`, 그룹 변수 필수, 마이그레이션 52 개발 DB 그룹형 템플릿 삭제)
- [x] DB-9k 그룹별 역할 설정 (#297, G38: `group.overrides`, 적용 요청 `group_overrides`, 구현 기록 backend/167)
- [x] DB-9l 그룹형 템플릿 공통 역할·@everyone 권한 없음 (#299, G39, 마이그레이션 53, 구현 기록 backend/168)
- [x] DB-9m 그룹별 역할 설정 폐기 (#302, G40: `group.overrides`·적용 요청 `group_overrides` 제거, 마이그레이션 54, 화면 FD-6i와 한 PR, 구현 기록 backend/169)
- [x] DB-10a 대시보드 과정 운영 (#249, 구현 기록 backend/146)
- [x] DB-10b 대시보드 수료생·취업지원 (#250, 구현 기록 backend/147)
- [x] DB-10c 대시보드 서비스 운영 (#251, 구현 기록 backend/148)
- [x] DB-10d 과정별 대시보드 API (#306, 구현 기록 backend/170, G41)
- [x] DB-10e 과정 대시보드 다시 설계 (#308, 구현 기록 backend/171, G42)
- [x] DB-10f 대시보드 API 삭제 (#310, 구현 기록 backend/172, G43)
- [x] DB-11a 기수 서버 역할부여 실행기 (#252, 구현 기록 backend/149)
- [x] DB-11b 수료생 서버 역할부여 실행기 (#253, 구현 기록 backend/150)
- [x] DB-12 전환 절차 문서 (가져오기 CLI 없앰, G23) (#254, 구현 기록 backend/151)
