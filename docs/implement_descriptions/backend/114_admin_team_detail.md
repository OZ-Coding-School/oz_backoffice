# 114. 운영진 팀 단건 조회 (BE-3z3)

- 상태: PR 진행 중
- 관련 PR: (작성 예정)
- 관련 결정: `docs/decisions.md` A116, F99
- 이전 기록: [113. 새 사람의 멘토는 계약 완료 때 (BE-4f)](113_mentor_on_sign.md)

## 배경
FE-19c 팀 상세(F99)는 별도 페이지로 열린다. 머리에 팀 이름·담당 멘토·요약 숫자를 보여 줘야 하는데 팀 하나를 조회하는 API가 없었다. 사용자가 기수 팀 목록에서 고르는 대신 단건 API를 추가하기로 했다.

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `mentoring/application/team_service.py` | `get(cohort_id, team_id)`: 그 기수의 팀, 아니면 404 `team_not_found` |
| `mentoring/presentation/team_router.py` | `GET /admin/cohorts/{cohort_id}/mentoring-teams/{team_id}` → `AdminTeamResponse`(목록 항목과 같은 응답, `mentoring.team.read`) |
| `tests/api/test_mentoring_teams.py` | 목록 항목과 같은 응답, 다른 기수 404, 수강생 403 |
| 프론트 `openapi.json`·`schema.gen.ts` | 생성 타입 갱신 |

## 주요 결정
- A116: 목록 항목과 같은 응답, 같은 권한, 다른 기수 팀은 404.

## 검증
- 백엔드: ruff, mypy(src·tests), lint-imports, pytest 982개 통과.

## 남은 작업
- FE-19c-1 팀 상세 페이지·팀원·시간 계좌 탭, FE-19c-2 신청·세션·채팅 탭.
