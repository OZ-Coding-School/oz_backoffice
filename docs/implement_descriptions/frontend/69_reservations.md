# 69. 멘토링 › 예약 관리 (FE-21)

- 상태: 완료
- 관련 PR: #204
- 관련 결정: `docs/decisions.md` F102, F102-1, F102-2 (A118)
- 이전 기록: [68. 멘토링 › 1:1 멘토링 (FE-20)](68_one_on_one.md)

## 배경
기수 전체 신청·세션 관리를 '예약 관리' 하나로 합친 화면(F102). 예약 목록 API 보완(A118, #199)과 공용 예약 표·패널(#200)을 먼저 넣었고, 이 PR은 기수 단위 목록 화면만 더한다.

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `features/staff/nav.ts`, `routes/_staff/admin/mentoring/reservations.tsx` | 멘토링 메뉴 '예약 관리'(`mentoring.request.read`, 멘토링 설정 앞), 현재 기수로 이동 |
| `routes/_staff/admin/cohorts/$cohortId/mentoring/reservations.tsx` | `?tab=&q=&mentor=&kind=&request=` 검증, loader에서 권한·목록 미리 불러오기 |
| `features/admin-mentoring/team-activity-api.ts` | `cohortReservationsQuery`: 탭 → 조회 조건(전체 = 상태 없음, 승인 대기 PENDING, 확정 APPROVED, 반려·취소 REJECTED+CANCELED, 기록 미제출 `view=unrecorded`) + `q`·`mentor_id`·`kind`, 20개씩 |
| `components/reservations-page.tsx` | 머리 '예약 관리', 종류 세그먼트(전체/1:1/팀), 멘토 선택('모든 멘토' + 기수 배정 멘토, 같은 멘토는 한 번만, `mentoring.assignment.read`가 없으면 숨김), 신청자·주제 검색(입력이 멈추면 주소에 반영), 탭 5개 + 건수(전체 = 상태별 합, 기록 미제출 = `counts.unrecorded`), 공용 예약 표 → 공용 예약 패널(`?request=`), 빈 상태 문구는 필터·탭에 따라 |
| 테스트 | `reservations.test.tsx` 4개(메뉴 이동·탭 건수·기록 미제출 배지, 탭·종류·멘토·검색이 조회 조건과 주소에, 기록 미제출 탭 조회와 패널, 배정 조회 권한 없으면 멘토 선택 숨김), E2E 1개(메뉴 → 기록 미제출 탭 → 예약 패널) |

## 주요 결정
- F102-2: 탭 순서·처음 탭(전체), 멘토 선택 + 종류 세그먼트, 기록 미제출은 보기만.

## 발견한 문제와 해결
- 없음.

## 검증
- lint, format:check, typecheck, vitest 449개(UTC·Asia/Seoul), build, E2E 56개 통과.
- 사용자 확인 후 병합.
- 1440 라이트·다크 화면, 멘토 선택 열림을 캡처로 확인. 개발 백엔드에서 헬스케어 8기 조회 조건별(전체·기록 미제출·팀·1:1) 응답과 건수를 확인했다.

## 확인용 목데이터
- 개발 DB 헬스케어 8기: 팀 '알파' 예약 4건(승인 대기·확정 진행 중·확정 완료(기록 제출)·취소)과 이진용 1:1 예약(확정·기록 미제출)이 이미 있다. 반려 상태를 보도록 이진용 1:1 반려 예약 '코드 리뷰 요청'(반려 사유 포함)을 추가했다. 탭별로 전체 6 · 승인 대기 1 · 확정 3 · 반려·취소 2 · 기록 미제출 1.

## 남은 작업
- Figma 갱신(수강생 내 예약, 운영진 팀 상세·1:1 멘토링·예약 관리), FE-22 정산 관리.
