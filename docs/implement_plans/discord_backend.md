# 디스코드 관리(oz_discord_admin 이전) 백엔드 상세 구현계획

> 상태: 계획 확정 (2026-12-02), 구현 전
> 결정: `docs/decisions.md` §2-3 **G1~G10** (다르면 decisions가 우선)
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
- 정기 실행 스케줄러, 봇 연동(Redis Stream + 내부 API, G3), 봇 heartbeat
- 디스코드 대시보드 3종(과정 운영 · 수료생·취업지원 · 서비스 운영)
- 봇 앱 이전(`apps/discord_bot`, G2), 원본 DB 가져오기 CLI(G7)

### 제외
- **봇에만 있던 기능 — 옮기지 않고 없앤다**(G2): OZ.NEXT 문의하기(FAQ)·집중 지원 신청·검토·과제 제출 View(`views/oz_next/*`), 임베딩 안내 메시지 자동 게시와 persistent View 등록(`events/embed_messages.py`, `on_ready`의 해당 부분), 버튼 응답 이벤트(`events/on_interaction.py`), 입장 시 대기자 역할(`events/member_join.py`), 쓰이지 않는 HRD-Net·공공데이터 연동(`integrations/hrd_net`·`integrations/public_data`)과 그 환경 변수(`HRD_NET_*`, `PUBLIC_DATA_API_KEY`, `OZ_NEXT_GUILD_ID`·`OZ_NEXT_AIRTABLE_BASE_ID`)
- 원본의 운영진·과정/기수·HRD 과정·직위 권한·운영진 가입 승인·운영진 관리(백오피스에 있음)
- 설계만 있던 기능(하차자 역할 제거·추방, AI 질의응답, 채용 공고·인사이트 자동화)
- 운영 배포 구성(배포는 최후순위) — 로컬 compose만

---

## 1. 기존 구현 보호·스키마 최소화 (G10)

1. 새 컨텍스트 **`app/contexts/discord/`** 에 담는다. 다른 컨텍스트는 application 공개 함수로만 읽고, 기존 동작·검증·응답 필드는 바꾸지 않는다.
2. 기존 테이블 변경은 칸 추가만: `cohorts.recruitment_start_date`(G5), `bootcamps.crm_base_id`·`employment_sheet_alias`(G6). NULL 허용이라 기존 데이터·동작 영향 없음. 학사 API 응답·수정에 새 필드만 더한다. Airtable 동기화(A20·A21)는 새 칸을 덮어쓰지 않는다.
3. 기수 서버는 기존 `cohorts.discord_guild_id`를 쓴다(G4). 기존 학사 패널의 서버 ID 수정은 그대로 두고, 디스코드 › 서버 화면의 '기수에 연결'도 같은 칸을 바꾼다.
4. 원본 테이블을 1:1로 옮기지 않는다: 서버 대상 작업의 대상(원본 `guild_bot_tasks`, 작업 1 : 서버 1)은 작업 행의 칸으로, 기수·서버 실행 이력(원본 두 테이블)은 한 테이블로, 원본 `course_integration_settings`는 `bootcamps` 칸으로, 원본 `staffs`는 `users`·`employees`로 합친다.
5. 캐시·heartbeat·스케줄러 락은 Redis, 변경 감사는 `audit_logs`.
6. 권한은 카탈로그에 추가만, 시드는 없는 것만.
7. 매 PR에서 기존 테스트 전체가 고치지 않은 채 통과한다(권한 개수처럼 목록을 세는 테스트는 기대값만 갱신).

## 2. 공통 규약

### 2.1 API
- 운영진: `/api/v1/admin/discord/...` (백오피스 규칙: 소문자 오류 코드, `{items, total, limit, offset}`, 외부 ID 문자열 C4)
- 봇 전용: `/internal/v1/...` — **원본 계약 그대로**(G3): 경로·필드·상태 전이·오류 코드(대문자)·실패 사유 코드. 인증 `Authorization: Bearer <INTERNAL_API_TOKEN>`. `/internal`은 운영 프록시에서 외부 노출을 막는다(배포 때)
- 실행 요청: Redis Stream `bot:executions`(`MAXLEN ~ 10000`, 필드 `execution_id`, 서버 대상은 `target GUILD`), consumer group `discord-bot`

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
- Discord REST: AT-2의 `integrations/discord/client.py`를 확장한다(채널·역할 CRUD, 서버 상세 `with_counts`, 봇 역할, 애플리케이션 ID, `X-Audit-Log-Reason`). 토큰은 같은 `DISCORD_BOT_TOKEN`(T10), 드라이버 `DISCORD_DRIVER`.
- 캐시(Redis): 서버 목록·상세 5분, 채널·역할 60초, 변경 성공·연결 변경 때 지움, `refresh=true`.
- 권한 비트·채널 종류 표는 원본 `discord_permissions.py`를 옮긴다.

### 2.4 백그라운드 작업 (taskiq)
| 작업 | 주기 | 내용 (원본 `app/scheduler`) |
| --- | --- | --- |
| `discord.schedule` | 1분, Redis 락 | 정기 실행 생성(최근 30분 안의 예정 시각, cron Asia/Seoul·1회), 역할부여 단계·10시 닉네임 안내, 메시지 본문 치환·발행, 자동 꺼짐, `IN_PROGRESS` 30분 → `FAILED TIMEOUT_NO_REPORT`, `PENDING` 60분 → `FAILED EXPIRED_UNCLAIMED`, 서버 템플릿 적용 10분 넘음 → `FAILED`, heartbeat(`scheduler:heartbeat`) |
| `discord.cleanup` | 매일 04:40 KST | 끝난 실행 이력 180일 지난 것 삭제 |
| `discord.apply_guild_template` | 요청 시 | 서버 템플릿 적용(원본 `BackgroundTasks` → taskiq) |

## 3. 데이터 모델 (마이그레이션 44~)

### 3.1 기존 테이블 칸 추가
| 테이블 | 칸 | 비고 |
| --- | --- | --- |
| `cohorts` | `recruitment_start_date` date NULL | G5. 역할부여 단계·기수 단계·대시보드 일정 |
| `bootcamps` | `crm_base_id` varchar NULL, `employment_sheet_alias` varchar NULL UNIQUE | G6 |

### 3.2 새 테이블
| 테이블 | 내용 | 비고 |
| --- | --- | --- |
| `discord_guilds` | 수료생·취업지원 서버 연결: `id`, `discord_guild_id`(UNIQUE), `guild_type`(ALUMNI·INTERNSHIP), `created_at` | 기수 서버는 `cohorts.discord_guild_id`(G4). 같은 서버 ID가 기수 서버로 연결돼 있으면 409 |
| `discord_bot_tasks` | 작업 정의(원본 `bot_tasks`): `id` bigint(원본 계약의 정수 ID), `name`, `description`, `task_type`(ROLE_AUTOMATION·RESERVATION_MESSAGE), `target_type`(COHORT·ALUMNI·INTERNSHIP), `schedule_type`(CRON·ONCE), `cron_expression`, `once_scheduled_at`, `result_channel_name`, 메시지 칸(`message_body`, `target_channel_name`, `template_id`, `template_bootcamp_id`, `template_cohort_id`, `message_variables`, `message_values`, `send_stages`, `send_until`, `send_immediately`), `is_active`, **서버 대상 칸**(`guild_id` → `discord_guilds`, `guild_target_active`, `guild_target_channel_id`, `guild_result_disabled`), 시각 | 원본 CHECK(`check_schedule_type`·`check_message_source`·`check_task_template_scope`·`check_task_target_type`) + 서버 대상이면 `guild_id` 필수 |
| `discord_task_targets` | 기수 대상(원본 `cohort_bot_tasks`): `bot_task_id`, `cohort_id`, `is_active`, `message_values`, `target_channel_id`, `result_disabled` | UNIQUE(task, cohort) |
| `discord_bot_executions` | 실행 이력(원본 기수·서버 실행 두 테이블을 하나로): `id` uuid, `bot_task_id`, `target_id`(기수 대상, NULL이면 서버 대상), `cohort_id`, `execution_by`(AUTO·USER), `executed_by`(users, SET NULL), `status`(PENDING·IN_PROGRESS·COMPLETED·FAILED·CANCELED), `scheduled_at`, `dry_run`, `notify_nickname`, `message_body`, `result` jsonb, `error_message`, `failure_reason`, `attempt`, `progress` jsonb, `started_at`, `finished_at`, `created_at` | 부분 UNIQUE(target_id, scheduled_at)·(bot_task_id, scheduled_at WHERE target_id IS NULL) — 같은 실행 중복 생성 방지. 인덱스 (status, created_at), (cohort_id, created_at) |
| `discord_message_templates` | `bootcamp_id`·`cohort_id`(둘 다 NULL = 전체, 하나만), `name`, `description`, `category`, `body`(2000자), `variables` jsonb | 범위별 이름 UNIQUE(전체는 부분 UNIQUE) |
| `discord_guild_templates` | `bootcamp_id`(NULL = 공통), `name`, `description`, `content` jsonb | 과정 안·공통끼리 이름 UNIQUE |
| `discord_guild_template_applications` | `template_id`(SET NULL), `template_name`, `cohort_id`, `guild_id`, `inputs`, `plan`, `result`, `status`, `applied_by`, 시각 | 기수 삭제 시 함께 |

- Redis: `bot:heartbeat`, `scheduler:heartbeat`(원본 키), 디스코드 캐시(`oz:discord:…`), 스케줄러 락.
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

### DB-5. 메시지 템플릿·변수·미리보기
- 원본 08·09 문서 규칙: 범위(전체·과정·기수), `string.Template` 본문 검증(문법·선언하지 않은 변수·2000자), 사용자 변수 선언(10개, TASK·COHORT), 시스템 변수(기수·발송 시점, G5에 맞게 베이스캠프 변수는 '모집 시작일~개강 전날' 기준으로 조정), `GET …/message-variables`, `POST …/message-previews`
- 테스트: 원본 변수 치환 테스트를 옮겨 골든으로

### DB-6. 봇 작업 정의·대상
- 작업 CRUD(역할부여·메시지·서버 대상), 대상 기수 추가·on/off·해제, 다음 실행 5개, 대상 상태(WAITING·IN_PROGRESS·ENDED)·`next_send_at`, 템플릿 범위 밖 대상 409, 즉시 발송(실행 이력 생성 — 발행은 DB-7)
- 기수 단계(G5: 준비·모집/베이스캠프·진행 중·종료)와 역할부여 단계 함수
- 테스트: 원본 조합 검증·상태 계산 테스트를 옮겨서

### DB-7. 실행·봇 연동 (Redis Stream·내부 API) 🔒
- 수동 실행(`dry_run`·`notify_nickname`, 진행 중이면 409)·취소, 실행 이력 목록·상태별 건수·상세(기수·서버 대상 함께, 필터), 커밋 후 `XADD`(실패하면 `FAILED QUEUE_PUBLISH_FAILED`)
- `/internal/v1`: 실행 정보(`executions/{id}`·`guild-executions/{id}`), 상태 보고(허용 전이, 예전 만료 보고 호환), 재처리 `restart`(최대 2회), 진행 단계 `progress`, heartbeat — **원본 응답 형식 그대로**(봇 `integrations/backend/schemas.py` 기준), 과정·기수·연동 값은 우리 데이터(`bootcamps.code·name·airtable_cohort_prefix·crm_base_id·employment_sheet_alias`, `cohorts.cohort_number·discord_guild_id·recruitment_start_date`)
- 테스트: 원본 봇 스키마로 응답 검증(계약 테스트), 상태 전이·경쟁(조건부 UPDATE)

### DB-8. 정기 실행 스케줄러
- §2.4 `discord.schedule`·`discord.cleanup`, 자동 꺼짐, heartbeat, 원본 스케줄러 테스트를 옮겨서

### DB-9. 기수 서버 템플릿 🔒
- 원본 07 문서: 구성 검증(변수·반복 기준·권한 대상), CRUD, 기수에 쓸 수 있는 템플릿, 미리보기(계획: 역할·@everyone·역할 순서·카테고리·채널, CREATE·UPDATE·UNCHANGED·CONFLICT·SKIP), 적용(202, taskiq 작업, 항목별 결과·진행), 적용 이력·상세, 비공개 채널의 봇 권한 자동 추가, 위험 권한은 최고 관리자만
- 테스트: 원본 계획·적용 테스트를 옮겨서

### DB-10. 디스코드 대시보드 API
- 과정 운영(`summary`·역할부여 현황 전체/과정/기수·`upcoming`), 수료생·취업지원(`alumni/summary`·`status`·`role-change-stats`), 서비스 운영(`service/status`·`execution-stats`·`errors`, 최고 관리자만) — 섹션별 권한, 없으면 null
- 원본의 '가입 승인 대기' 섹션은 백오피스 운영진 홈에 있으므로 뺀다

### DB-11. 봇 앱 이전 (`apps/discord_bot`) 🔒
- 원본 봇 코드를 옮기고 연동 대상만 우리 백엔드로(`BACKEND_INTERNAL_URL`·`BACKEND_INTERNAL_API_TOKEN`·`BACKEND_REDIS_URL`), 원본 봇 테스트·CI 검사(ruff·mypy·pytest)를 우리 CI의 변경 감지에 추가, 로컬 compose 서비스 `discord_bot`
- **옮기지 않고 없애는 것**(G2, §0 제외): `views/oz_next/*`, `events/embed_messages.py`·`on_interaction.py`·`member_join.py`, `integrations/hrd_net`·`public_data`, 관련 설정·테스트. `main.py`는 `on_ready` 리스너만 등록하고, `on_ready`는 실행 요청 연동 시작(`start_backend_integration`)만 한다. 남는 것: 실행 요청 소비·재처리·체크포인트, 역할부여 자동화, 예약 메시지, 수료생 서버 역할부여, heartbeat와 그 연동(Airtable·Google Sheets, `OZ_NEXT_EMPLOYMENT_SHEET_ID`)
- 남는 봇 외부 연동(Airtable·Google Sheets)의 환경 변수를 `.env.example`·`external_setup.md`에 정리
- 확인: 테스트 서버에서 역할부여 dry run·예약 메시지 1건 실제 실행

### DB-12. 원본 DB 가져오기 CLI와 전환 절차
- `python -m app.cli import-discord-admin --source-dsn <원본 DB> [--dry-run]`: 수료생·취업지원 서버, 기수 서버 ID·모집 시작일, 과정 연동 값, 봇 작업(대상 포함, 원본 정수 ID 유지), 메시지 템플릿, 서버 템플릿 — 과정 `code`, 기수 (과정 코드, 기수 번호)로 맞추고 못 맞춘 건 보고, 실행 이력 제외(G7)
- `docs/operations/`에 전환 절차: 원본 스케줄러 중지 → 가져오기 → 봇을 우리 백엔드로 연결 → 확인 → 원본 어드민 종료(같은 작업이 두 번 실행되지 않게)

## 5. 선행 준비물
- [ ] 개발용 Discord 테스트 서버와 봇 초대(같은 봇 토큰 공유 시 운영 서버 영향 주의 — 개발용 봇 토큰 권장)
- [ ] 원본 운영 DB 접속 정보(가져오기 때)
- [ ] 봇이 쓰는 Airtable 키·Google 서비스 계정(취업운영시트)·KDT/OZ.NEXT 시트 ID(원본 봇 `.env` 항목 중 남는 것)

## 6. 리스크
- 봇 계약 차이 → 원본 봇의 응답 스키마로 계약 테스트, DB-11에서 실제 봇으로 확인
- 같은 봇 토큰을 원본·새 백엔드가 동시에 쓰면 두 번 실행 → 전환 절차로 한쪽만
- Discord 전역 한도(초당 50) → 대량 작업은 봇, 템플릿 적용은 순차·429 대기
- 기수 단계 축소(G5)로 원본 '베이스캠프' 단계 메시지가 '모집/베이스캠프'로 합쳐짐 → 가져오기 때 `send_stages` 변환 보고

## 7. 진행 체크리스트
- [x] DB-1 디스코드 모델·마이그레이션·권한 코드 (#233, 구현 기록 backend/132)
- [x] DB-2 학사 응답·수정에 새 칸 (#234, 구현 기록 backend/133)
- [ ] DB-3 Discord REST 확장과 서버 API 🔒
- [ ] DB-4 채널·카테고리·역할 관리 🔒
- [ ] DB-5 메시지 템플릿·변수·미리보기
- [ ] DB-6 봇 작업 정의·대상
- [ ] DB-7 실행·봇 연동 🔒
- [ ] DB-8 정기 실행 스케줄러
- [ ] DB-9 기수 서버 템플릿 🔒
- [ ] DB-10 디스코드 대시보드 API
- [ ] DB-11 봇 앱 이전 🔒
- [ ] DB-12 원본 DB 가져오기 CLI와 전환 절차
