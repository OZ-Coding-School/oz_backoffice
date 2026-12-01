# 122. 대시보드 할 일·달력 멘토 필터 (BE-6b, FE-23 선행)

- 상태: 완료
- 관련 PR: (PR 생성 후 기록)
- 관련 결정: `docs/decisions.md` A123, F107
- 이전 기록: [121. 멘토링 대시보드 집계 API (BE-6a, FE-23 선행)](121_mentoring_dashboard_api.md)

## 배경
사용자가 대시보드 배치를 바꿨다(F107): 달력 위 멘토 필터, 고른 날의 일정 카드, 운영진 할 일 목록. 이를 위해 대시보드 API를 보완했다(A123).

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `mentoring/domain/dashboard.py` | `build_dashboard(day_mentor_id=)`: 달력 날짜별 수만 그 멘토로 거른다 |
| `mentoring/application/dashboard_queries.py` | `get(mentor_id=)`, `todos()`: 기록 미제출(지금 전 시작, 오래된 순), 남은 시간 부족(만료 제외, 남은 시간 < 기수 1회 진행 시간, 1:1은 수강 중만, 적은 순), 시간 미지급(1:1 허용이면 계좌 없는 수강 중 수강생, 팀 허용이면 계좌 없는 팀), 팀 미배정(팀 허용 기수의 팀 없는 수강 중 수강생), 녹화 정리 실패. 항목마다 건수 + 앞의 5개 |
| `mentoring/domain/repositories.py`, `infrastructure/repositories.py` | 세션 `list_with_failed_artifacts`(정리 실패(`FAILED`) 녹화 파일이 있는 세션, 서브쿼리) |
| `mentoring/presentation/dashboard_router.py` | `?mentor_id=`, 응답 `todos`(`unrecorded`·`low_balance`·`ungranted`·`unassigned`·`recording_failed`, 세션 항목은 예약 id 포함) |
| 테스트 | 도메인(달력 필터), 서비스(할 일 다섯 가지, 팀 비허용이면 팀 항목 없음, 만료 계좌 제외), API(할 일·필터) |
| 프론트 | 생성 타입 갱신 |

## 주요 결정
- A123: 멘토 필터는 달력만, 할 일 다섯 가지와 기준. 그날 일정 카드는 기존 운영진 세션 목록의 `mentor_id`·`from`·`to`를 쓴다(이미 있음).
- '녹화 수집 실패'는 세션의 녹화 상태 `FAILED`가 코드에서 쓰이지 않아, **정리에 실패한 녹화 파일(`mentoring_artifacts.status = FAILED`, 7일 동안 정리 못함)이 있는 세션**으로 정했다.

## 검증
- ruff, mypy(src·tests), lint-imports, pytest 994개(통합 포함) 통과.
- 개발 DB 헬스케어 8기: 미제출 2, 시간 미지급 30, 팀 미배정 19.

## 남은 작업
- FE-23 대시보드 화면.
