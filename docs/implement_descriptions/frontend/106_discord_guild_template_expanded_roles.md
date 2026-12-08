# 106. FD-6g-1 서버 템플릿 역할 단계 만들어질 그룹 역할·역할마다 설정

- 상태: PR 진행 중
- 관련 PR: (작성 후 기록)
- 관련 결정: `docs/decisions.md` F151(만들어질 역할을 모두 보여 주고 역할마다 설정), G38
- 관련 계획: `docs/implement_plans/discord_frontend.md` FD-6g-1
- 이전 기록: [105. FD-6f-3 서버 템플릿 조회 패널 그룹 역할·적용 위저드 숫자로 채우기](105_discord_guild_template_group_view_apply.md), 백엔드 [167. 서버 템플릿 그룹별 역할 설정 (DB-9k)](../backend/167_discord_guild_template_group_overrides.md)

## 배경
역할 단계의 그룹 역할이 변수(`{반 이름}`)로만 보여 실제로 어떤 역할이 생기는지 알기 어렵고, 반마다 색을 다르게 둘 수 없었다. DB-9k로 그룹별 역할 설정이 생겨 화면에서 쓴다.

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `components/guild-template-roles-editor.tsx` | 그룹형 왼쪽 목록: 공통 역할 · 새 그룹 기본값(이름 규칙·기본 설정) · 만들어질 그룹 역할(예시 그룹 × 그룹 역할·역할 구분, 따로 둔 역할은 '따로'). 만들어질 역할을 고르면 그 역할만 색·따로 표시·멘션·권한, '기본값 따름' → 고치면 '따로 설정' → [기본값으로 되돌리기] |
| `guild-template-draft.ts` | `groupOverrideStyle`·`withGroupOverride`(빈 설정 묶음은 지움), `remapOverrideValues`·`remapOverrideKinds`(이름 고침은 같은 자리로, 빼거나 통째로 바꾸면 남은 이름만), 정규화·저장에 `overrides` |
| `components/guild-template-group-editor.tsx` | 예시 그룹·역할 구분을 바꾸면 그룹별 설정이 따라가거나 빠진다 |

## 주요 결정
- F151 (사용자): 만들어질 역할을 모두 보여 주고 역할마다 설정(이름은 규칙대로), 기본값 따름 ↔ 따로 설정, 변수 줄은 '새 그룹 기본값'으로 남김.

## 검증
- `npm run lint`, `format:check`, `typecheck`, `npm test`(657개: 따로 설정·되돌리기 저장, 그룹별 설정 도우미), `build`, `e2e`(60개) 통과.
- 빌드한 화면을 개발 API에 붙여(저장 요청 막음) 라이트·다크로 '헬스케어 수준별 학습' 역할 단계 확인.

## 확인용 목데이터
- 개발 DB '헬스케어 수준별 학습' 템플릿에 그룹별 설정을 넣었다: A반 그룹 역할(초록·따로 표시·멘션), B반 강사(빨강·따로 표시). 디스코드 › 서버 템플릿 › 수정 → 역할 단계에서 '따로' 표시와 되돌리기를 확인한다. 사용자가 만든 'test' 템플릿은 건드리지 않았다.

## 남은 작업
- FD-6g-2: 조회 패널 그룹별 설정 표시·적용 위저드에서 더한 그룹의 역할 설정.
