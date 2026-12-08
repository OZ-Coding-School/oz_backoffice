# 165. 서버 템플릿 유형·그룹형 구성 (DB-9i)

- 상태: PR 진행 중
- 관련 PR: (작성 예정)
- 관련 결정: `docs/decisions.md` G36(유형·그룹형 구성, G31·G32 앞부분의 반복 기준·전용 역할 폐기), F143(화면은 FD-6f)
- 관련 계획: `docs/implement_plans/discord_backend.md` DB-9i
- 이전 기록: [160. 서버 템플릿 구성 형식 개편 (DB-9e)](160_discord_guild_template_repeat_format.md), [164. 서버 템플릿 구성 조정 없앰 (DB-9h)](164_discord_guild_template_remove_adjustment.md)

## 배경
템플릿 추가 흐름이 복잡하다는 사용자 피드백에 따라, 항목마다 반복 기준(숫자 범위·값 목록)과 전용 역할을 거는 방식(G31) 대신 **템플릿 유형**을 먼저 고르고 그룹형이면 **그룹 목록 하나**로 그룹마다 역할·카테고리·채널을 만드는 방식으로 바꾼다(G36).

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `contexts/discord/domain/guild_templates.py` | 구성 형식 개편: `kind`(BASIC·LEVEL·PROJECT·STUDY·GROUP), 그룹형의 `group {prefix, example_values, role, role_kinds}`, 카테고리·채널 `per_group`. 그룹 변수(LEVEL `{반 이름}`·PROJECT/STUDY `{팀명}`·GROUP `{그룹명}`)와 예약어 `{역할}`, 그룹 역할 이름 `{앞말}{그룹}`·`{앞말}{그룹}_{역할 구분}`, 권한 대상 `@group`·`@group:<역할 구분>`. 검증 규칙(그룹마다 만드는 이름에 그룹 변수, 그룹마다 만드는 카테고리 안 채널은 따로 `per_group` 금지, 그룹 역할 권한은 그룹마다 만드는 항목에만, 기본 템플릿은 그룹·`per_group` 금지, 앞말 20자·괄호 금지, 역할 구분 20자·10개, 그룹 값 1~20개·100자·겹침 금지), 크기 검사는 그룹 수 기준 |
| `contexts/discord/domain/guild_template_plan.py` | 펼치기: 공통 역할 → 그룹마다 그룹 역할 → 역할 구분 역할 순, id `group:<i>`·`group:<i>:<k>`, `category:<key>[:<i>]`, `channel:…[:<i>]`, `repeat_label`은 그룹 변수 이름. 입력 `ApplyInput(variables, groups)`(없으면 템플릿 예시 그룹) |
| `contexts/discord/domain/guild_template_applications.py` | 적용 입력 저장 형식 `{variables, groups}` |
| `contexts/discord/presentation/guild_template_router.py` | 요청·응답 스키마(`kind`·`group`·`per_group`, 입력 `groups`), 구성 건수 `role_kinds`, 목록 항목 `kind` |
| `migrations/models/51_…_guild_template_kinds.py` | 형식이 바뀌어 개발 DB의 서버 템플릿·적용 이력을 지운다 |
| `docs/database_schema_v2.dbml` | `content` 설명 갱신 |
| `tests/…` | 구성 검증·펼치기·계획·적용·API 테스트를 새 형식으로 |
| `apps/frontend/…` | 생성 타입, 화면은 컴파일되게만 맞춤(반복 편집·전용 역할 UI 제거, 적용 입력은 그룹 목록, 조회 패널 정보 탭 '그룹'). 유형 선택·그룹형 편집은 FD-6f |

## 주요 결정
- G36 (사용자): 유형 5종(과정별 기본 템플릿 + 그룹형 4종), 그룹 목록은 만들 때 예시·적용 때 실제 값, 역할 구분은 템플릿에 고정, 공통 항목과 섞기 허용, 역할 이름은 유형별 기본 앞말 + 앞말만 고침, 권한은 그룹 역할 + 역할 구분별 역할, 템플릿당 그룹 목록 하나, 기본 템플릿은 반복 없음, 백엔드는 새 형식으로 바꿈.
- PR은 DB-9i → FD-6f-1 → FD-6f-2 → FD-6f-3.

## 검증
- `ruff check`, `ruff format --check`, `mypy`, `mypy tests`, `lint-imports`, `pytest`(1373개) 통과.
- 개발 DB `aerich upgrade` → `aerich migrate`(No changes detected) → `aerich downgrade -v 51` → `aerich upgrade`.
- DBML 파서(`@dbml/core` 11) 검증.
- 프론트 `lint`·`format:check`·`typecheck`·`test`(637개)·`build`·`e2e`(60개) 통과.

## 남은 작업
- FD-6f-1 유형 선택·기본 템플릿 흐름, FD-6f-2 그룹형 위저드, FD-6f-3 조회 패널·적용 위저드 그룹 입력(F143).
