# 118. 정산 계산을 기존 툴에 맞춤 (BE-5a, FE-22 선행)

- 상태: PR 진행 중
- 관련 PR: (PR 생성 후 기록)
- 관련 결정: `docs/decisions.md` A120 (M29·M30·A55·A109 변경)
- 이전 기록: [117. 수강생 내 예약 보기 (F103 선행)](117_me_reservation_views.md)

## 배경
FE-22 정산 관리 전에 기존 멘토링 툴(`prev_tools/mentor`의 `buildSettlementSheet`)과 현재 정산(P14)을 비교했다. 사용자가 정산 계산을 기존 툴에 맞추기로 했다(A120). 계약 단가(A110)와 30분 단위 진행 시간(A53)은 그대로 둔다. 다시 열기·일괄 마감은 BE-5b에서 한다.

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `mentoring/domain/settlement.py` | `hourly_amount`(시급 × 분 / 60 반올림, 0.5 올림), `session_amount`(명세 참고 금액, 반올림), `no_show_amount`(계약 고정 금액, 없으면 단가의 절반 반올림). 정산서 `total_amount`는 **같은 시급끼리 분을 모아 한 번에 반올림** + 회당·노쇼 금액 |
| `mentoring/domain/assignment.py`, `application/contract_basis.py` | `AssignmentTerms.no_show_pay_amount`가 비어도 정산 조건으로 인정 |
| `mentoring/application/settlement_service.py` | 집계 대상은 **그 달(KST)에 시작한** 기록된 세션(`list_settleable(since, before)`), 마감 전 미제출 경고도 그 달 세션만(`list_unrecorded(since=)`). 노쇼 명세는 `no_show_amount` |
| `mentoring/domain/repositories.py`, `infrastructure/repositories.py` | 세션 목록에 시작 시각 하한 `since` |
| `educator/domain/entities.py` | 멘토 계약의 노쇼 금액은 선택(정산 시간 기준만 필수) |
| `migrations/models/39_…_contract_no_show_optional.py`, DBML | `check_contract_mentor_terms`: 멘토가 아니면 노쇼 금액 없음, 멘토는 비어도 됨 |
| API 설명 | 계약·배정 응답의 노쇼 금액 설명(비우면 단가의 절반). 프론트 생성 타입 갱신 |
| 테스트 | 반올림 경계(166.5 → 167), 노쇼 고정/절반, 같은 시급 묶음 반올림(16667×3=50001 → 총액 50000), 노쇼 금액 없는 계약의 노쇼 15000, 늦게 기록된 세션은 시작 월에 남고 다음 달 정산에 안 들어감, 다른 달 미제출은 경고하지 않음, DB 제약(노쇼 금액 없는 멘토 계약 저장, 정산 시간 기준 없으면 실패), 세션 목록 하한 |

## 주요 결정
- A120: 노쇼 지급(고정 금액, 없으면 단가 절반), 세션 시작 월 귀속, 총액 한 번에 반올림, 멘토별 정산서 + 일괄 마감, PR 분할.

## 발견한 문제와 해결
- 없음.

## 검증
- ruff, mypy(src·tests), lint-imports, pytest 986개(통합 포함) 통과.
- 개발 DB에서 마이그레이션 39 upgrade → `aerich migrate` "No changes detected" → downgrade → upgrade 확인. DBML 파서 검증.

## 남은 작업
- BE-5b 다시 열기·일괄 마감, FE-22a·22b 화면.
