# 169. 서버 템플릿 그룹별 역할 설정 폐기 (DB-9m)

- 상태: PR 진행 중
- 관련 PR: (PR 번호)
- 관련 결정: `docs/decisions.md` G40 (G38 폐기), F153
- 관련 계획: `docs/implement_plans/discord_backend.md` DB-9m, `docs/implement_plans/discord_frontend.md` FD-6i
- 이전 기록: [167. 서버 템플릿 그룹별 역할 설정 (DB-9k)](167_discord_guild_template_group_overrides.md), [168. 그룹형 템플릿 공통 역할 없음 (DB-9l)](168_discord_guild_template_group_no_common_roles.md)
- 화면 기록: [frontend/109](../frontend/109_discord_guild_template_group_role_settings.md)

## 배경
G38(DB-9k)로 예시 그룹·적용할 때 더한 그룹마다 역할 설정을 따로 둘 수 있게 했지만, 사용자가 너무 복잡하다고 판단했다. 그룹 역할 설정 하나를 모든 그룹이 따르게 되돌린다. 생성 타입이 바뀌어 화면이 함께 깨지므로 백엔드와 화면을 한 PR에 담았다(사용자에게 알림).

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `contexts/discord/domain/guild_templates.py` | `group.overrides` 형식·검증 제거 (G39 검증은 그대로) |
| `contexts/discord/domain/guild_template_plan.py` | 펼칠 때 그룹별 설정 대신 `group.role`·`role_kinds[]` 설정만 |
| `contexts/discord/domain/guild_template_applications.py`, `presentation/guild_template_router.py` | 적용 요청·이력 입력의 `group_overrides` 제거 (보내도 무시) |
| `migrations/models/54_…_drop_guild_template_group_overrides.py` | 저장된 템플릿 구성에서 `group.overrides` 키를 지운다 (`jsonb_set … - 'overrides'`) |
| 테스트 | DB-9k에서 더한 그룹별 설정 테스트를 되돌림 |
| `apps/frontend/openapi.json`, `src/api/schema.gen.ts` | 다시 생성 |

## 주요 결정
- G40 (사용자): 백엔드에서도 그룹별 설정을 없애고, 개발 데이터의 `overrides`도 지운다.

## 검증
- `ruff check`, `ruff format --check`, `mypy`, `mypy tests`, `lint-imports`, `pytest`(1374개) 통과.
- 개발 DB `aerich upgrade` → `migrate`("No changes detected") → `downgrade -v 54` → `upgrade`, 그룹형 템플릿 3개 모두 `overrides` 없음.

## 남은 작업
- 서버 템플릿 전체 피드백 → 최종 Figma(라이트·다크) → FD-7 대시보드.
