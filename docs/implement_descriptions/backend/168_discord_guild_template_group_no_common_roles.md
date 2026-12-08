# 168. 그룹형 템플릿 공통 역할 없음 (DB-9l)

- 상태: PR 진행 중
- 관련 PR: (작성 후 기록)
- 관련 결정: `docs/decisions.md` G39 (G36 변경)
- 관련 계획: `docs/implement_plans/discord_backend.md` DB-9l
- 이전 기록: [167. 서버 템플릿 그룹별 역할 설정 (DB-9k)](167_discord_guild_template_group_overrides.md)

## 배경
그룹형 템플릿(수준별 학습·프로젝트·스터디·그룹)에서 카테고리·채널은 그룹이 함께 쓰는 경우가 있지만, 역할을 함께 쓰는 경우는 없다(사용자). 공통 역할과 @everyone 권한을 그룹형에서 없앤다.

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `contexts/discord/domain/guild_templates.py` | 구성 검증: 그룹형에 `roles`가 있으면 "공통 역할을 둘 수 없습니다", `everyone_permissions`가 있으면 "@everyone 권한을 둘 수 없습니다" (저장·펼쳐 보기에서 422 `invalid_guild_template`) |
| `migrations/models/53_…_guild_template_group_no_common_roles.py` | 개발 DB의 그룹형 템플릿 삭제 (적용 이력은 템플릿 연결만 끊김) |
| `tests/factories/discord_templates.py` | 그룹형 예시에서 공통 역할을 빼고 공통 카테고리 권한은 서버 역할 이름 '수강생'으로 |
| 테스트 | 공통 역할·@everyone 거부, 그룹 20개 × 역할 11개 = 220개는 한도 안, 그룹마다 채널의 카테고리 한도, 계획·적용 기대값 조정 |

## 주요 결정
- G39 (사용자): 백엔드까지 막는다, 개발 DB 그룹형 템플릿은 삭제, 그룹형에서 @everyone도 뺀다, 순서는 DB-9l → FD-6h(화면) → FD-6g-2.

## 발견한 문제와 해결
- 공통 역할이 없으면 그룹형의 역할 수는 최대 20 × 11 = 220개라 디스코드 역할 한도(250)에 닿지 않는다. 한도 검사 코드는 기본 템플릿과 서버의 기존 역할 수 검사에 남겨 두고, 테스트는 채널 한도로 바꿨다.

## 검증
- `ruff check`, `ruff format --check`, `mypy`, `mypy tests`, `lint-imports`, `pytest`(1380개) 통과.
- 개발 DB `aerich upgrade` → `migrate`("No changes detected") → `downgrade -v 53` → `upgrade`.

## 남은 작업
- FD-6h: 위저드·조회 패널에서 그룹형 공통 역할·@everyone 없애기.
