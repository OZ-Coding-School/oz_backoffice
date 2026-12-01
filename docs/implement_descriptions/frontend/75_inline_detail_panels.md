# 75. 다른 메뉴의 상세 패널을 제자리에서 (F110)

- 상태: 완료
- 관련 PR: #219
- 관련 결정: `docs/decisions.md` F110, F111, A125, A127
- 이전 기록: [74. 운영진 홈 처리할 일 (FE-14b)](74_admin_home.md)

## 배경
다른 메뉴의 상세 패널로 가는 링크가 화면 자체를 옮겨서, 보던 화면을 잃었다. 사용자가 지금 화면 위에 패널만 열고 '해당 메뉴로 이동'로 그 메뉴에 갈 수 있게 하자고 했다(F110). 정산서 명세 항목에서도 그 세션의 예약을 보고 싶다고 했다. 백엔드는 BE-8a(#217, 명세 `request_id`)·BE-8a2(#218, 예약 단건 조회).

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `components/panel.tsx` | `PanelHead`에 `back`(‹ 이전 패널), `PanelFullView`(해당 메뉴로 이동 링크) |
| `features/admin-mentoring/team-activity-api.ts` | `requestQuery` 예약 단건 (A127) |
| `features/admin-mentoring/components/reservations.tsx` | `ReservationSheet`에 `back`·`fullView`, id로 여는 `ReservationPanel`(그 기수 권한, 로딩·404·오류) |
| `components/dashboard-page.tsx`, `routes/…/mentoring/dashboard.tsx` | 일정 카드·할 일(기록 미제출·녹화 수집 실패) → 대시보드 `?request=` 제자리 예약 패널 |
| `admin-mentors/components/mentor-page.tsx`, `routes/…/mentors/$mentorId.tsx` | 계약 탭 카드 → 멘토 상세 `?tab=contracts&contract=` 제자리 계약 패널 |
| `admin-contracts/components/contract-sheet.tsx` | `ContractSheet`에 `fullView`(계약 화면으로) |
| `admin-settlements/components/settlement-sheet.tsx`·`settlements-page.tsx`, `routes/…/settlements.tsx` | 명세 항목(예약 조회 권한이 있으면 버튼) → 같은 자리가 예약 패널(`?request=`), 머리 '‹ 정산서'로 돌아감. 누를 수 있는 항목은 호버 때 테두리·배경·오른쪽 화살표 |
| `mentor-settlements/labels.ts` | 명세 구분 배지: 정상 진행 '진행 완료'(초록)·노쇼 '노쇼' (운영진·멘토 정산 공통) |
| `lib/calendar-tone.ts`, `components/ui/calendar.tsx`, 대시보드·멘토 일정·공휴일·신청 달력 | 달력 날짜 색(F111): 토 파랑, 일·공휴일 빨강. 공용 달력은 `holidays` 속성, 대시보드·신청 달력은 휴일 조회(A107)를 새로 불러옴 |
| `mentor-schedule/schedule.ts`·`schedule-page.tsx` | 멘토 일정 월 달력 6주 격자를 일요일부터(요일 머리 일~토) |
| `member/components/member-shell.tsx` | 수강생·멘토 상단 막대: 다크 모드에서만 태블릿·데스크톱에 로고 마크가 보이던 문제. 이미지의 `dark:block`이 `md:hidden`을 이겨서였고, 크기·숨김을 감싸는 칸에 준다 |
| 테스트 | 대시보드 제자리 패널·닫기, 멘토 계약 패널·닫기, 정산 명세 → 예약 패널 → 정산서, 권한 없으면 명세 버튼 없음, E2E(대시보드 일정 카드 → 패널 → 닫기) |

## 주요 결정
- 사용자 확인 중 추가: F111 달력 날짜 색, 멘토 일정 달력 일요일 시작, 수강생·멘토 상단 막대 다크 모드 로고 수정.
- 사용자 확인 중 변경: 링크 문구 '해당 메뉴로 이동', 명세 항목 호버를 더 잘 보이게, 배지 '세션' → '진행 완료'.
- F110: 다른 메뉴의 상세 패널은 제자리, 패널 머리에 '해당 메뉴로 이동', 정산서 → 예약 패널은 같은 자리에서 바꾸고 '‹ 정산서'.
- 구현 세부: 패널은 검색 값(`request`·`contract`)으로 열어 새로고침·뒤로 가기에도 유지된다. 별도 페이지(멘토 상세·수강생 상세·팀·1:1 상세)로 가는 링크는 그대로 이동. 할 일 '모두 보기'는 예약 관리 메뉴로 이동.

## 발견한 문제와 해결
- E2E를 돌릴 때 로컬 `api` 컨테이너가 응답하지 않아(unhealthy) 모킹하지 않은 요청이 멈춰 수강생·멘토 화면 E2E가 실패했다. 변경 전 코드로도 같아서 환경 문제였고 컨테이너를 다시 시작해 해결했다.

## 검증
- lint, format:check, typecheck, vitest 472개(UTC·Asia/Seoul), build, E2E 60개 통과.
- 1440 대시보드 제자리 예약 패널, 정산서 명세 호버·예약 패널, 대시보드·멘토 일정 달력 색 화면 확인. CI 통과.
- 사용자 확인 후 병합.

## 확인용 목데이터
- 새 데이터 없이 기존 개발 DB로 확인할 수 있다: 헬스케어 8기 대시보드 일정 카드·할 일, 멘토 상세 계약 탭, 행정 업무 › 멘토링 정산(헬스케어 8기 11월 정산서 명세).

## 남은 작업
- BE-8b 기본 시간 자동 지급 → 자동 지급 화면, 그 뒤 운영진 Figma 마무리.
