# 161. 서버 템플릿 적용 구성 조정 (DB-9f)

- 상태: PR 진행 중
- 관련 PR: (PR 생성 후 기록)
- 관련 결정: `docs/decisions.md` G32(적용 입력 개편·구성 조정), G33(구성 조정 요청·이력)
- 계획: `docs/implement_plans/discord_backend.md` DB-9f, `docs/implement_plans/discord_frontend.md` FD-6d-4
- 이전 기록: [145. 서버 템플릿 적용·이력 (DB-9c)](145_discord_guild_template_applications.md), [160. 서버 템플릿 구성 형식 개편 (DB-9e)](160_discord_guild_template_repeat_format.md)

## 배경
G32로 적용 위저드에 '구성 조정' 단계를 넣기로 했다. 템플릿의 역할·카테고리·채널을 **이번 적용에만** 추가·빼기·이름 수정하고(템플릿은 그대로) 그 구성으로 미리보기·적용하며, 적용 이력에 이번 구성을 남긴다. 화면(FD-6d-4)에 앞서 미리보기·적용 API가 구성을 받게 한다.

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `contexts/discord/application/guild_templates.py` | `preview(…, content=None)`: 구성을 주면 템플릿 저장과 같은 검증(`validate_content`, 오류 문구 '조정한 구성이 올바르지 않습니다')과 위험 권한 규칙(템플릿과 다르면 최고 관리자만)을 거쳐 그 구성으로 펼친다. `PreviewResult`에 쓴 구성 `content`·`adjusted`(템플릿 구성과 JSON이 다른지) |
| `contexts/discord/application/guild_template_applications.py` | `start(…, content=None)`: 미리보기와 같은 계획을 만들고 쓴 구성·조정 여부를 저장, 감사 로그 `after.adjusted` |
| `contexts/discord/domain/guild_template_applications.py`, `infrastructure/…` | `TemplateApplication.content`·`adjusted` 저장·조회 |
| `contexts/discord/infrastructure/models/template.py`, `migrations/models/49_…_guild_template_application_content.py` | `discord_guild_template_applications.content`(jsonb, null) · `adjusted`(bool, 기본 false). 예전 이력은 구성 없음 |
| `contexts/discord/presentation/guild_template_router.py` | 입력 스키마를 `DiscordTemplateApplyInputs`(템플릿·변수·여러 개 만들기)로 나누고 요청 `DiscordTemplateApplyRequest`에 선택 칸 `content`(구성 전체). 이력 응답 `adjusted`, 상세 응답 `content`(쓴 구성, 예전 이력은 null)·`inputs`(구성 제외) |
| `docs/database_schema_v2.dbml` | 칸 두 개 |
| `tests/api/test_discord_guild_template_applications.py` | 조정하지 않은 적용도 구성 저장·`adjusted=false`, 조정한 구성으로 미리보기·적용(뺀 카테고리는 만들지 않음, 바꾼 역할 이름), 템플릿은 그대로, 감사 로그, 구성 검증 오류 422, 위험 권한 조정은 최고 관리자만 403 |
| `apps/frontend/openapi.json`, `src/api/schema.gen.ts`, `guild-template-apply.test.tsx` | 생성 타입, 테스트 응답에 `adjusted`·`content` |

## 주요 결정
- G33 (사용자): 요청은 **구성 전체**(템플릿 저장과 같은 형식·검증), 없으면 템플릿 구성. 위험 권한은 **템플릿 저장과 같은 규칙**(템플릿과 다르면 최고 관리자만, 서버의 위험 권한을 바꾸는 계획을 막는 기존 검사도 그대로). 이력에는 **쓴 구성을 항상 저장 + `adjusted`**.
- `adjusted`는 화면이 보내는 값이 아니라 서버가 정규화한 JSON을 템플릿 구성과 비교해 정한다(같은 구성을 보내면 조정 아님).

## 발견한 문제와 해결
- 상세 응답의 `inputs`가 요청 스키마를 그대로 쓰고 있어 `content`가 끼어들 수 있었다. 입력 스키마(`DiscordTemplateApplyInputs`)를 따로 두고 요청이 그것을 이어받게 했다.

## 검증
- 백엔드: ruff check·format, mypy, mypy tests, lint-imports, pytest 1376 통과. 마이그레이션은 개발 DB에서 upgrade → migrate("No changes detected") → downgrade -v 49 → upgrade로 확인. DBML 파서(`@dbml/core` 11, dbmlv2) 통과
- 프론트엔드: typecheck·lint·format:check, 디스코드 화면 단위 테스트 138 통과

## 남은 작업
- FD-6d-4: 적용 위저드 '구성 조정' 단계(구성 전체를 `content`로 보냄), 적용 상세에 조정 여부·쓴 구성 표시
