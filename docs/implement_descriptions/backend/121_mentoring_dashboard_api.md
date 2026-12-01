# 121. 멘토링 대시보드 집계 API (BE-6a, FE-23 선행)

- 상태: 완료
- 관련 PR: (PR 생성 후 기록)
- 관련 결정: `docs/decisions.md` A122, F106
- 이전 기록: [120. 정산 목록 합계가 0으로 보이던 문제 수정](120_settlement_list_totals.md)

## 배경
운영진 멘토링 대시보드(FE-23)는 기존 멘토링 툴의 '진행 현황'(요약·멘토별 건수·월 달력)에 시간 계좌 사용률을 더한다. 기존 툴은 브라우저에서 모든 세션을 받아 집계했지만 서버 집계 API 하나로 옮겼다(A122).

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `access/domain/catalog.py` | 새 권한 `mentoring.dashboard.read`(멘토링 · 대시보드 · 조회, 기수 범위). 개발 시드 직위 묶음(조교 이상)에도 넣음 |
| `mentoring/domain/dashboard.py` | `StatusCounts`(예정(진행 중 포함)·완료·노쇼·취소, 합계는 취소 제외, 완료율 = 완료 ÷ 합계 반올림), `build_dashboard`(요약·미제출·멘토별(배정 멘토는 0도, 누적 많은 순)·KST 날짜별), `balance_totals`(1:1·팀 계좌 합계) |
| `mentoring/domain/repositories.py`, `infrastructure/repositories.py` | 세션 `list_started_between`(기간 시작 세션, 모든 상태)·`count_active_by_mentor`(기수 멘토별 누적, 취소 제외, GROUP BY 한 번), 계좌 `list_by_cohort` |
| `mentoring/application/dashboard_queries.py` | 그 달 세션·기수 누적·그 달에 걸친 배정·지금 승인 대기 수·기수 계좌를 모아 집계 |
| `mentoring/presentation/dashboard_router.py` | `GET /admin/cohorts/{id}/mentoring/dashboard?month=YYYY-MM` → `summary`·`mentors`(실명·표시 이름)·`days`(세션 있는 날짜)·`one_on_one`·`team` |
| 테스트 | 도메인(상태 칸·완료율, 멘토 정렬·0 행, KST 날짜, 미제출, 계좌 합계), API(403·422, 요약·멘토·날짜·계좌, 배정이 없는 달), 권한 수 |
| 프론트 | 생성 타입 갱신 |

## 검증
- ruff, mypy(src·tests), lint-imports, pytest 992개(통합 포함) 통과.
- 개발 DB 헬스케어 8기 11월: 세션 11건(예정 2·완료 7·노쇼 2), 완료율 64%, 대기 예약 1, 미제출 2, 멘토 2명, 날짜 10일.

## 남은 작업
- FE-23 대시보드 화면, FE-14b 운영진 홈.
