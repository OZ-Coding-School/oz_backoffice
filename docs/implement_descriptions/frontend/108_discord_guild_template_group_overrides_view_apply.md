# 108. FD-6g-2 조회 패널 그룹별 역할 설정·적용 위저드 새 그룹 역할 설정

- 상태: PR 진행 중
- 관련 PR: (작성 후 기록)
- 관련 결정: `docs/decisions.md` F152, F151, G38
- 관련 계획: `docs/implement_plans/discord_frontend.md` FD-6g-2
- 이전 기록: [107. FD-6h 그룹형 템플릿 공통 역할·@everyone 없애기](107_discord_guild_template_group_no_common_roles.md), [106. FD-6g-1 역할 단계 만들어질 그룹 역할](106_discord_guild_template_expanded_roles.md)

## 배경
FD-6g-1에서 위저드 역할 단계로 예시 그룹마다 역할을 따로 설정하게 했다. 조회 패널에서도 그 설정을 보이고, 적용할 때 템플릿에 없는 그룹을 더하면 그 그룹의 역할도 따로 정하게 한다(DB-9k `group_overrides`).

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `components/guild-template-tabs.tsx` | 조회 패널 역할 탭 그룹 역할 섹션을 위저드와 같이 '새 그룹 기본값' · '만들어질 그룹 역할'(예시 그룹마다, 따로 둔 역할은 '따로')로. 만들어질 역할을 고르면 그룹·역할 구분·설정(기본값 따름/따로 설정)과 그 역할의 색·표시·멘션·권한 |
| `components/guild-template-group-roles-dialog.tsx` | 적용 위저드 [역할 설정] 창: 왼쪽 그 그룹의 역할(그룹 역할 · 역할 구분), 오른쪽 고른 역할 설정. [저장]해야 입력에 넣는다 |
| `components/guild-template-apply-wizard.tsx` | 값 입력 단계: 템플릿에 없는 그룹 줄에만 [역할 설정](따로 둔 그룹은 '따로'), 그룹 값을 고치면 설정이 따라가고 뺀 그룹의 설정은 지운다, 안내 문구 |
| `guild-template-apply.ts` | `ApplyInputs.overrides`, `isNewGroup`, 요청 `group_overrides`는 템플릿에 없고 목록에 남은 그룹만 |
| `components/guild-template-roles-editor.tsx` | 만들어질 역할 편집을 공용 `RoleOverrideFields`로 꺼내 역할 단계·[역할 설정] 창이 함께 쓴다 |

## 주요 결정
- F152 (사용자): 조회 패널은 위저드와 같은 목록, 적용 위저드는 값 입력 단계 그룹 줄의 [역할 설정].

## 검증
- `npm run lint`, `format:check`, `typecheck`, `npm test`(660개: 조회 패널 만들어질 역할·따로 설정, 적용 [역할 설정] → 저장 → 이름 고치면 따라감 → 미리보기 요청 `group_overrides`, 요청 본문 거르기), `build`, `e2e`(60개) 통과.
- 빌드한 화면을 개발 API에 붙여(저장·미리보기 요청 막음) 라이트·다크로 조회 패널 역할 탭, 적용 위저드 값 입력·[역할 설정] 창 확인.

## 확인용 목데이터
- '헬스케어 수준별 학습' 템플릿(FD-6h에서 다시 넣음)에 A반 그룹 역할·B반 강사 그룹별 설정이 있다. 디스코드 › 서버 템플릿 › 역할 탭에서 '따로'를, 서버 'OZ.NEXT - TEST'(헬스케어 7기) › 템플릿 › [템플릿 적용]에서 'C반'처럼 템플릿에 없는 반을 넣어 [역할 설정]을 확인한다. 실제 적용은 하지 않는다.

## 남은 작업
- 서버 템플릿 기능 전체 피드백 → 최종 Figma(라이트·다크) → FD-7 대시보드.
