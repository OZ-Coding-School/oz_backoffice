# 96. FD-6d-2 서버 템플릿 위저드 카테고리·채널 단계

- 상태: PR 진행 중
- 관련 PR: (작성 중)
- 관련 결정: `docs/decisions.md` F139(카테고리·채널 단계), F137·F138(위저드), G31(여러 개 만들기·전용 역할)
- 관련 계획: `docs/implement_plans/discord_frontend.md` FD-6d
- 이전 기록: [95. FD-6d-1 서버 템플릿 등록·수정 위저드](95_discord_guild_template_wizard.md), 백엔드 [162. 카테고리 안 채널의 전용 역할 수정](../backend/162_discord_guild_template_inner_channel_own_role.md)

## 배경
FD-6d-1은 카테고리·채널 단계에 예전 편집기를 그대로 썼고, 여러 개 만들기·전용 역할은 조회만 됐다. 이번 PR은 이 단계에서 카테고리·채널마다 여러 개 만들기를 걸고, 팀마다 쓸 전용 역할을 그 자리에서 만든다(F137).

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `guild-template-wizard.ts` | `setOwnRole`(켜면 이름 미리 채움·비공개 + 전용 역할 보기·보내기 허용·따르기 끔 / 끄면 권한 줄까지 빼기), `followRepeats`(여러 개 만들기가 바뀌면 전용 역할 이름도 따라가고 모두 풀면 전용 역할 빼기) |
| `components/guild-template-channels-editor.tsx` | 단계 안내 문구, 카테고리·채널의 '여러 개 만들기' 섹션(역할 단계와 같은 스위치 + 두 줄)과 '전용 역할' 섹션(스위치·역할 이름·색·따로 표시·멘션) + '전용 역할 권한', 카테고리를 따르는 채널은 카테고리 전용 역할 안내 |
| `components/guild-template-fields.tsx` | `ItemRepeatField`의 `clearWarning`: 전용 역할이 있으면 끄기 전 확인 창 |
| `components/guild-template-roles-editor.tsx` | 역할 색·표시·멘션 줄(`RoleLookRows`)과 역할 권한(`RolePermissions`)을 꺼내 전용 역할과 함께 씀 |
| `guild-template-draft.ts` | 전용 역할 이름 확인(항목의 반복 값), 여러 개 만드는 카테고리 안 채널의 전용 역할 금지 |
| `guild-templates.ts`, `components/guild-template-tabs.tsx` | 하나만 만드는 카테고리 안 채널의 전용 역할도 전용 역할 목록·조회 역할 탭에 넣음(백엔드 #282와 같은 규칙) |

## 주요 결정
- F139 (사용자): 전용 역할을 켜면 이름을 항목 이름으로 미리 채우고 권한을 자동으로 넣는다. 전용 역할이 있는 항목의 여러 개 만들기를 끄면 확인 창.
- 사용자: 카테고리 안 채널의 전용 역할이 적용 때 빠지는 백엔드 버그는 백엔드를 먼저 고친다(#282).

## 검증
- `npm run lint`, `format:check`, `typecheck`, `npm test`(641개, 서버 템플릿 37개 + 위저드 도우미 10개), `build`, `e2e`(60개) 통과.

## 확인용 목데이터
- 개발 DB 서버 템플릿을 그대로 쓴다: 헬스케어 기수 서버·헬스케어 수준별 템플릿(여러 개 만드는 카테고리의 전용 역할), 헬스케어 스터디(하나만 만드는 카테고리 안의 여러 개 만드는 채널 + 전용 역할). 디스코드 › 서버 템플릿 › [수정] › 카테고리·채널.

## 남은 작업
- FD-6d-3 미리보기 단계·조회 패널 용어, FD-6d-4 적용 위저드 개편.
