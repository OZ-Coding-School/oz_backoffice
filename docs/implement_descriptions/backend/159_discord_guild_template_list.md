# 159. 서버 템플릿 목록 보완 (DB-9d)

- 상태: 완료
- 관련 PR: (PR 번호)
- 관련 결정: `docs/decisions.md` G30(목록 과정 이름·검색·범위별 건수), F130(FD-6 PR 나누기)
- 계획: `docs/implement_plans/discord_frontend.md` FD-6
- 이전 기록: [143. 서버 템플릿 CRUD·구성 검증 (DB-9a)](143_discord_guild_templates.md), [154. 메시지 템플릿 목록 보완 (DB-5c)](154_discord_message_template_list.md)

## 배경
FD-6a 서버 템플릿 목록은 메시지 템플릿 목록(G26)처럼 범위 탭(전체 · 과정 · 공통) + 건수, 과정 이름, 이름 검색이 필요하다. 지금 목록 응답에는 과정 id만 있고 검색·건수가 없다.

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `contexts/discord/domain/guild_templates.py` | 리포지토리 `search`에 `query`, 범위별 건수 `count_by_scope` |
| `contexts/discord/infrastructure/guild_templates.py` | 볼 수 있는 범위·이름 검색(`name__icontains`) 공통 조건, 건수 {ALL, BOOTCAMP, COMMON} |
| `contexts/discord/application/guild_templates.py` | `TemplateView.bootcamp_name`(과정 이름을 한 번에 모아 조회), 목록 결과 `TemplateList`(항목·전체 수·건수), 검색어 앞뒤 공백 무시, 기수에 쓸 수 있는 템플릿도 같은 보기(과정 이름·적용한 기수 수) |
| `contexts/discord/presentation/guild_template_router.py` | 응답 `bootcamp_name`, 목록 `q`·`counts`(`DiscordGuildTemplatePage`) |
| `tests/api/test_discord_guild_templates.py` | 과정 이름, 검색이 목록·건수에 함께 반영, 과정·공통 필터는 건수에 영향 없음, 담당 범위 밖 과정은 건수에서 빠짐 |
| `apps/frontend/openapi.json`, `src/api/schema.gen.ts` | 생성 타입 |

## 주요 결정
- G30 (사용자): 메시지 템플릿 목록과 같게 과정 이름·이름 검색·범위 탭 건수. 건수는 과정·공통 필터를 빼고 검색·볼 수 있는 범위만 따른다.

## 검증
- `ruff check`, `ruff format --check`, `mypy`, `mypy tests`, `lint-imports`, `pytest`(1361) 통과. 프론트 `typecheck` 통과.

## 남은 작업
- FD-6a 서버 템플릿 목록·조회 패널.
