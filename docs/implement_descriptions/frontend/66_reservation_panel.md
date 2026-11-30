# 66. 메뉴 이름 변경 · 예약 패널 · 팀 상세 예약 탭 (F100·F102)

- 상태: PR 진행 중
- 관련 PR: (작성 예정)
- 관련 결정: `docs/decisions.md` F100, F102 (A118)
- 이전 기록: [65. 멘토링 › 팀 상세 2: 신청·세션·채팅 탭 (FE-19c-2)](65_team_detail_activity.md)

## 배경
사용자가 메뉴 이름을 '팀 관리 → 팀 멘토링', '멘티 관리 → 1:1 멘토링'으로 바꾸고, 운영진 화면의 신청·세션 관리를 '예약' 하나로 합치기로 했다(F100·F102). 예약 상세 아래쪽에 연결된 세션을 섹션으로 붙이고, 팀 상세의 신청·세션 탭도 '예약' 탭 하나로 합친다. 1:1 멘토링(FE-20)·예약 관리(FE-21)에서 같은 예약 표·패널을 쓴다.

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `features/staff/nav.ts`, `teams-page.tsx`, `team-page.tsx`, `team-sheets.tsx`, `settings-page.tsx` | '팀 관리' → '팀 멘토링', 운영진 문구의 '대기 신청' → '대기 예약' |
| `features/admin-mentoring/components/reservations.tsx` | 공용 `ReservationTable`(신청일·주제·신청자(1:1/팀 · 멘토)·일시·상태)·`ReservationBadges`(예약 상태 + 확정이면 세션 상태 또는 '기록 미제출')·`ReservationSheet`(예약·희망/확정 일시·내용·반려/취소 + **연결된 세션 섹션**: 일정·실제 진행·참여자, 기록·차감·미차감 초과, 취소 안내, 기록 미제출 경고, 기록 조회 권한이면 멘토 내부 메모·녹화 목록)·운영진 취소 창(예약 취소, 환불 기본 켜짐) |
| `features/admin-mentoring/reservation-labels.ts` | 운영진 예약 상태 라벨(승인 대기·확정·반려·취소), 기록 미제출 판정 |
| `team-activity.tsx`, `team-page.tsx`, 라우트 | 팀 상세 탭: 팀원 · 시간 계좌 · **예약** · 채팅(`tab=reservations&request=`), 세션 탭·세션 패널 제거 |
| `team-activity-api.ts` | 팀 세션 목록 조회 제거, 운영진 취소 훅은 운영진 멘토링 조회를 모두 다시 불러온다 |
| 테스트 | 팀 상세 예약 탭·연결된 세션·기록 권한, 이름 변경 반영. E2E 예약 탭 취소 흐름, 가입 승인 E2E에 조직 선택지 모킹 추가 |

## 주요 결정
- F100: 메뉴 이름(주소는 팀 멘토링 유지, 1:1은 `…/mentoring/one-on-one`), 운영진 화면은 '예약'.
- F102: 예약 패널 아래 연결 세션 섹션, 팀·1:1 상세는 '예약' 탭.
- 구현 세부: 운영진 예약 상태 중 승인은 '확정'으로 표시.

## 발견한 문제와 해결
- 로컬 API 컨테이너가 응답하지 않는(unhealthy) 상태라, 모킹하지 않은 요청이 있는 E2E(가입 승인·로그인)가 로딩에서 멈췄다. 컨테이너를 다시 시작해 해결했고, 가입 승인 E2E에는 빠져 있던 `/me/staff-registration/options` 모킹을 넣었다.

## 검증
- lint, format:check, typecheck, vitest 443개(UTC·Asia/Seoul), build, E2E 53개 통과.

## 남은 작업
- FE-20 1:1 멘토링, FE-21 예약 관리(같은 예약 표·패널 재사용).
