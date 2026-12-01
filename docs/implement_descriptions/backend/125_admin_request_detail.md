# 125. 운영진 예약 단건 조회 (BE-8a2, F110 선행)

- 상태: 완료
- 관련 PR: (PR 번호 기록 예정)
- 관련 결정: `docs/decisions.md` A127, F110
- 이전 기록: [124. 정산 명세 항목에 예약 id (BE-8a, F110 선행)](124_settlement_item_request.md)

## 배경
다른 메뉴(대시보드·정산)에서 예약 패널을 제자리로 열기로 했다(F110). 예약 패널은 예약 관리 목록에서 찾은 항목으로만 열려, 운영진이 id로 예약 하나를 읽는 API가 필요했다.

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `mentoring/application/request_service.py` | `get_in_cohort`: 그 기수 수강생의 신청만, 아니면 404 `request_not_found` |
| `mentoring/presentation/request_router.py` | `GET /admin/cohorts/{cohort_id}/mentoring/requests/{request_id}` (`mentoring.request.read` 기수 범위, 목록 항목과 같은 `AdminRequestResponse`) |
| 프론트 | `openapi.json`·`schema.gen.ts` 갱신 |
| 테스트 | 목록 항목과 같은 응답, 다른 기수 주소·없는 id 404, 수강생 403 |

## 주요 결정
- A127.

## 발견한 문제와 해결
- 없음.

## 검증
- ruff, mypy(src·tests), lint-imports, pytest 997개 통과. CI 통과 후 병합.

## 남은 작업
- 제자리 패널 화면(F110).
