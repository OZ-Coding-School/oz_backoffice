# 73. 운영진 멘토링 화면 주소를 메뉴 단계로 (F108)

- 상태: 완료
- 관련 PR: #214
- 관련 결정: `docs/decisions.md` F108 (F90·F91의 `/admin/cohorts/{id}/…` 주소 변경)
- 이전 기록: [72. 멘토링 › 대시보드 (FE-23)](72_mentoring_dashboard.md)

## 배경
운영진 화면 주소가 메뉴 중심(`/admin/academy/students`, `/admin/org/employees` …)과 리소스 중심(`/admin/cohorts/{id}/mentoring/teams`)으로 섞여 있었다. 사용자가 메뉴 단계로 맞추기로 했다(F108). 리소스 중심인 곳은 멘토링 모듈뿐이라 그 화면만 바꿨다.

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `routes/_staff/admin/mentoring/{dashboard,teams,teams_.$teamId,one-on-one,one-on-one_.$studentId,reservations,settings}.tsx` | 기수를 `?cohort=`로 받는다. 없으면 `beforeLoad`에서 기억한 기수(없으면 담당 기수 중 첫 기수)로 넘기고, 고를 기수가 없으면 '담당 기수 없음' 안내 |
| `routes/_staff/admin/cohorts/` | 삭제 (예전 주소는 넘기지 않음) |
| `features/admin-mentoring/cohort-search.ts` | `cohort` 검색 값 검증 `cohortOf`, 기본 기수 `fallbackCohortId` |
| `features/admin-mentoring/components/*` | 링크·이동을 `to="/admin/mentoring/…" search={{ cohort, … }}`로 |
| `features/staff/current-cohort.ts`, `components/cohort-picker.tsx` | 현재 기수는 `/admin/mentoring/…`의 `cohort` 값. 기수를 바꾸면 같은 메뉴로, 상세(팀·수강생)면 그 메뉴 목록으로 (`cohortSwitchPath`) |
| `features/staff/nav.ts` | 메뉴 활성 판정에서 `/admin/cohorts` 규칙 삭제 |
| 테스트 | 화면 테스트·E2E 주소를 새 형식으로, 기수 전환 테스트에 `cohort` 값 확인과 상세 → 목록 경로 단위 테스트 추가 |

## 주요 결정
- F108: `/admin/mentoring/{메뉴}?cohort={기수}`, 상세는 `/admin/mentoring/teams/{id}?cohort=`·`/one-on-one/{id}?cohort=`, 예전 주소는 없앤다.
- 백엔드 API 경로(`/api/v1/admin/cohorts/{id}/…`)는 그대로 둔다.

## 발견한 문제와 해결
- 테스트 주소를 일괄로 바꿀 때 E2E 모킹의 API 경로까지 바뀌어 되돌렸다(API 경로 변경 없음을 diff로 확인).

## 검증
- lint, format:check, typecheck, vitest 465개(UTC·Asia/Seoul), build, E2E 59개 통과, CI 통과.
- 사용자 확인 후 병합. 다른 모듈은 이미 메뉴 단계이고, 상세를 페이지(탭 있는 상세, F99)와 패널(F68)로 여는 방식은 그대로 두기로 했다.

## 남은 작업
- FE-14b 운영진 홈(처리할 일), Figma 갱신(대시보드, 멘토링 주소).
