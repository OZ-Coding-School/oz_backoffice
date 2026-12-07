# 95. FD-6d-1 서버 템플릿 등록·수정 위저드 틀·기본 정보·역할

- 상태: PR 진행 중
- 관련 PR: (작성 중)
- 관련 결정: `docs/decisions.md` F138(위저드 틀·역할 단계), F137(위저드 개편), G31·G32(여러 개 만들기·전용 역할)
- 관련 계획: `docs/implement_plans/discord_frontend.md` FD-6d
- 이전 기록: [92. FD-6b-3 채널 탭 편집](92_discord_guild_template_channels_editor.md), [94. FD-6c-2 적용 이력](94_discord_guild_template_history.md)

## 배경
서버 템플릿 추가·수정은 넓은 패널 안 탭 편집(FD-6b)이었다. 반복 기준·사용자 변수가 무엇인지 알기 어렵다는 피드백에 따라 기본 정보 → 역할 → 카테고리·채널 → 미리보기 위저드로 바꾸고(F137), 값을 넣는 방법과 여러 개 만들기를 쉬운 말로 보이게 한다. 이번 PR은 위저드 틀과 기본 정보·역할 단계다.

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `guild-template-wizard.ts` | 단계·라벨, 단계별 오류(`stepProblems`), 값 이름 바꾸기(이름·주제·전용 역할 이름까지), 여러 개 만들기 추가·수정, 항목에 여러 개 만들기 걸기/풀기(이름에 값 넣기·빼기), 쓰지 않는 값 정리, 예시 결과(앞 3개 + 총 N개), 편집 컨텍스트 |
| `components/guild-template-wizard.tsx` | `?step=` 위저드: 단계 표시(수정은 눌러 이동), 추가는 안 끝낸 단계로 되돌림, [다음 · 단계]/[이전], 미리보기 단계에서만 [생성]/[저장], 저장 안 한 변경 확인 |
| `components/guild-template-fields.tsx` | 이름 칸의 [+ 값 넣기] 창(기수 정보 · 적용할 때 물어볼 값 · 여러 개 만들기 값, 새로 만들기·고치기)과 예시 줄, 항목의 '여러 개 만들기' 스위치 + 숫자 범위·값 목록 두 줄 |
| `components/guild-template-roles-editor.tsx` | 역할 단계: 왼쪽 목록 + 오른쪽 편집, @everyone은 목록 맨 아래 고정 줄(그대로 두기 / 템플릿대로 맞추기) |
| `components/guild-template-info-editor.tsx` | 기본 정보 단계(이름·설명·과정) |
| `components/guild-template-channels-editor.tsx` | 컨텍스트를 쓰도록 맞춤(카테고리·채널 단계는 FD-6d-2에서 개편) |
| `components/step-bar.tsx` | 단계 버튼(`onSelect`) 선택 지원 |
| `components/guild-template-sheet.tsx`, `guild-templates-page.tsx`, 라우트 | 추가·수정·복제를 위저드로, 검색 파라미터 `step` |
| `components/guild-template-editor.tsx` | 삭제(예전 탭 편집) |

## 주요 결정
- F138 (사용자): `step` 파라미터, 4단계(카테고리·채널·미리보기는 다음 PR까지 기존 편집기·조회 탭), 수정도 저장은 미리보기 단계에서만, @everyone 고정 줄, 예시 값은 고른 과정의 최근 기수(코드는 고정 `OZ`), 값 관리는 [+ 값 넣기] 창 + 저장 때 자동 정리, 여러 개 만들기는 스위치 + 두 줄·이름에 자동 넣기.

## 발견한 문제와 해결
- [만들고 넣기]가 새 값을 잃음(닫힌 시점의 구성으로 덮어씀) → `setContent`가 갱신 함수를 받게 하고 넣기 다음에 값 추가.
- 폼 안 Radix Select가 빈 값·모르는 값으로 `onValueChange`를 다시 부름 → 지금 값·모르는 값은 무시.

## 검증
- `npm run lint`, `format:check`, `typecheck`, `npm test`(634개, 서버 템플릿 33개 + 위저드 도우미 7개), `build`, `e2e`(60개) 통과.

## 확인용 목데이터
- 개발 DB 서버 템플릿 6개를 그대로 쓴다: 헬스케어 기수 서버(숫자 범위 `팀`·물어볼 값 `프로젝트명`), 헬스케어 스터디(값 목록), 헬스케어 수준별 템플릿(값 목록 × 숫자 범위 조합). 디스코드 › 서버 템플릿 › [수정] 또는 [템플릿 추가].

## 남은 작업
- FD-6d-2 카테고리·채널 단계(전용 역할), FD-6d-3 미리보기 단계·조회 패널 용어, FD-6d-4 적용 위저드 개편.
