# 99. FD-6e-1 서버 템플릿 미리보기 볼 수 있는 역할만·변수 용어

- 상태: PR 진행 중
- 관련 PR: 
- 관련 결정: `docs/decisions.md` F142 ②③(사용자 피드백), F140·F141
- 관련 계획: `docs/implement_plans/discord_frontend.md` FD-6e
- 이전 기록: [98. FD-6d-4 서버 템플릿 적용 위저드 용어·설명](98_discord_guild_template_apply_terms.md)

## 배경
서버 템플릿 기능 피드백(F142) 중 미리보기 역할 칸과 변수 용어를 먼저 반영한다. 하나만/여러 개를 먼저 고르는 편집(①)은 FD-6e-2.

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `components/guild-template-preview.tsx` | 역할 칸에 고른 채널을 **볼 수 있는 역할만**('볼 수 있는 역할 — N', 없으면 안내), [예시 값 바꾸기] 창 묶음 '반복 생성 변수' |
| `guild-templates.ts` | 공용 설명 `SYSTEM_VARIABLE_HELP`·`REPEAT_SET_HELP` |
| `components/guild-template-sheet.tsx` | 정보 탭 '여러 개 만들기' → '반복 생성 변수 N개' + `?` 설명 |
| `components/guild-template-tabs.tsx` | 역할·채널 조회 줄 '만드는 개수'(하나만 · 여러 개 · 팀 · 카테고리를 따라 여러 개 · 팀) |
| `components/guild-template-fields.tsx` | [+ 값 넣기] 묶음 '시스템 변수'·'반복 생성 변수', 새로 만들기 창 '반복 생성 변수 만들기 · 숫자 범위/값 목록' |
| `components/guild-template-apply-wizard.tsx`, `guild-template-apply-tab.tsx` | 값 입력 '자동으로 채우는 값' → '시스템 변수' + `?`, '반복 생성 변수 · 팀' + `?`, 템플릿 고르기 건수, 적용 상세 입력값 |

## 주요 결정
- F142 (사용자): 미리보기 역할 칸은 볼 수 있는 역할만. 반복 기준을 가리키는 곳은 모두 '반복 생성 변수' + `?`(역할·카테고리·채널을 반복해서 만들 때 쓰는 변수), '자동으로 채우는 값'·'기수 정보'도 '시스템 변수' + `?`. 항목 편집 쪽 '여러 개 만들기' 스위치는 FD-6e-2에서 '하나만 | 여러 개' 선택으로 바꾼다.

## 검증
- `npm run lint`, `format:check`, `typecheck`, `npm test`(649개), `build`, `e2e`(60개) 통과.

## 확인용 목데이터
- 개발 DB를 그대로 쓴다: 디스코드 › 서버 템플릿 › 템플릿 조회(정보 탭) · [수정] › 미리보기, 디스코드 › 서버 › 헬스케어 7기 서버 › 템플릿 › [템플릿 적용] › 값 입력.

## 남은 작업
- FD-6e-2 하나만 / 여러 개를 먼저 고르고 차례로 나타나는 편집.
