# 113. 디스코드 대시보드 — 과정·기수 대시보드 (FD-7a)

- 상태: PR 진행 중
- 관련 PR: (PR 생성 후 기록)
- 관련 결정: `docs/decisions.md` F164, G41 (G19)
- 관련 계획: `docs/implement_plans/discord_frontend.md` FD-7a
- 백엔드 기록: [backend/170](../backend/170_discord_bootcamp_dashboard.md)

## 배경
디스코드 대시보드를 원본처럼 탭 3개로 옮기지 않고 과정별로 구성한다(F164). 상단 과정-기수 선택기에서 '과정 전체'를 고르면 과정 대시보드, 기수를 고르면 기수 대시보드를 보여 준다. 수료생 서버·서비스 상태는 FD-7b에서 선택기에 더한다.

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `routes/_staff/admin/discord/dashboard.tsx` | `/admin/discord/dashboard?bootcamp=|cohort=&days=&ended=`, 주소에 둘 다 없으면 기억한 선택 → 진행 중 기수가 있는 첫 과정의 '과정 전체'로 넘긴다 |
| `features/admin-discord/dashboard.ts` | 쿼리(과정 대시보드·과정/기수 역할부여·일정·기수 최근 실행 10건), 선택 기억(`oz.admin.discord-dashboard-scope`, 멘토링·행정 업무와 따로), 라벨(역할 단계·일정 종류·실패 사유) |
| `components/dashboard-page.tsx` | 머리 설명과 과정/기수 전환, 권한별 카드 |
| `components/dashboard-bootcamp.tsx` | 과정 대시보드: 요약 3칸 → 기수별 현황 표(종료 기수 스위치, 행 → 그 기수) → 기간 7·14·30일 · 역할부여 추이 | 예약 메시지 성공·실패 + 작업별 표(마지막 실패 사유) → 앞으로 7일 일정 |
| `components/dashboard-cohort.tsx` | 기수 대시보드: 서버·봇 상태(서버 보기·봇 점검 문제 수, 미연결이면 연결 안내, 연결한 서버에 봇이 없으면 그 안내) → 역할부여 현황(숫자 4칸·역할 단계 표·날짜별) → 일정 | 최근 실행(봇 작업 패널 실행 이력으로) → 서버 템플릿 적용 이력 최근 5건(서버 패널 템플릿 탭으로) |
| `components/dashboard-upcoming.tsx` | 날짜별 일정(예약 메시지·역할부여·기수 일정), 과정 대시보드에서는 기수를 붙이고 누르면 그 기수로 |
| `components/dashboard-parts.tsx` | 카드·날짜별 쌓은 막대(차트 라이브러리 없이)·표 머리 |
| `features/staff/components/cohort-picker.tsx`, `staff-shell.tsx` | 상단 막대 `DiscordScopePicker`(두 칸 선택기 재사용, '과정 전체' 설명 문구를 받게 함) |
| `features/staff/nav.ts` | 디스코드 첫 메뉴 '대시보드'(서버·작업 조회 권한 중 하나) |
| `dashboard.test.tsx` | 처음 선택·요약·표·종료 기수·추이·기간·일정, 행 → 기수 대시보드·기억, 권한별 숨김, 봇 없는 서버, 선택기 '과정 전체' |

## 주요 결정
- F164 (사용자): 과정별 대시보드, 선택기, 섹션 구성·배치, 기간 세그먼트, 마지막 선택 기억, 메뉴 위치.
- G41 (사용자): 기수 대시보드는 기존 API만 쓴다.
- 구현 세부: 기수 서버 ID는 과정 대시보드 행에서 읽는다(봇이 없는 서버도 연결 상태를 알 수 있게). 그래프는 FE-23처럼 직접 그렸다(새 의존성 없음).

## 검증
- `npm run lint`, `format:check`, `typecheck`, `test`(95파일 661개), `build`, `e2e`(60개) 통과.
- 개발 DB에 붙여 1440 라이트·다크로 과정·기수 대시보드와 선택기를 확인했다.

## 확인용 목데이터 (개발 DB)
- 헬스케어 8기(작업 9 '기수 역할 부여' 대상 10)에 11/26~12/9 매일 10시 역할부여 실행 14건(12/6·11/30 실패), 작업 3 '주간 만족도 조사' 대상 6에 격일 18시 예약 메시지 6건(12/2 실패, 채널 없음). ID는 `dd7a0000-…`.
- 확인: 디스코드 › 대시보드 → 헬스케어 · 과정 전체(추이·작업별 표), 헬스케어 8기(서버 ID에 봇이 없다는 안내·최근 실행), 헬스케어 7기(OZ.NEXT - TEST 서버·봇 점검·적용 이력 3건).

## 남은 작업
- 사용자 피드백 → FD-7b 수료생 서버·서비스 상태 → 최종 Figma.
