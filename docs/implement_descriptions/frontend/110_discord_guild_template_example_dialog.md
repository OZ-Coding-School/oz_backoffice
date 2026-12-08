# 110. FD-6j [예시 값 바꾸기] 창의 기수·그룹 입력

- 상태: PR 진행 중
- 관련 PR: (PR 번호)
- 관련 결정: `docs/decisions.md` F154 (F140 보완)
- 관련 계획: `docs/implement_plans/discord_frontend.md` FD-6j
- 이전 기록: [109. FD-6i 그룹 역할 설정 하나로](109_discord_guild_template_group_role_settings.md)

## 배경
서버 템플릿 위저드 미리보기의 [예시 값 바꾸기] 창에서 예시 기수 드롭다운은 과정·기수가 많아지면 너무 길어지고, 그룹 목록은 줄마다 쓰는 글 상자라 다른 화면(그룹 정보 단계·적용 위저드)과 입력 방식이 달랐다(사용자 피드백).

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `features/admin-discord/components/guild-template-preview.tsx` | 예시 기수는 공용 `CohortChooser`(field, `allLabel` '기수 없이 …', `remember={false}`), 그룹 목록은 번호 · 입력 · 빼기 줄 + [+ 값 추가](최대 `MAX_GROUPS`, 값 `VALUE_LIMIT`), [펼쳐 보기]에서 빈 값은 뺀다 |
| `features/admin-discord/guild-templates.test.tsx` | 기수 없이 고르기를 두 칸 선택기로, 그룹형 창에서 빼기·[값 추가] 후 펼쳐 보기 요청의 `groups` |

## 주요 결정
- F154: 기존 공용 선택기·줄 입력 패턴을 그대로 쓴다.

## 검증
- `lint`, `format:check`, `typecheck`, `test`(656개), `build` 통과. `e2e`(60개) 통과.
- 개발 DB 헬스케어 수준별 학습 템플릿 미리보기에서 라이트·다크 캡처(창 · 기수 선택기).

## 남은 작업
- 서버 템플릿 전체 피드백 → 최종 Figma(라이트·다크) → FD-7 대시보드.
