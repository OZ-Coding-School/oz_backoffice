# 136. 직원 디스코드 사용자 ID (DB-5a)

- 상태: 완료
- 관련 PR: #239
- 관련 결정: `docs/decisions.md` G12·G13
- 계획: `docs/implement_plans/discord_backend.md` DB-5a
- 이전 기록: [135. 디스코드 채널·카테고리·역할 관리 (DB-4)](135_discord_guild_resources.md)

## 배경
메시지 변수를 다시 설계하면서(G12) 담당자 변수 `{운영 매니저}`·`{조교}`가 디스코드에서 사람을 태그하게 됐다. 태그하려면 직원의 디스코드 사용자 ID가 필요해 `employees`에 칸을 더한다(G13).

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `organization/infrastructure/models.py`, 마이그레이션 45 | `employees.discord_user_id` varchar(32) UNIQUE, NULL 허용 |
| `organization/domain/entities.py` | `Employee.discord_user_id`, `change_discord_user_id`(앞뒤 공백 제거, 빈 값은 null) |
| `organization/infrastructure/repositories.py`, `domain/repositories.py` | 저장 칸에 추가, `get_by_discord_user_id` |
| `organization/application/org_service.py` | 직원 수정에서 보내면 바꾸고, 다른 직원이 쓰면 409 `employee_discord_id_taken` |
| `organization/presentation/org_router.py` | `PATCH /admin/employees/{id}` 요청 `discord_user_id`(숫자 17~20자리, null이면 비움, 권한 `org.employee.manage`), 직원 응답에 `discord_user_id` |
| `docs/database_schema_v2.dbml` | 칸 추가 (파서 검증 58개 테이블) |
| `apps/frontend/openapi.json`, `schema.gen.ts` | 재생성 (추가만) |

## 주요 결정
- G12(메시지 변수 다시 설계): 한글 이름 변수 `{기수}`, 날짜 형식·계산, 역할·채널 멘션(@everyone·@here는 막음), 담당자 변수는 태그만, 사용자 변수 유형, 베이스캠프 변수 없앰. 변수 엔진은 DB-5b.
- G13: 직원 디스코드 ID는 Slack 멤버 ID(T4)와 같은 방식(UNIQUE, NULL 허용)으로 직원 수정 API에서 고친다. 화면은 조직 설정 › 직원 패널(FD).

## 검증
- 마이그레이션: upgrade → migrate("No changes detected") → downgrade -v 45 → upgrade.
- ruff, mypy(src·tests), lint-imports, pytest 통과(통합 포함).
- 새 테스트: `tests/api/test_employee_discord_id.py`(저장·목록·다른 수정이 칸을 바꾸지 않음·중복 409·자기 자신 재저장·형식 422·비우기·권한 403), `tests/integration/discord/test_discord_models.py`(리포지토리 저장·DB UNIQUE).
- 프론트 typecheck·format 통과. CI(백엔드·프론트·E2E) 통과 후 병합(백엔드 PR).

## 남은 작업
- DB-5b 메시지 변수 엔진·템플릿·변수 목록·미리보기.
