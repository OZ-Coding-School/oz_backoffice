# 67. 수강생 '내 예약' (F103)

- 상태: 완료
- 관련 PR: #202
- 관련 결정: `docs/decisions.md` F103, A119
- 이전 기록: [66. 메뉴 이름 변경 · 예약 패널 · 팀 상세 예약 탭 (F100·F102)](66_reservation_panel.md)

## 배경
운영진 화면을 '예약'으로 합친 데 이어, 사용자가 수강생 화면도 신청 내역(FE-4)과 진행 기록(FE-5)을 '내 예약' 하나로 합치기로 했다(F103). 백엔드 보기(A119, #201)를 먼저 넣었다.

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `features/reservations/api.ts` | 탭 승인 대기·다가오는·지난 멘토링·취소·반려(처음은 다가오는, 사용자 확인 때 순서 변경), `GET /me/mentoring/requests?view=` 무한 목록 |
| `features/reservations/labels.ts` | `reservationStyle`: 확정 예약은 세션 상태(예정·진행 중·완료·노쇼)의 색·배지 |
| `features/reservations/components/reservations-page.tsx` | `/mentoring/reservations?tab=` 머리 + 탭(건수 `view_counts`) + 예약 카드, 탭별 빈 안내 |
| `features/reservations/components/reservation-detail-page.tsx` | `/mentoring/reservations/{id}?tab=request`: 공통 머리(종류·상태·주제·멘토, [Meet 입장]·[채팅]) + 탭 **세션 · 신청 내용**(세션이 없으면 탭 없이 신청 내용, 처음은 세션) |
| `features/requests/components/request-detail-page.tsx` | 머리를 떼고 `RequestDetailBody`(사실·일시·신청 내용·시간·변경/취소) |
| `features/sessions/components/session-detail-page.tsx` | 머리를 떼고 `SessionDetailBody`(참여자·예약 일시·실제 진행·진행 시간·안내·다시 보기·멘토 기록), `ChatButton` 공개 |
| `features/requests/components/request-card.tsx` | 카드 링크는 예약 상세, 확정 예약은 세션 상태 색·배지, '진행 기록에서 확인' 안내 삭제 |
| 라우트 | 새 `reservations/`(목록·상세·변경). 예전 `/mentoring/requests*`·`/mentoring/sessions*`는 새 주소로 넘긴다(세션 상세는 세션을 읽어 그 예약으로). 예전 목록 화면 2개 삭제 |
| `features/member/nav.ts` | 메뉴 '신청 내역'·'진행 기록' → **'내 예약'**, 휴대폰 하단 탭 고정은 홈·신청·내 예약·채팅 |
| 링크 | 홈 요약·세션·대기 신청, 내 팀 최근 세션, 신청 완료 화면, 신청 변경 뒤 이동을 새 주소로 |
| 테스트 | 새 `reservations.test.tsx`(탭·건수·세션 상태 배지·빈 안내·이어 붙이기·오류·멘토 차단·예전 주소), 신청·세션·다시 보기 테스트는 예약 상세 탭으로, 메뉴·셸·홈·팀·채팅 배지 기대값. E2E 내 예약 흐름(데스크톱 다가오는 → 세션 탭 → 신청 내용 탭, 휴대폰 지난 멘토링 → 멘토 기록, 승인 대기 취소, 예전 세션 주소 → 다시 보기) |

## 주요 결정
- F103: 메뉴·주소, 탭 네 개, 상세는 한 페이지 탭(세션 · 신청 내용, 처음은 세션).
- 구현 세부: 하단 탭 고정은 멘토처럼 채팅을 넣었다(메뉴가 하나 줄어서). 탭 이름 순서는 세션 → 신청 내용.

## 발견한 문제와 해결
- 신청 취소 뒤 목록 무효화를 `requests` 전체로 넓혔더니 상세까지 다시 불러와 취소 결과를 덮었다 → 목록 키만 무효화.
- 메뉴가 5개가 되어 '내 정보'가 하단 탭에 바로 생겼다(더보기 없음) → 내 정보 E2E를 그에 맞췄다.

## 검증
- lint, format:check, typecheck, vitest 439개(UTC·Asia/Seoul), build, E2E 53개 통과.
- 사용자 확인: 탭 순서를 승인 대기 · 다가오는 · 지난 멘토링 · 취소·반려로 바꾼 뒤 병합 승인.

## 확인용 목데이터
- 개발 DB: 헬스케어 8기 '알파' 팀 예약 4건(신청자 이진용, 계정 연결됨) — 이진용 계정으로 로그인하면 다가오는(배포 파이프라인 점검)·승인 대기(ERD 리뷰)·지난 멘토링(API 설계 리뷰)·취소·반려(테스트 전략)가 하나씩 보인다.

## 남은 작업
- Figma 수강생 페이지 갱신(확인 후).
- FE-20 1:1 멘토링, FE-21 예약 관리.
