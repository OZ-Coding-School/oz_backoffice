# 163. 서버 템플릿 펼쳐 보기 API (DB-9g)

- 상태: PR 진행 중
- 관련 PR: (작성 중)
- 관련 결정: `docs/decisions.md` G34, F137(미리보기 단계)
- 관련 계획: `docs/implement_plans/discord_backend.md` DB-9g
- 이전 기록: [161. 서버 템플릿 적용 구성 조정 (DB-9f)](161_discord_guild_template_apply_content.md)

## 배경
등록·수정 위저드의 미리보기 단계(FD-6d-3)는 예시 값으로 펼친 서버 모습(디스코드 사이드바처럼 역할 목록 + 카테고리·채널 트리)을 보여 준다(F137). 펼치기(규칙 → 실제 이름 목록)는 기수·서버가 있어야 하는 적용 계획 API에만 있었으므로, 저장 전 구성을 펼쳐 보기만 하는 API를 더한다.

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `application/guild_templates.py` | `expand_preview`: 예시 기수가 있으면 그 기수의 조회 권한·실제 과정 코드·과정명·기수, 없으면 조회 권한 + 고정 예시(OZ · 오즈 과정 · 1기). 저장과 같은 구성 검증 → 적용과 같은 `expand` |
| `presentation/guild_template_router.py` | `POST /admin/discord/guild-template-expansions`: 요청 `content`·`cohort_id`·`variables`·`repeats`(적용 입력과 같은 `DiscordTemplateInputValues`), 응답 `system`·`roles`·`everyone_permissions`·`categories`·`channels`(권한 `kind` TEMPLATE·EVERYONE·NAME + `ref`) |
| `tests/api/test_discord_guild_templates.py` | 예시 값·범위 바꾸기·기수 값·오류 두 종류·권한(범위 밖 기수 403, 조회 권한 없음 403, 비로그인 401) |
| `openapi.json`, `schema.gen.ts` | 생성 파일 |

## 주요 결정
- G34 (사용자): 백엔드 펼치기 API를 더하고(화면에서 따로 펼치지 않음), 예시 기수 id를 받아 서버가 기수 정보 값을 채우고, 권한은 조회.

## 검증
- `ruff check`, `ruff format --check`, `mypy`, `mypy tests`, `lint-imports`, `pytest`(1382개) 통과. 프론트엔드 `typecheck`·서버 템플릿 테스트 통과.

## 남은 작업
- FD-6d-3 미리보기 단계 화면.
