# 138. 기수 대상 봇 작업 정의·대상 기수 (DB-6a)

- 상태: 완료
- 관련 PR: #241
- 관련 결정: `docs/decisions.md` G5·G9·G12·G14·B17
- 계획: `docs/implement_plans/discord_backend.md` DB-6a
- 이전 기록: [137. 메시지 변수 엔진·템플릿·변수 목록·미리보기 (DB-5b)](137_discord_message_templates.md)

## 배경
원본 어드민의 봇 작업(역할부여 자동화·예약 메시지) 정의와 대상 기수 지정을 옮긴다. 실행(스케줄러·수동 실행·즉시 발송)은 DB-7, 서버 대상 작업은 DB-6b(G14).

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `pyproject.toml`, `uv.lock` | `croniter` 7.0.0 추가(B17). 타입 정보가 없어 `domain/schedule.py` 한 곳에서만 import |
| `discord/domain/schedule.py` | 기수 단계(G5·G14), 역할부여 단계(베이스캠프·과정-기수 14일), cron 검사·다음 시각(서울 기준 해석, UTC로) |
| `discord/domain/tasks.py` | 작업·대상 엔티티, 조합 검사, 메시지 본문·값 검사(G12), 필수 값, 대상 상태·다음 발송·다음 실행 5개, 리포지토리 포트 |
| `discord/infrastructure/tasks.py` | 작업·대상 리포지토리(보이는 범위 필터, 최근 등록 순, 대상별 마지막 실행은 `DISTINCT ON` + 작업 인덱스) |
| `discord/application/bot_tasks.py` | `BotTaskService`: 목록·상세·다음 실행·등록·수정·삭제, 대상 기수 추가/수정·해제, 기수별 작업. 템플릿 복사, 범위 밖 409, 채널 검사, 감사 로그 |
| `discord/application/guild_resources.py` | `text_channel_ids`(캐시 사용, 직접 고른 채널 확인용) |
| `composition/discord_task_cohorts.py` | 대상 기수 정보(과정 이름·코드, 개강·종강·모집 시작일, 기수 서버 ID) |
| `discord/presentation/bot_task_router.py` | `GET·POST /admin/discord/bot-tasks`, `GET·PATCH·DELETE …/{task_id}`, `GET …/{task_id}/next-runs`, `PUT·DELETE …/{task_id}/cohorts/{cohort_id}`, `GET /admin/discord/cohorts/{cohort_id}/bot-tasks` |
| `apps/frontend/openapi.json`, `schema.gen.ts` | 재생성 (추가만) |

### 규칙 (원본 + G5·G12·G14)
- 기수 단계: 종강 다음날부터 종료, 개강일~종강일 진행 중, 개강 전은 모집 시작일 이후면 모집/베이스캠프이고 모집 시작일이 없으면 개강 전 전체가 모집/베이스캠프, 그 전은 준비.
- 대상 상태: 역할부여는 역할부여 기간이면 진행 중·그 전 대기·끝나면 종료, 단건 메시지는 실행 대기·진행 중이면 진행 중·실행이 끝났거나 시각이 지나면 종료·그 전 대기, 스케줄링 메시지는 발송 종료일이 지나면 종료·그 단계면 진행 중·뒤 단계가 남았으면 대기.
- 조합: 반복(CRON)은 cron 식만, 1회(ONCE)는 시각만(이후여야, 422 `once_scheduled_in_past`), 역할부여에는 메시지 칸 불가, 메시지는 채널 이름·본문 필수, 스케줄링은 단계 필수, 단건은 단계·종료일 불가.
- 메시지 작업: 템플릿을 고르면 본문(직접 고친 본문이 있으면 그것)·변수 선언·범위를 복사한다. 작업 공통 값·대상 기수별 값은 선언된 변수만, 유형 검사(G12), 값도 기본값도 없으면 422 `message_value_required`. 템플릿 범위 밖 기수는 409 `target_out_of_template_scope`. 템플릿을 지워도 작업은 그대로(`template_id`만 null).
- 직접 고른 채널은 그 기수 서버의 텍스트·공지 채널이어야 한다(서버가 없거나 아니면 422 `invalid_target_channel`).
- 대기·진행 중 실행이 있으면 작업·대상 삭제 409 `bot_task_execution_running`, 아니면 실행 이력도 함께 지운다(원본 규칙).
- 권한(G9): 역할부여 작업 조회는 `discord.task.read` 어느 범위든, 정의 등록·수정·삭제는 데이터 범위 전체. 메시지 작업 조회는 범위 안 대상 기수가 하나라도 있으면, 등록·수정·삭제는 대상 전부(대상이 없으면 전체). 대상 기수 추가·수정·해제는 그 기수의 `discord.task.manage`. 목록은 역할부여 작업 + 범위 안 대상 기수가 있는 메시지 작업.

## 주요 결정
- G14(사용자 결정): `croniter` 사용, 모집 시작일이 없는 기수는 개강 전 전체가 모집/베이스캠프, PR을 DB-6a·6b로 나누고 즉시 발송은 DB-7.
- 원본의 권한 리소스 넷(BOT_TASK·MESSAGE_TASK·COHORT_BOT_TASK·BOT_EXECUTION)은 G9대로 `discord.task.read/manage`와 범위로 바꿨다.
- 대상별 마지막 실행은 새 인덱스를 만들지 않고 기존 `(bot_task_id, created_at)` 인덱스로 거른다.
- 오류 응답은 백엔드 규칙(검증 422·소문자 코드)으로 바꿨다.

## 검증
- ruff, mypy(src·tests), lint-imports, pytest 1195개 통과(통합 포함).
- 새 테스트: `tests/unit/discord/test_task_schedule.py`(기수 단계·모집 시작일 없음·역할부여 단계 경계·상태(역할부여·단건·스케줄링·종료일)·다음 발송·다음 실행 5개·조합 검사), `tests/api/test_discord_bot_tasks.py`(역할부여 CRUD·대상 추가/끄기/해제·기수별 목록·수정 검사·실행 중 삭제 409·이력 함께 삭제, 메시지 템플릿 복사·값 필수·유형·범위 밖 409·템플릿 삭제 후 유지, 종류·범위별 권한·목록 범위, 지난 1회 시각·단계 상태, 직접 고른 채널 검사).
- 프론트 typecheck·format 통과. CI(백엔드·프론트·E2E) 통과 후 병합(백엔드 PR).

## 남은 작업
- DB-6b 서버 대상 작업(수료생 서버 역할부여).
- DB-7 실행 틀·실행 이력·예약 메시지 실행·즉시 발송.
