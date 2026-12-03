# 140. 봇 작업 실행 이력·수동 실행 요청 (DB-7a)

- 상태: 완료
- 관련 PR: #243
- 관련 결정: `docs/decisions.md` G3·G9·G15
- 계획: `docs/implement_plans/discord_backend.md` DB-7a
- 이전 기록: [139. 서버 대상 봇 작업 (DB-6b)](139_discord_guild_tasks.md)

## 배경
원본 어드민의 실행 이력 조회·취소와 수동 실행 요청을 옮긴다. 원본은 요청을 Redis Stream으로 봇에 보냈지만, 여기서는 커밋 후 taskiq 작업 `discord.run_execution`으로 워커에 보낸다(G3). 실제 실행(워커 실행 틀·예약 메시지 실행기·즉시 발송)은 DB-7b(G15).

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `discord/domain/executions.py` | 실행 엔티티, 실패 사유 분류(원본 표 그대로, 저장하지 않고 계산), 목록에서 역할부여 실패 멤버 빼기, 필터·리포지토리 포트(조건부 상태 전이) |
| `discord/infrastructure/executions.py` | 실행 리포지토리: 필터(작업 종류·대상 종류·작업·기수·상태·실패 사유·실행 주체·생성일·보이는 기수), 최근 순, 상태별 건수, `transition`(지금 상태일 때만 UPDATE), 대기·진행 중 여부 |
| `discord/application/executions.py` | `ExecutionService`: 목록·건수·상세·취소, 기수 대상·서버 대상 수동 실행 요청, 발행(`dispatch`, 실패하면 FAILED `QUEUE_PUBLISH_FAILED`), `build_execution`(예약 메시지 본문 치환 저장, 보낼 수 없으면 FAILED — 즉시 발송·정기 실행 공용), 실행기가 있는 (작업 종류, 대상 종류)만 요청 |
| `workers/tasks/discord.py` | `discord.run_execution` 작업과 `TaskiqExecutionDispatcher`. 실행기가 붙기 전(DB-7b)에는 대기 실행을 FAILED `UNSUPPORTED_TASK_TYPE`로 끝낸다 |
| `discord/presentation/execution_router.py` | `POST /admin/discord/bot-tasks/{task_id}/cohorts/{cohort_id}/executions`, `POST …/bot-tasks/{task_id}/executions`(서버 대상), `GET /admin/discord/executions`, `GET …/executions/status-counts`, `GET …/executions/{id}`, `POST …/executions/{id}/cancel` |
| `main.py`, `api/v1.py`, `docker-compose.yml`, `docs/operations/production_notes.md`, `workers/broker.py` | 조립·라우터, 워커·스케줄러 작업 모듈에 `app.workers.tasks.discord` 추가 |
| `apps/frontend/openapi.json`, `schema.gen.ts` | 재생성 (추가만) |

### 규칙 (원본 + G9·G15)
- 수동 실행: 대상 기수(또는 서버 대상 작업)가 있어야 하고, 대기·진행 중 실행이 있으면 409 `execution_in_progress`, `dry_run`·`notify_nickname`은 역할부여만(422 `option_not_supported`), 실행기가 없는 작업 종류는 422 `task_type_not_supported`(지금은 없음, 예약 메시지 DB-7b·역할부여 DB-11).
- 예약 메시지는 요청 시각으로 본문을 치환해 저장한다(미리보기 = 실제 발송). 수동 실행은 보낼 수 없으면(값 없음·2000자 초과) 이력을 만들지 않고 422(`message_value_required`·`message_too_long`).
- 워커로 보내지 못하면 실행을 FAILED `QUEUE_PUBLISH_FAILED`로 바꾸고 503 `execution_queue_unavailable`.
- 취소는 대기(PENDING)만, 조건부 UPDATE라 시작과 겹쳐도 하나만 된다(409 `execution_not_cancelable`).
- 목록: 최근 순, 상태별 건수는 같은 필터(상태 제외). 생성일은 서울 날짜(끝 날짜 포함). 목록은 역할부여 실패 멤버(`result.members`)를 빼고 상세에만 준다.
- 권한(G9): 기수 대상 실행은 그 기수의 조회·관리, 서버 대상 실행은 데이터 범위 전체만. 담당 범위 직원의 목록·건수는 그 기수(담당 과정의 기수) 실행만.

## 주요 결정
- G15(사용자 결정): 역할부여 실행은 전체 1건씩, 그 밖은 동시. DB-7을 7a·7b로 나눔. 역할부여 실행기에서 호출 수를 줄이는 방법(멤버당 PATCH 한 번 등)도 G15에 적음.
- 원본의 기수·서버 실행 API 둘(`/executions`·`/guild-executions`)은 실행 테이블이 하나라(DB-1) 목록 하나로 합치고 대상 종류 필터를 뒀다.

## 검증
- ruff, mypy(src·tests), lint-imports, pytest 1202개 통과(통합 포함). 워커·스케줄러를 새 작업 모듈로 다시 띄워 확인.
- 새 테스트: `tests/api/test_discord_executions.py`(메시지 수동 실행·치환 저장·발행·중복 409·취소·다시 실행, 옵션 422, 2000자 초과 422·이력 없음, 발행 실패 FAILED·503, 실행기 없음 422, 대상 없음 404, 서버 대상 실행 전체만·잘못된 작업 422, 목록·실패 분류·실행 주체·생성일 필터·건수·멤버 빼기·상세에는 포함·담당 범위), `tests/unit/discord/test_execution_categories.py`.
- 프론트 typecheck·format 통과. CI(백엔드·프론트·E2E) 통과 후 병합(백엔드 PR).

## 남은 작업
- DB-7b 워커 실행 틀·체크포인트·역할부여 잠금·예약 메시지 실행기·즉시 발송.
