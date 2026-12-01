# 124. 정산 명세 항목에 예약 id (BE-8a, F110 선행)

- 상태: 완료
- 관련 PR: (PR 번호 기록 예정)
- 관련 결정: `docs/decisions.md` A125, F110
- 이전 기록: [123. 운영진 홈 처리할 일 API (BE-7a, FE-14b 선행)](123_admin_home_api.md)

## 배경
정산서 패널의 명세 항목을 누르면 그 세션의 예약 패널로 바꿔 보여 주기로 했다(F110). 예약 패널은 신청(예약) id로 열리는데 명세 항목 응답에는 세션 id만 있었다.

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `mentoring/presentation/settlement_router.py` | `SettlementItemResponse.request_id` (세션의 신청 id, 세션이 없으면 null). 운영진·멘토 정산 상세 공통 |
| 프론트 | `openapi.json`·`schema.gen.ts` 갱신, 멘토 정산 테스트 픽스처에 `request_id` |
| 테스트 | 정산 API 테스트에서 명세 항목의 `request_id`가 그 신청인지 확인 |

## 주요 결정
- A125.

## 발견한 문제와 해결
- 없음.

## 검증
- ruff, mypy(src·tests), lint-imports, pytest 997개 통과. 프론트 typecheck 통과. CI 통과 후 병합.

## 남은 작업
- 제자리 패널 화면(F110).
