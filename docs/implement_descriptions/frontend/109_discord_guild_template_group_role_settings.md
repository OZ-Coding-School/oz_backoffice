# 109. FD-6i 그룹 역할 설정 하나로 (DB-9m 화면)

- 상태: PR 진행 중
- 관련 PR: (PR 번호)
- 관련 결정: `docs/decisions.md` F153 (F151·F152 변경), G40
- 관련 계획: `docs/implement_plans/discord_frontend.md` FD-6i
- 이전 기록: [108. FD-6g-2 조회 패널 그룹별 역할 설정·적용 위저드 새 그룹 역할 설정](108_discord_guild_template_group_overrides_view_apply.md)
- 백엔드 기록: [backend/169](../backend/169_discord_guild_template_remove_group_overrides.md)

## 배경
역할마다 '기본값 따름 / 따로 설정'을 고르는 구성이 너무 복잡하다는 피드백. '새 그룹 기본값'을 '그룹 역할 설정'으로 부르고 설정은 거기서만 바꾼다. 적용할 때 더한 팀·반도 그 설정을 따른다.

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `components/guild-template-roles-editor.tsx` | '그룹 역할 설정'(이름 규칙과 설정 · 모든 그룹이 따름) 목록만 고를 수 있고, '만들어질 그룹 역할'은 보기만(예시 그룹마다 펼친 이름) |
| `components/guild-template-tabs.tsx` | 조회 패널 역할 탭도 같은 이름·보기만, '따로' 표시 제거 |
| `components/guild-template-apply-wizard.tsx`, `guild-template-apply.ts` | 값 입력의 [역할 설정]·창 제거, 요청 `group_overrides` 제거 |
| `components/guild-template-group-roles-dialog.tsx` | 삭제 |
| `guild-template-draft.ts`, `guild-templates.ts`, `components/guild-template-group-editor.tsx` | 그룹별 설정 타입·도우미·그룹 값 바꿀 때 설정 옮기기 제거 |
| 테스트 | 그룹별 설정 테스트 제거, 이름 '그룹 역할 설정 목록', 만들어질 그룹 역할은 버튼 없이 목록 |

## 주요 결정
- F153 (사용자): 워딩 '그룹 역할 설정', 설정은 여기서만, 만들어질 역할은 개별 수정 불가, 적용 위저드 [역할 설정] 없앰.

## 검증
- `lint`, `format:check`, `typecheck`, `test`(655개), `build`, `e2e`(60개) 통과.

## 남은 작업
- 서버 템플릿 전체 피드백 → 최종 Figma(라이트·다크) → FD-7 대시보드.
