# 116. 운영진 예약(신청) 목록 보완 (FE-21 선행)

- 상태: 완료
- 관련 PR: (작성 예정)
- 관련 결정: `docs/decisions.md` A118, F102
- 이전 기록: [115. 운영진 멘티 단건 조회 (FE-20 선행)](115_admin_mentee_detail.md)

## 배경
사용자가 기수 전체 신청·세션 관리를 '예약 관리' 하나로 합치기로 했다(F102). 예약 한 줄에 세션 상태까지 보여 주고, 상태 탭 건수·기록 미제출 탭·검색·종류 필터가 필요한데 운영진 신청 목록에는 상태 1개·멘토·수강생·팀 필터만 있었다.

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `mentoring/domain/request.py` | `RequestQuery`(statuses·mentor_id·student_id·team_id·kind·q·unrecorded_before·limit·offset) |
| `mentoring/domain/repositories.py` | `list_by_cohort(cohort_id, query)`, `count_by_cohort(cohort_id, query, unrecorded_before)` → (상태별 건수, 기록 미제출 건수) |
| `mentoring/infrastructure/repositories.py` | 상태·기록 미제출을 뺀 공통 조건(`_cohort_requests`: 멘토·수강생 1:1·팀·종류·신청자 이름/주제 부분 일치), 기록 미제출은 예정 시작이 지난 예정·진행 중 세션의 `request_id` 서브쿼리 |
| `mentoring/application/request_service.py` | `list_by_cohort(cohort_id, query, unrecorded=)` → `CohortRequestList`(items·total·counts·unrecorded), 기준 시각은 서비스 시계 |
| `mentoring/presentation/request_router.py` | `GET /admin/cohorts/{id}/mentoring/requests?status=&status=&kind=one|team&q=&view=unrecorded` → `AdminRequestListPage`(`counts`에 상태별 + `unrecorded`). 예약 응답의 세션 요약 `session`에 `status`·`recorded`(모든 신청 응답) |
| 테스트 | 통합: 조건 객체 + 종류 필터. API: 기록 미제출 보기·건수, 세션 상태·기록 여부(기록 전후), 종류·검색(주제·신청자 이름)·상태 여러 개, 건수는 검색을 따름 |
| 프론트 | 생성 타입 갱신, 세션 요약을 쓰는 테스트 데이터에 `status`·`recorded`, 학사 수강생 최근 활동 호출의 `status`를 배열로 |

## 주요 결정
- A118: 건수는 상태·기록 미제출 조건과 무관하고 나머지 필터(멘토·종류·검색 등)는 따른다.

## 검증
- 백엔드: ruff, mypy(src·tests), lint-imports, pytest 982개 통과.
- 프론트: typecheck, lint, vitest 443개 통과.

## 남은 작업
- 화면 PR 3개(F102): 메뉴 이름·예약 패널·팀 상세 예약 탭 → 1:1 멘토링 → 예약 관리.
