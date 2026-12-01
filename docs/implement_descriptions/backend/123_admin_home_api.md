# 123. 운영진 홈 처리할 일 API (BE-7a, FE-14b 선행)

- 상태: 완료
- 관련 PR: #215
- 관련 결정: `docs/decisions.md` A124, F109
- 이전 기록: [122. 대시보드 할 일·달력 멘토 필터 (BE-6b, FE-23 선행)](122_mentoring_dashboard_todos.md)

## 배경
운영진 홈은 처리할 일(F106)로 정했고, 사용자가 항목과 범위를 정했다(F109): 가입 승인 대기 · 멘토링 할 일(담당 진행 중 기수 전체) · 계약 할 일 · 정산 마감 대기, 건수만 + 해당 화면 링크. 여러 기수·컨텍스트를 모아야 해서 홈 API 하나로 만든다(A124).

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `access/application/admin_home.py` | 홈 결과 타입(`AdminHome`, 섹션별)과 `AdminHomeReader` 프로토콜 |
| `access/presentation/admin_home_router.py` | `GET /admin/home` 운영진만(그 밖 403 `staff_only`), 권한 없는 섹션은 `null` |
| `composition/admin_home.py` | `AdminHomeComposer`: 권한마다 범위를 보고 각 컨텍스트에서 센다. 기수 이름은 academy 카탈로그(보관 제외, A81 순서) |
| `identity/application/signup_review.py` | 가입 신청 범위 판정을 `signup_visibility`로 꺼내 목록과 홈이 같이 쓴다. `PendingSignupQueries`: 수강생·멘토 대기 건수 |
| `educator/application/contract_todos.py` | `ContractTodoQueries`: 작성 중 · 진행 중 · 곧 끝나는 계약(서명 완료·이행 중, 종료일 오늘~30일) |
| `educator/domain·infrastructure/repositories.py` | `ContractFilter.ends_between` (종료일 범위, 양 끝 포함) |
| `mentoring/application/home_todos.py` | `MentoringHomeTodos`: 기수별 할 일(대시보드 할 일 A123 + 승인 대기 예약, 모두 0이면 뺌), 정산 대기(이번 달 이전 (기수, 월)별 마감 안 한 정산서 + 집계 안 된 세션) |
| `mentoring/domain·infrastructure/repositories.py` | 세션 `unsettled_starts`(기록된 완료·노쇼 중 정산 명세에 없는 것), 정산 `count_open_by_month`(DRAFT, 월 그룹) |
| `main.py`, `api/v1.py` | `app.state.admin_home` 연결, 라우터 등록 |
| 프론트 | `openapi.json`·`schema.gen.ts` 갱신 |

## 주요 결정
- A124: 섹션별 권한(`member.approval.read`·`staff.registration.read`·`mentoring.dashboard.read`·`educator.contract.read`·`mentoring.settlement.read`), 새 권한 없음. 멘토링은 진행 중 기수만, 정산은 보관 제외 모든 기수.
- 구현 세부: 멘토 가입 대기는 목록과 같이 계약 조회 권한이 있어야 보인다(`signup_visibility`). 정산 대기는 오래된 달부터.

## 발견한 문제와 해결
- `ContractService`는 의존성이 많아 홈에서 만들기 무거워, 건수만 세는 `ContractTodoQueries`를 따로 두었다.

## 검증
- ruff, mypy(src·tests), lint-imports, pytest 997개 통과.
- 새 테스트: API(권한별 null·401·403, 기수별 할 일, 계약 30/31일 경계, 집계 전후 정산 대기), 단위(월별 정산 대기·마감 후 사라짐, 계약 상태·기간·담당 범위).
- CI 통과 후 병합 (백엔드 PR은 CI 통과 후 바로 병합).
- 쿼리 수: 진행 중 기수마다 대시보드 할 일 조회(약 10개)를 한다. 담당 진행 중 기수가 몇 개뿐이라 그대로 둔다.

## 남은 작업
- FE-14b 운영진 홈 화면.
