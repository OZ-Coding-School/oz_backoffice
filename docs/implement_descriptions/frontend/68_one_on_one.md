# 68. 멘토링 › 1:1 멘토링 (FE-20)

- 상태: PR 진행 중
- 관련 PR: #203
- 관련 결정: `docs/decisions.md` F100, F101, F101-1, F102 (A59·A117)
- 이전 기록: [67. 수강생 '내 예약' (F103)](67_member_reservations.md)

## 배경
팀 멘토링과 같은 틀로 수강생별 1:1 시간 계좌·예약·채팅을 보는 화면(F101). 멘티 단건 API(A117, #198)를 먼저 넣었다.

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `features/staff/nav.ts`, `routes/_staff/admin/mentoring/one-on-one.tsx` | 메뉴 '1:1 멘토링'(`mentoring.request.read`), 현재 기수로 이동 |
| `features/admin-mentoring/mentees-api.ts` | 멘티 목록(이름 검색·수강 상태, 50개씩)·단건 조회 |
| `components/one-on-one-page.tsx` | `/admin/cohorts/{id}/mentoring/one-on-one?q=&scope=all`: 표(수강생·미가입·수강 상태·소속 팀·1:1 잔여·대기 예약·세션), 수강 중/전체 세그먼트, 이름 검색, 행 전체가 상세 링크, 체크 → 떠오르는 막대 [시간 지급], 머리 [전체 지급](수강 중 전체) |
| `components/one-on-one-detail-page.tsx` | `…/one-on-one/{studentId}?tab=reservations|chat&request=`: 머리(이름·수강 상태·미가입·소속 팀 링크), 요약 4칸(1:1 잔여·대기 예약·예정·완료 세션), 탭 시간 계좌 · 예약 · 채팅(채팅은 `mentoring.chat.read`) |
| 공용화 | 지급 패널 `GrantSheet`(팀 TEAMS/ALL_TEAMS · 수강생 STUDENTS/ALL_STUDENTS), 계좌 탭 `AccountTab`(팀 계좌·1:1 계좌, 조정·기간 패널은 계좌 주인 기준), 예약 탭·채팅 탭은 주인(팀/수강생) 필터 — 1:1 채팅 탭은 왼쪽 대화 목록(대화 중인 모든 멘토 방) · 오른쪽 고른 방(F101-1, 사용자 확인 때 칩에서 변경). 팀 상세는 같은 부품을 쓴다 |
| `team-detail-api.ts`, `teams-api.ts` | 지급·조정·기간 수정 뒤 운영진 멘토링 조회를 모두 다시 불러온다(팀·멘티 목록·상세·원장) |
| 테스트 | `one-on-one.test.tsx` 6개(메뉴 이동·목록, 고른 수강생 지급, 상세·예약 필터, 대화 목록에서 방 고르기, 계좌 없음·조회 권한, 없는 수강생), E2E 1개(메뉴 → 행 → 시간 계좌) |

## 주요 결정
- F101: 팀 멘토링과 같은 틀, 단건 API, 탭 시간 계좌·예약·채팅.
- 구현 세부: 처음 탭은 시간 계좌, 목록은 기본 수강 중(세그먼트로 전체), 전체 지급은 수강 중 전체(A39).

## 검증
- lint, format:check, typecheck, vitest 445개(UTC·Asia/Seoul), build, E2E 54개 통과.

## 확인용 목데이터
- 개발 DB 헬스케어 8기 이진용: 1:1 계좌(남은 3시간)·1:1 예약 1건·1:1 채팅방이 이미 있다. 팀 '알파' 소속이라 머리의 팀 링크로 팀 상세에 갈 수 있다.

## 남은 작업
- FE-21 예약 관리, Figma 갱신(수강생 내 예약, 운영진 팀 상세·1:1 멘토링·예약 관리).
