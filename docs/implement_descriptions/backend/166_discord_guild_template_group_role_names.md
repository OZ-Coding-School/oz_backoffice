# 166. 서버 템플릿 그룹 역할 이름 템플릿 (DB-9j)

- 상태: PR 진행 중
- 관련 PR: (작성 후 기록)
- 관련 결정: `docs/decisions.md` G37(앞말 대신 역할마다 이름 템플릿), F148(화면은 FD-6f-2b), G36
- 관련 계획: `docs/implement_plans/discord_backend.md` DB-9j
- 이전 기록: [165. 서버 템플릿 유형·그룹형 구성 (DB-9i)](165_discord_guild_template_kinds.md)

## 배경
그룹 역할 이름이 `{앞말}{그룹}`·`{앞말}{그룹}_{역할 구분}`으로 고정이라 앞말만 고칠 수 있었다. 사용자가 그룹 정보 단계의 앞말 칸을 없애고 역할 단계에서 그룹 역할 이름을 직접 고치기를 원해(F148), 구성 형식을 역할마다 이름 템플릿으로 바꾼다.

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `domain/guild_templates.py` | `TemplateGroup.prefix` → `role_name`, `GroupRoleKind.role_name` 추가, `group_role_name` 삭제. 검증: 두 이름 모두 1~100자·그룹 변수 필수·시스템·사용자 변수 가능 |
| `domain/guild_template_plan.py` | 그룹 역할·역할 구분 역할 이름을 그룹마다 변수를 채워 만든다(빈 결과·100자 초과 문제) |
| `presentation/guild_template_router.py` | 요청·응답 `group.role_name`·`role_kinds[].role_name`(필수), `prefix` 삭제 |
| `migrations/models/52_…_guild_template_group_role_names.py` | 그룹형 템플릿 삭제(운영에 없음, 적용 이력은 연결만 끊김) |
| 프론트엔드(최소로 맞춤) | 생성 타입, 그룹 정보 단계의 앞말 칸 삭제, 유형별 기본 이름(`defaultGroupRoleName`)으로 시작하고 유형·역할 구분 이름을 바꾸면 기본값 그대로일 때만 따라감, 만들어질 역할·적용 예시는 이름 템플릿에 그룹 값을 채워 보여 줌 |

## 주요 결정
- G37 (사용자): 앞말 대신 그룹 역할·역할 구분마다 이름 템플릿, 필드 이름은 둘 다 `role_name`. 역할 구분 `name`은 권한 대상 `@group:<구분>`에 계속 쓴다. 개발 DB 그룹형 템플릿은 마이그레이션에서 지운다.

## 검증
- 백엔드 `ruff`, `ruff format --check`, `mypy`, `mypy tests`, `lint-imports`, `pytest`(1373개, 이름 규칙·펼치기) 통과. 마이그레이션 52 upgrade → migrate("No changes detected") → downgrade → upgrade 확인.
- 프론트엔드 `lint`, `format:check`, `typecheck`, `npm test`(650개), `build`, `e2e`(60개) 통과.

## 남은 작업
- FD-6f-2b: 역할 단계에서 그룹 역할 이름 직접 수정. FD-6f-3: 조회 패널·적용 위저드 그룹 입력.
