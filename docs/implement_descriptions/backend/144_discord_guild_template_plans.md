# 144. 기수 서버 템플릿 적용 미리보기 (DB-9b)

- 상태: 완료
- 관련 PR: #247
- 관련 결정: `docs/decisions.md` G9·G18
- 계획: `docs/implement_plans/discord_backend.md` DB-9b
- 이전 기록: [143. 기수 서버 템플릿 CRUD·구성 검증 (DB-9a)](143_discord_guild_templates.md)

## 배경
DB-9a에서 저장한 템플릿을 기수 서버에 적용하기 전에, 입력값으로 펼친 구성과 서버의 지금 상태를 맞춰 항목마다 무엇을 할지 보여준다. 적용(DB-9c)도 같은 계획을 만들어 실행한다.

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `discord/domain/guild_template_plan.py` | 입력(`ApplyInput`·`RepeatValue`), 펼치기 `expand`(원본 `_Expander` 이식: 반복 역할·카테고리·채널, 같은 번호 반복 역할 짝짓기, 변수 치환, 입력 누락·없는 반복 기준·반복 후 이름 겹침 오류), 서버 상태 `GuildState`, 계획 `build_plan`(원본 `_Planner` 이식), `PlanItem` JSON 왕복, `role_positions`, `normalize_channel_name` |
| `discord/application/guild_templates.py` | `GuildTemplateService.preview`: 그 기수의 관리 권한, 서버 미연결 422 `cohort_guild_not_linked`, 다른 과정 템플릿 422 `guild_template_bootcamp_mismatch`, 입력 오류 422 `invalid_template_input`, 위험 권한 변경 403(최고 관리자만), 서버 역할·채널·봇 역할은 캐시 없이 읽음 |
| `discord/presentation/guild_template_router.py` | `POST /admin/discord/cohorts/{cohort_id}/guild-template-plans` (요청 `template_id`·`variables`·`repeats{key: {count, start, rows}}`, 응답 `summary`·`items`). CRUD 의존성은 Discord를 부르지 않고, 미리보기 의존성만 Discord 클라이언트를 만든다 |
| `apps/frontend/openapi.json`, `schema.gen.ts` | 재생성 (추가만) |

### 계획 규칙 (원본 이식)
- 역할: 이름으로 찾아 없으면 CREATE, 같은 이름이 둘 이상이면 CONFLICT, 봇보다 위면 SKIP, 다르면 UPDATE(변경: 색·따로 표시·멘션 허용·권한), 같으면 UNCHANGED. 템플릿 역할을 위가 높은 순서로 봇 아래에 맞추는 `role-order` 항목, `@everyone` 권한 항목.
- 카테고리·채널: 이름(텍스트 채널은 Discord 규칙으로 소문자·하이픈)으로 찾는다. 카테고리가 CONFLICT면 그 안 채널은 SKIP. 새 카테고리 안 채널은 `category_item`으로 가리킨다. 변경: 주제·역할별 권한 등.
- 역할별 권한: 템플릿 역할은 계획 항목, 서버 역할은 이름으로 찾고 없으면 그 줄을 빼고 이유를 남긴다. 비공개(@everyone 보기 거부)면 봇이 관리자가 아닐 때 봇 역할에 보기 허용을 더한다.
- 한도: 역할 250개·채널 500개를 넘으면 입력 오류.

## 주요 결정
- G18·DB-9 세 PR 분할(사용자 결정, DB-9a 때 확정). 이번 PR은 계획 문서대로 구현해 새 결정 없음.

## 검증
- ruff, mypy(src·tests), lint-imports, pytest 1276개 통과(통합 포함).
- 새 테스트: `tests/unit/discord/test_guild_template_plan.py`(원본 펼치기·계획 테스트를 G18 문법·문자열 id로: 반복 펼치기·짝짓기, 입력 오류, 반복 후 이름 겹침, 개수 0, 이름 매칭·동작, 봇 위 역할, 역할 변경 목록, 위험 권한, 없는 서버 역할, 역할 한도, 비공개 카테고리 봇 접근, 카테고리 역할 누락, JSON 왕복, 역할 위치, 채널 이름), `tests/api/test_discord_guild_templates.py`(미리보기 성공·서버 미연결·입력 오류·과정 불일치·권한·위험 권한).
- 프론트 typecheck·format 통과. CI(백엔드·프론트·E2E) 통과 후 병합(백엔드 PR).

## 남은 작업
- DB-9c 적용(taskiq)·항목별 결과·적용 이력·같은 서버 동시 적용 409·멈춘 적용 정리.
