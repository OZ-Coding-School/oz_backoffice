# 132. 디스코드 모델·마이그레이션·권한 코드 (DB-1)

- 상태: 완료
- 관련 PR: #233
- 관련 결정: `docs/decisions.md` G3·G4·G5·G6·G9·G10
- 계획: `docs/implement_plans/discord_backend.md` DB-1
- 이전 기록: [131. Slack·Discord 어댑터와 연결 상태 (AT-2)](131_attendance_integrations.md)

## 배경
디스코드 관리(oz_discord_admin) 이전의 첫 PR. 새 `discord` 컨텍스트의 테이블, 기존 테이블에 필요한 칸, 디스코드 권한 코드를 만든다. 원본 스키마(`prev_tools/oz_discord_admin/docs/backend_db_schema.dbml`)를 기존 스키마에 맞춰 줄였다(G10).

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `contexts/discord/domain/enums.py` | 서버 종류·작업 종류·일정·실행 주체·실행 상태·기수 단계(G5 4단계)·메시지 분류·적용 상태, 실패 사유 코드 28개(원본 그대로, G3) |
| `contexts/discord/infrastructure/models/` | 새 테이블 7개: `discord_guilds`(수료생·취업지원만), `discord_bot_tasks`(정수 ID, 서버 대상 칸 포함), `discord_task_targets`, `discord_bot_executions`(기수·서버 실행 한 테이블), `discord_message_templates`, `discord_guild_templates`, `discord_guild_template_applications` |
| `academy/infrastructure/models.py` | `cohorts.recruitment_start_date`(G5), `bootcamps.crm_base_id`·`employment_sheet_alias`(G6) |
| `migrations/models/44_…_discord_models.py` | 위 + raw SQL: 원본 CHECK(일정·메시지 출처·템플릿 범위·서버 대상), 서버 대상 칸 CHECK, 발송 단계 값, 실행 상태·실패 사유·대상 CHECK, 부분 UNIQUE(전체 메시지 템플릿·공통 서버 템플릿 이름, 예정 시각별 실행) |
| `core/database.py`, `pyproject.toml` | 모델 등록, import-linter 계약 |
| `access/domain/catalog.py` | 권한 8개(`discord.guild·task·message_template·guild_template` × 조회·관리, area '디스코드'), 개발 시드 묶음 |
| `docs/database_schema_v2.dbml` | 디스코드 절, 칸 3개, enum 7개 |

## 주요 결정
- 개발 시드 묶음 (사용자 결정): 조교는 조회 4개 + 봇 작업 관리, 운영 매니저·러닝 코치·팀리드는 8개 전부.
- 원본 `guild_bot_tasks`(작업 1 : 서버 1)는 작업 행 칸으로, 기수·서버 실행 이력 두 테이블은 하나로 합쳤다(G10). 실행 이력의 대상·기수는 둘 다 있거나 둘 다 없다.
- 작업 ID·기수 대상 ID는 봇 계약의 정수 ID라 bigint(G3). 디스코드 ID(서버·채널)는 문자열(C4)이고 내부 API에서 봇이 받는 형식으로 바꾼다(DB-7).
- 모집 시작일 ≤ 개강일은 DB CHECK로 걸지 않았다. Airtable 기수 동기화가 개강일을 바꿀 때 막히지 않도록 API에서 검사한다(DB-2).
- 작업 삭제는 대상·실행 이력까지 CASCADE(원본 규칙 '함께 지움', 대기·진행 중이면 서비스가 막음). 서버 대상 작업이 있는 서버 연결은 RESTRICT.

## 발견한 문제와 해결
- aerich downgrade가 FK를 고려하지 않아 테이블 삭제 순서를 참조하는 쪽부터로 고쳤다.
- 권한 개수를 고정 검사하는 기존 테스트 2개의 기대값을 51 → 59로 바꿨다(기존 검사는 그대로).

## 검증
- ruff, mypy(src·tests), lint-imports(12 계약), pytest 1082개 통과(통합 포함). 새 통합 테스트 `tests/integration/discord/test_discord_models.py`(제약, 정수 ID, CASCADE, 동기화가 새 칸을 덮어쓰지 않음).
- 마이그레이션 왕복: upgrade → migrate "No changes detected" → downgrade -v 44 → upgrade. DBML 검증(테이블 58개). OpenAPI 변경 없음.
- CI 통과 후 병합(백엔드 PR).

## 남은 작업
- DB-2 학사 응답·수정에 새 칸.
