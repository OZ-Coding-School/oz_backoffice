# 117. 수강생 내 예약 보기 (F103 선행)

- 상태: 완료
- 관련 PR: (작성 예정)
- 관련 결정: `docs/decisions.md` A119, F103
- 이전 기록: [116. 운영진 예약(신청) 목록 보완 (FE-21 선행)](116_admin_request_list_filters.md)

## 배경
사용자가 수강생 메뉴 '신청 내역'·'진행 기록'을 '내 예약' 하나로 합치기로 했다(F103). 탭이 다가오는·승인 대기·지난 멘토링·취소/반려라 세션 상태 기준 보기와 보기별 건수가 필요하다.

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `mentoring/domain/request.py` | `ReservationView`(upcoming·pending·past·closed) |
| `mentoring/domain/repositories.py`, `infrastructure/repositories.py` | `list_reservations`·`count_reservations`. pending·closed는 신청 상태로(최신 신청 순), upcoming·past는 세션(예정·진행 중 / 완료·노쇼)을 시작 시각으로 정렬·잘라 신청을 불러온다(세션 → 신청 한 방향 관계) |
| `mentoring/application/request_service.py` | `list_mine(view=)` → `MyRequestList`(+ `view_counts`) |
| `mentoring/presentation/request_router.py` | `GET /me/mentoring/requests?view=` → `MyRequestListPage`(`view_counts`), 기존 `status`·`counts` 유지 |
| 테스트 | API: 확정·예정이면 다가오는, 기록 뒤 지난 멘토링, 승인 대기, 취소 → 취소·반려, 보기별 건수. 가짜 리포지토리 |
| 프론트 | 생성 타입 갱신 |

## 주요 결정
- A119: 보기 네 개와 정렬, 건수는 본인 1:1 + 소속 팀 예약.

## 검증
- 백엔드: ruff, mypy(src·tests), lint-imports, pytest 982개 통과. 프론트 typecheck 통과.

## 남은 작업
- 화면: 수강생 '내 예약' 목록·상세(F103).
