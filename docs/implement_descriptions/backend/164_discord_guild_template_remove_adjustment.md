# 164. 서버 템플릿 구성 조정 없앰 (DB-9h)

- 상태: PR 진행 중
- 관련 PR: 
- 관련 결정: `docs/decisions.md` G35(구성 조정 없앰, G32의 구성 조정·G33 폐기), F141
- 관련 계획: `docs/implement_plans/discord_backend.md` DB-9h
- 이전 기록: [161. 서버 템플릿 적용 구성 조정 (DB-9f)](161_discord_guild_template_apply_content.md)

## 배경
DB-9f는 적용 위저드의 '구성 조정' 단계(G32)를 위해 미리보기·적용 요청에 이번만 쓸 구성(`content`)을 받고 적용 이력에 쓴 구성·조정 여부를 남겼다. 사용자가 적용은 템플릿 그대로만 하기로 바꿔(G35) 이 기능을 되돌린다.

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `contexts/discord/application/guild_templates.py` | `preview`가 구성을 받지 않고 항상 템플릿 구성으로 펼친다. `PreviewResult`의 `content`·`adjusted`, 구성 검증 문구 인자 제거 |
| `contexts/discord/application/guild_template_applications.py` | `start`가 구성을 받지 않음, 이력·감사 로그의 구성·조정 여부 제거 |
| `contexts/discord/domain/…`, `infrastructure/…`, `models/template.py` | `TemplateApplication.content`·`adjusted` 제거 |
| `migrations/models/50_…_drop_guild_template_application_content.py` | `discord_guild_template_applications.content`·`adjusted` 칸 삭제 |
| `contexts/discord/presentation/guild_template_router.py` | 적용 요청은 `DiscordTemplateApplyRequest`(물어볼 값·여러 개 만들기 입력 + 템플릿), 이력 응답 `adjusted`·상세 응답 `content` 제거. 입력 스키마 `DiscordTemplateInputValues`는 펼쳐 보기(G34)와 함께 그대로 |
| `docs/database_schema_v2.dbml` | 칸 두 개 제거 |
| `tests/api/test_discord_guild_template_applications.py`, `apps/frontend/…apply.test.tsx` | 구성 조정 테스트·테스트 응답 칸 제거 |
| `apps/frontend/openapi.json`, `src/api/schema.gen.ts` | 생성 타입 |

## 주요 결정
- G35 (사용자): 구성 조정을 없애고 요청 칸과 이력 칸을 모두 없앤다. 적용 입력의 시작 ~ 끝·값 목록과 펼쳐 보기 API는 그대로.
- DB-9f 기능 커밋을 되돌리되, 이미 적용된 마이그레이션 49는 고치지 않고 새 마이그레이션 50으로 칸을 지운다.

## 검증
- `ruff check`, `ruff format --check`, `mypy`, `mypy tests`, `lint-imports`, `pytest`(1381개) 통과.
- 개발 DB `aerich upgrade` → `aerich migrate`(No changes detected) → `aerich downgrade -v 50` → `aerich upgrade`.
- DBML 파서(`@dbml/core` 11) 검증, 프론트 `typecheck`·서버 템플릿 테스트 통과.

## 남은 작업
- FD-6d-4 적용 위저드 용어·설명(F141).
