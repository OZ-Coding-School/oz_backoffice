# 115. 운영진 멘티 단건 조회 (FE-20 선행)

- 상태: PR 진행 중
- 관련 PR: (작성 예정)
- 관련 결정: `docs/decisions.md` A117, F100·F101
- 이전 기록: [114. 운영진 팀 단건 조회 (BE-3z3)](114_admin_team_detail.md)

## 배경
1:1 멘토링 상세(F101)는 별도 페이지로 열리고, 머리에 이름·수강 상태·소속 팀·1:1 계좌·건수를 보여 준다. 멘티 목록 API는 페이지만 있고 학사 수강생 상세는 학사 권한이 필요해, 사용자가 멘티 단건 API를 추가하기로 했다.

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `mentoring/application/mentee_queries.py` | `get(cohort_id, student_id)`: 그 기수 명단의 멘티, 다른 기수·원천에서 삭제된 등록은 404 `student_not_found`. `CohortRoster`에 `get_many` |
| `mentoring/presentation/mentee_router.py` | `GET /admin/cohorts/{cohort_id}/mentoring/mentees/{student_id}` → `MenteeResponse`(목록 항목과 같은 응답, `mentoring.request.read`) |
| 테스트 | API: 목록 항목과 같은 응답, 다른 기수·원천 삭제 404, 수강생 403. 단위 테스트 가짜 명단에 `get_many` |
| 프론트 `openapi.json`·`schema.gen.ts` | 생성 타입 갱신 |

## 주요 결정
- A117: 목록 항목과 같은 응답, 같은 권한.

## 검증
- 백엔드: ruff, mypy(src·tests), lint-imports, pytest 982개 통과.

## 남은 작업
- BE 예약 목록 보완(A118), 화면 PR 3개(F102).
