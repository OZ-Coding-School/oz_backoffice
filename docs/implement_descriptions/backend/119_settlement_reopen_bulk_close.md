# 119. 정산 다시 열기·일괄 마감 (BE-5b, FE-22 선행)

- 상태: PR 진행 중
- 관련 PR: (PR 생성 후 기록)
- 관련 결정: `docs/decisions.md` A120, A121
- 이전 기록: [118. 정산 계산을 기존 툴에 맞춤 (BE-5a, FE-22 선행)](118_settlement_legacy_calc.md)

## 배경
정산을 세션 시작 월 기준으로 바꾸면서(A120), 마감 뒤 늦게 기록된 세션을 넣으려면 마감한 정산을 다시 열어야 한다. 기존 툴처럼 기수·월 단위로 한 번에 확정하는 흐름도 필요해 정산서 일괄 마감을 더한다(A121).

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `mentoring/domain/settlement.py` | `MentoringSettlement.reopen()`: 마감한 정산만 DRAFT로(아니면 `settlement_not_closed`) |
| `mentoring/application/settlement_service.py` | `reopen(reason)`: 사유 1~300자(`invalid_reopen_reason`), 감사 로그 `mentoring.settlement.reopen`(`after.reason`). `close_many(ids, confirm)`: 중복 제거, 이미 마감은 건너뜀(`already_closed`), 고른 정산서들의 그 달 미제출을 모아 경고, 확인하면 한 트랜잭션으로 모두 마감(정산서마다 감사 로그). 빈 목록은 `settlement_ids_required` |
| `mentoring/presentation/settlement_router.py` | `POST …/settlements/close` `{settlement_ids, confirm}` → `CloseManyResponse{applied, settlements, already_closed, unrecorded}`, `POST …/settlements/{id}/reopen` `{reason}` → 정산서 요약. 권한 `mentoring.settlement.close`. 미제출 응답에 `mentor_id` 추가 |
| 테스트 | 도메인(다시 열기 전이), 서비스(사유 검사·감사 로그·멘토 화면 숨김·다시 집계에 늦은 기록 포함, 일괄 마감 경고·확인·건너뜀·빈 목록·다른 기수), API(권한 403·사유 422·두 번 열기·일괄 마감 경고/확인/건너뜀) |
| 프론트 | 생성 타입 갱신 |

## 주요 결정
- A121: 다시 열기는 마감 권한 + 사유 필수(언제든), 일괄 마감은 미제출을 모아 경고 후 확인하면 모두 마감.

## 발견한 문제와 해결
- 없음.

## 검증
- ruff, mypy(src·tests), lint-imports, pytest 988개(통합 포함) 통과.

## 남은 작업
- FE-22a 정산 목록·집계·일괄 마감·다시 열기(+계약 화면 노쇼 금액 선택 칸), FE-22b 정산서 상세·CSV.
