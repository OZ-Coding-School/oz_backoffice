# 160. 서버 템플릿 구성 형식 개편 (DB-9e)

- 상태: 완료
- 관련 PR: #279
- 관련 결정: `docs/decisions.md` G31(구성 형식 개편), G32(적용 입력 개편 — 시작 ~ 끝·값 목록 입력은 이 PR에서), F137(등록·수정 위저드)
- 계획: `docs/implement_plans/discord_backend.md` DB-9e, `docs/implement_plans/discord_frontend.md` FD-6d
- 이전 기록: [143. 서버 템플릿 CRUD·구성 검증 (DB-9a)](143_discord_guild_templates.md), [144. 서버 템플릿 적용 미리보기 (DB-9b)](144_discord_guild_template_plans.md), [145. 서버 템플릿 적용·이력 (DB-9c)](145_discord_guild_template_applications.md)

## 배경
FD-6 화면을 쓰면서 반복 기준(개수 반복 `{번호}` · 목록 적용의 기준 변수)과 '같은 반복 기준의 역할을 권한에 고르기'가 배우기 어렵다는 의견이 나왔다. 사용자 결정(G31)으로 반복을 **여러 개 만들기**(숫자 범위 · 값 목록)로 바꾸고, 반복 값은 여러 개 만들기 이름으로 부르며, 여러 개 만드는 카테고리·채널은 그 자리에서 **전용 역할**을 만들게 했다. 등록·수정 위저드(FD-6d)가 이 형식을 쓰므로 구성 형식부터 바꾼다.

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `contexts/discord/domain/guild_templates.py` | `RepeatSet{key, label, kind RANGE·LIST, default_start, default_end, default_values}`·`variable`(숫자 범위 `'{이름} 번호'`, 값 목록 `'{이름}'`), 항목의 `Repeats{range_key, list_key}`(JSON `range_repeat`·`list_repeat`), 카테고리·채널 `own_role`, `{번호}` 없앰. 검증: 이름 20자·값 이름이 시스템·사용자 변수·서로와 겹치지 않음, 숫자 범위 기본 1~999·시작 ≤ 끝·20개, 값 목록 20개·1~100자·겹침 없음, 칸에 맞는 방식만, 여러 개 만드는 항목은 이름에 건 반복 값 모두, 여러 개 만드는 카테고리 안 채널은 따로 걸거나 전용 역할을 둘 수 없음(카테고리의 값은 씀), 전용 역할은 여러 개 만드는 항목만·이름에 반복 값·키는 역할 키와 겹치지 않음. 권한에 고를 수 있는 역할은 @everyone · 하나씩 만드는 역할 · 그 항목(또는 상위 카테고리)의 전용 역할 · 서버 역할 이름(변수 금지) — 여러 개 만드는 역할·다른 항목의 전용 역할은 오류. `size_errors`: 항목 하나 50개, 펼친 역할 250 · 채널(카테고리 포함) 500 · 카테고리당 채널 50(저장 땐 기본값, 적용 땐 입력값으로). `dangerous_grants`에 전용 역할 포함 |
| `contexts/discord/domain/guild_template_plan.py` | `RepeatValue{start, end, values}`(없으면 기본값). 펼치기는 값 목록 × 숫자 범위 조합(값 목록이 바깥), 항목 id 꼬리는 `1-2`처럼 순번, `repeat_label`은 `'트랙 × 팀'`. 전용 역할은 템플릿 역할 다음에 항목과 같은 값으로 만들고, 그 항목(안쪽 채널 포함) 권한의 전용 역할은 같은 값의 역할로 연결. 입력 검사: 방식에 맞는 입력, 번호 범위·20개, 빈 값·100자·겹치는 값 |
| `contexts/discord/domain/guild_template_applications.py` | 적용 입력 저장 `{start, end, values}`. 예전 형식(count·rows)으로 남은 입력은 기본값으로 읽는다 |
| `contexts/discord/presentation/guild_template_router.py` | 구성 스키마(`DiscordTemplateRepeatSet` kind·기본값, 항목 `range_repeat`·`list_repeat`, `DiscordTemplateOwnRole`), 적용 입력 `DiscordTemplateRepeatInput{start, end, values}` |
| `migrations/models/48_…_guild_template_repeat_format.py` | 개발 DB의 서버 템플릿 삭제(운영에 없음, 적용 이력은 템플릿 연결만 끊김) |
| `tests/factories/discord_templates.py`, `tests/unit/discord/test_guild_template_{content,plan,apply}.py`, `tests/api/test_discord_guild_template*.py` | 예시 구성을 새 형식으로(숫자 범위 '프로젝트 팀' + 전용 역할, 값 목록 '주제' + 여러 개 만드는 역할), 조합·전용 역할·입력 오류·한도 테스트 |
| `apps/frontend/openapi.json`, `src/api/schema.gen.ts` | 생성 타입 |
| `apps/frontend/src/features/admin-discord/*` | 새 형식에 맞춘 최소 화면(사용자 결정 '백엔드 PR에 최소 화면 맞추기'): 도우미 `repeatVariable`·`repeatSetsOf`·`repeatLabel`·`ownRoles`, 조회 패널 용어(여러 개 만들기 · 숫자 범위/값 목록 · 전용 역할, 역할 탭에 전용 역할 줄), 적용 위저드 값 입력은 시작 ~ 끝 번호·값 줄 목록, 적용 상세 입력값, 기존 편집 모드는 여러 개 만들기를 **보기만**(만들기·걸기는 FD-6d 위저드에서), 권한 줄은 하나씩 만드는 역할 + 그 항목의 전용 역할 |

## 주요 결정
- G31 (사용자): 반복 기준 → '여러 개 만들기'(숫자 범위 · 값 목록), 반복 값은 그 이름으로 `{팀 번호}`·`{트랙}`, 항목마다 숫자 범위 1개 + 값 목록 1개·둘 다면 조합, 항목당 50개 + 디스코드 한도, 여러 개 만드는 카테고리 안 채널은 카테고리를 따라, 전용 역할, 역할 단계의 여러 개 만드는 역할은 역할 권한만, 개발 데이터 지우기.
- G32 중 적용 입력(시작 ~ 끝 · 값 목록)은 구성 형식과 함께 바뀌어야 해서 이 PR에 넣었다. DB-9f는 '구성 조정'(이번 적용에만 구성 바꾸기)만 남는다.
- 화면은 사용자 결정대로 이 PR에서 최소로 맞추고(컴파일·기존 화면 동작), 여러 개 만들기 편집은 FD-6d 위저드에서 새로 만든다. 그 사이 기존 편집 모드에서 여러 개 만들기 편집 테스트 3개(반복 기준 빼기·새 반복 기준 만들기·반복 카테고리 안 채널 반복)는 기능과 함께 뺐다.

## 발견한 문제와 해결
- 적용 이력의 예전 입력(`count`·`rows`)을 새 형식으로 읽으면 값이 없어 오류가 날 수 있어, 읽을 때 기본값으로 본다(개발 DB에만 있음).

## 검증
- 백엔드 `ruff check`, `ruff format --check`, `mypy`, `mypy tests`, `lint-imports`, `pytest`(1375) 통과.
- 프론트 `lint`, `format:check`, `typecheck`, `test`(625), `build`, `e2e`(60) 통과.
- 백엔드 PR이라 CI 통과 후 병합(사용자 규칙). 화면 확인은 FD-6d 위저드와 함께 받는다.

## 남은 작업
- 개발 DB 마이그레이션 적용 후 새 형식 서버 템플릿 목데이터.
- DB-9f 구성 조정, FD-6d-1~4 위저드.
