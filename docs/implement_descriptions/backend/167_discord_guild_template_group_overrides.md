# 167. 서버 템플릿 그룹별 역할 설정 (DB-9k)

- 상태: PR 진행 중
- 관련 PR: (작성 후 기록)
- 관련 결정: `docs/decisions.md` G38(그룹별 역할 설정·새 그룹 기본값·적용 입력), F151(화면), G35·G36·G37
- 관련 계획: `docs/implement_plans/discord_backend.md` DB-9k
- 이전 기록: [166. 서버 템플릿 그룹 역할 이름 템플릿 (DB-9j)](166_discord_guild_template_group_role_names.md)

## 배경
그룹 역할 설정(색·권한 등)이 모든 그룹에 같아서 수준별 반처럼 반마다 색을 달리할 수 없었다. 사용자가 역할 단계에서 실제로 만들어질 역할을 모두 보여 주고 역할마다 설정을 바꾸기를 원했고, 적용할 때 더한 그룹은 그때 설정하기로 했다(G38).

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `domain/guild_templates.py` | `GroupOverride(value, role, role_kinds)`·`TemplateGroup.overrides`, JSON 읽기·쓰기(`group_overrides_from_json`·`to_json`), 검증(예시 그룹에 있는 값·중복·있는 역할 구분·색·권한), 위험 권한 판정에 그룹별 설정 포함 |
| `domain/guild_template_plan.py` | `ApplyInput.group_overrides`, 입력 검증(넣은 그룹 중 템플릿에 없는 그룹만·중복·있는 역할 구분), 펼칠 때 설정은 적용 입력 > 템플릿 그룹 설정 > 새 그룹 기본값 |
| `domain/guild_template_applications.py` | 적용 이력 입력에 `group_overrides` 저장 |
| `presentation/guild_template_router.py` | `DiscordTemplateGroupOverride`, 구성 `group.overrides`, 펼쳐 보기·미리보기·적용 요청 `group_overrides`, 이력 상세 입력에도 |
| 프론트엔드 | 생성 타입만 (화면은 FD-6g-1·FD-6g-2) |

## 주요 결정
- G38 (사용자): 예시 그룹마다 역할 설정(색·따로 표시·멘션·권한, 이름은 규칙대로)을 따로 두고, 없으면 새 그룹 기본값을 따른다(기본값을 바꾸면 같이 바뀜). 적용할 때 템플릿에 없는 그룹은 요청으로 설정을 주고, 템플릿 그룹은 템플릿 설정 그대로(G35).
- JSON 안의 형식이라 마이그레이션은 없다. 기존 템플릿은 `overrides`가 비어 그대로 동작한다.

## 검증
- 백엔드 `ruff`, `ruff format --check`, `mypy`, `mypy tests`, `lint-imports`, `pytest`(1379개: 검증·왕복·위험 권한·펼치기 우선순위·입력 거부·펼쳐 보기 API) 통과.
- 프론트엔드 생성 타입으로 `typecheck`, `npm test`(655개) 통과.

## 남은 작업
- FD-6g-1: 역할 단계에서 만들어질 역할을 모두 보여 주고 역할마다 설정. FD-6g-2: 조회 패널·적용 위저드의 새 그룹 역할 설정.
