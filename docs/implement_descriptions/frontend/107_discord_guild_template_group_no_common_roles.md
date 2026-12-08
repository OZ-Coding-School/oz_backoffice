# 107. FD-6h 그룹형 템플릿 공통 역할·@everyone 없애기

- 상태: PR 진행 중
- 관련 PR: (작성 후 기록)
- 관련 결정: `docs/decisions.md` G39
- 관련 계획: `docs/implement_plans/discord_frontend.md` FD-6h
- 이전 기록: [106. FD-6g-1 서버 템플릿 역할 단계 만들어질 그룹 역할·역할마다 설정](106_discord_guild_template_expanded_roles.md), 백엔드 [168. 그룹형 템플릿 공통 역할 없음 (DB-9l)](../backend/168_discord_guild_template_group_no_common_roles.md)

## 배경
그룹이 역할을 함께 쓰는 경우는 없어서(사용자), DB-9l에서 그룹형 템플릿의 공통 역할과 @everyone 권한을 막았다. 화면에서도 추가·수정·조회를 없앤다.

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `components/guild-template-roles-editor.tsx` | 그룹형 역할 단계: [역할 추가]·공통 역할 목록·@everyone 줄 없음, 새 그룹 기본값 · 만들어질 그룹 역할만. 처음엔 그룹 역할 기본값을 고른다. 안내 "서버에 이미 있는 역할은 채널 권한에서 이름으로 골라요" |
| `guild-template-draft.ts` | `withKind`: 그룹형으로 바꾸면(추가·복제) 공통 역할과 그 역할을 쓰던 권한 줄, @everyone 권한을 뺀다 |
| `components/guild-template-tabs.tsx` | 조회 패널 역할 탭: 그룹형은 그룹 역할 섹션만 |
| `components/guild-template-sheet.tsx` | 정보 탭: 그룹형은 @everyone 권한 섹션 없음 |
| `components/guild-template-preview.tsx` | 미리보기 역할 칸: 그룹형은 @everyone 줄 없음 |
| `guild-templates.ts` | `roleCount`: 목록·패널·적용 위저드의 역할 수는 그룹형이면 그룹 하나에 만드는 역할 수(그룹 역할 + 역할 구분) |

## 주요 결정
- G39 (사용자): 그룹형은 공통 역할·@everyone 권한 없음, 화면·백엔드 모두.
- 역할 수 표시: 그룹형은 공통 역할이 0이라 '역할 0'으로 보이는 것을 막으려고, 카테고리·채널 수처럼 펼치기 전 기준(그룹 하나에 만드는 역할 수)으로 보여 준다.

## 검증
- `npm run lint`, `format:check`, `typecheck`, `npm test`(657개: 그룹형 역할 단계에 역할 추가·@everyone 없음, 조회 패널 공통 역할·@everyone 없음, `withKind`가 공통 역할·권한 줄·@everyone을 뺀다), `build`, `e2e`(60개) 통과.
- 빌드한 화면을 개발 API에 붙여(저장 요청 막음) 라이트·다크로 역할 단계·조회 패널 역할·정보 탭 확인.

## 확인용 목데이터
- 마이그레이션 53이 그룹형 템플릿을 지워서, 공통 역할 없이 다시 넣었다: '헬스케어 프로젝트 팀'(공통 공지 카테고리 권한은 서버 역할 이름 운영진·수강생), '헬스케어 스터디', '헬스케어 수준별 학습'(A반 그룹 역할 초록·따로 표시·멘션, B반 강사 빨강·따로 표시 그룹별 설정). 디스코드 › 서버 템플릿에서 조회·수정으로 확인한다.

## 남은 작업
- FD-6g-2: 조회 패널 그룹별 설정 표시·적용 위저드에서 더한 그룹의 역할 설정 (F152).
