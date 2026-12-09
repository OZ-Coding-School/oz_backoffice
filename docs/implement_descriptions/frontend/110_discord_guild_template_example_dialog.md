# 110. FD-6j [예시 값 바꾸기] 창의 기수·그룹 입력, 그룹 목록은 기본값

- 상태: 완료
- 관련 PR: #303
- 관련 결정: `docs/decisions.md` F154 (F140 보완), F155 (F143 보완), F156 (F134·F149 보완), F157 (F153 보완), F158, F159, F160, F161, F162
- 관련 계획: `docs/implement_plans/discord_frontend.md` FD-6j
- 이전 기록: [109. FD-6i 그룹 역할 설정 하나로](109_discord_guild_template_group_role_settings.md)

## 배경
서버 템플릿 위저드 미리보기의 [예시 값 바꾸기] 창에서 예시 기수 드롭다운은 과정·기수가 많아지면 너무 길어지고, 그룹 목록은 줄마다 쓰는 글 상자라 다른 화면(그룹 정보 단계·적용 위저드)과 입력 방식이 달랐다(사용자 피드백).

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `features/admin-discord/components/guild-template-preview.tsx` | 예시 기수는 공용 `CohortChooser`(field, `allLabel` '기수 없이 …', `remember={false}`), 그룹 목록은 번호 · 입력 · 빼기 줄 + [+ 값 추가](최대 `MAX_GROUPS`, 값 `VALUE_LIMIT`), [펼쳐 보기]에서 빈 값은 뺀다 |
| `features/admin-discord/guild-templates.test.tsx` | 기수 없이 고르기를 두 칸 선택기로, 그룹형 창에서 빼기·[값 추가] 후 펼쳐 보기 요청의 `groups` |

## 그룹 목록을 '기본값'으로 (F155)
사용자 피드백: 반 이름·팀명 목록은 예시가 아니라 적용할 때 미리 채워지고 고칠 수 있는 기본값이다.

| 파일 | 내용 |
| --- | --- |
| `components/guild-template-group-editor.tsx` | 제목 '반 이름 목록 n/20', 도움말 '적용할 때 미리 채워지고 고칠 수 있어요', 만들어질 역할 설명 '기본값으로 총 N개' |
| `components/guild-template-sheet.tsx`, `guild-template-tabs.tsx`, `guild-template-roles-editor.tsx`, `guild-template-channels-editor.tsx`, `guild-templates.ts`, `guild-template-draft.ts` | '예시 그룹'·'예시 N개'·오류 문구를 '기본'으로, 역할 상세 '예시 이름' → '만들어질 이름' |
| `components/guild-template-apply-wizard.tsx` | 그룹 목록 설명 '템플릿의 기본값으로 채워 두었어요' |
| 백엔드 `domain/guild_templates.py`, `presentation/guild_template_router.py` | 구성 오류 문구·API 설명 '기본 그룹 목록' (생성 타입 다시 생성) |

## 카테고리·채널 단계 (F156)
| 파일 | 내용 |
| --- | --- |
| `components/guild-template-channels-editor.tsx` | 설명 줄·개수 줄 제거, 카테고리·채널 개수 한도로 추가 버튼을 숨기거나 가득 찬 카테고리를 막지 않음(서버 구성 오류로만), 트리 섹션 '공통 카테고리 및 채널'·'그룹 카테고리 및 채널' |
| `components/guild-template-tabs.tsx` | 조회 패널 채널 탭 섹션 이름 같게 |
| `guild-template-draft.ts` | 쓰지 않는 `MAX_CATEGORIES`·`MAX_CHANNELS`·`MAX_CHANNELS_PER_CATEGORY` 삭제 |

## 역할 단계 (F157)
| 파일 | 내용 |
| --- | --- |
| `components/guild-template-roles-editor.tsx`, `guild-template-tabs.tsx` | 그룹형 맨 위 설명·소제목 아래 설명 줄 제거(제목만), '그룹 역할 설정' 옆 `?` 도움말 |
| `guild-templates.ts` | `groupRoleHelp(variable)` 도움말 문구 |
| `components/guild-template-roles-editor.tsx`, `guild-template-channels-editor.tsx` | 역할·그룹 역할·@everyone·카테고리·채널 편집 머리 제거, '기본 정보'부터, [빼기]는 기본 정보 제목 줄 오른쪽 (F158) |

## 설명 문구 정리 (F159)
위저드(역할·카테고리·채널·그룹 정보·유형·값 넣기·예시 값 창), 조회 패널, 적용 탭·위저드에서 항상 보이는 설명 줄을 없애고 필요한 것만 `?` 도움말로 옮겼다. 쓰지 않게 된 `MAX_ROLES` 삭제.

## 그룹 역할 미리보기·항목 구분 (F160)
'만들어질 그룹 역할' → '그룹 역할 미리보기'. 카테고리·채널·그룹 역할의 '만드는 개수' → '구분', 값은 `groupScopeText()`(`guild-templates.ts`)로 '그룹 카테고리'·'공통 채널'처럼 짧게, 설명은 `?`(`GROUP_SCOPE_HELP`)로(위저드·조회 패널). 기본 템플릿 조회 패널에서는 줄을 뺐다.

## 트리 구분선 없앰 (F161)
공통 카테고리 안 그룹마다 채널 앞의 구분선(`TreeGroupDivider`)을 지웠다(위저드·조회 패널).

## 목록 칸 (F162)
`guild-templates-page.tsx` 표 칸을 템플릿 · 유형(`GuildTemplateKindBadge`) · 적용 가능한 과정 · 구성 · 적용 기수 · 수정일로 바꿨다.

## 주요 결정
- F155: [예시 값 바꾸기] 창은 미리보기에만 쓰므로 '예시' 그대로(사용자).
- F154: 기존 공용 선택기·줄 입력 패턴을 그대로 쓴다.

## 검증
- `lint`, `format:check`, `typecheck`, `test`(656개), `build` 통과. `e2e`(60개) 통과.
- 개발 DB 헬스케어 수준별 학습 템플릿 미리보기에서 라이트·다크 캡처(창 · 기수 선택기).
- F155~F162 반영 후 다시 `lint`, `format:check`, `typecheck`, `test`(656개), `build`, `e2e`(60개) 통과. 목록·위저드 각 단계 라이트·다크 캡처로 확인.
- 사용자 확인 후 병합.

## 남은 작업
- 서버 템플릿 전체 피드백 → 최종 Figma(라이트·다크) → FD-7 대시보드.
