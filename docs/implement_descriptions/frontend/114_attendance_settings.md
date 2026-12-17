# 114. 출결 모듈 + 출결 설정 (FA-1)

- 상태: 완료
- 관련 PR: #347
- 관련 결정: `docs/decisions.md` F167·F168·F169, T19·T27·T29·T45·T58·T65
- 계획: `docs/implement_plans/attendance_frontend.md` FA-1, §1(학사 › 과정 패널의 출결 Slack 알림 채널 줄)
- 백엔드: [backend/202](../backend/202_attendance_settings_guide.md)(하루 기준 시각·미리 계산·추천 채널 이름, #346)
- Figma: 'Admin - 출결' › `Screen / 출결 설정 (FA-1 2차 초안)`

## 배경
출결 화면의 첫 PR이다. F168 순서대로 Figma 1차 초안 → 사용자 피드백("자가 피드백해서 개선") → 2차 초안 확정("1일 휴식 제한" 문구만 바꿈) → 백엔드 보완(AT-14a, #346) → 이 화면 구현으로 왔다.

## 구현 내용
- **모듈**: 레일에 '출결'(ZEP 말풍선 아이콘 `components/icons/zep.tsx`)을 학사 다음·멘토링 앞에 두고, 이번에는 '출결 설정' 메뉴만 넣었다(`features/staff/nav.ts`, 권한 `attendance.settings.read`).
- **현재 기수**: `features/staff/current-cohort.ts`의 `cohortIdOf`·`cohortSwitchPath`가 `/admin/attendance/…`도 읽는다. 멘토링과 같은 선택기·같은 기억 키를 쓴다. 기수가 없으면 공용 `NoCohort`에 `what="출결"`을 넘긴다.
- **라우트** `routes/_staff/admin/attendance/settings.tsx`: `?cohort=&panel=changes`. `cohort`가 없으면 기억한 기수로 넘기고, loader가 설정을 미리 불러온다.
- `features/admin-attendance/`
  - `api.ts`: 설정 조회·저장(409 revision), 미리 계산, 설정 점검, 봇 채널 목록, 변경 이력(커서), 과정 알림 채널 저장·조회, 채널 만들기, 시험 DM.
  - `form.ts`: Zod 폼(요일 1개 이상, 시각 `HH:MM`·24:00, 유예 0~600분, 1회 휴식 10~30분), 본문 변환, 퇴실 마감 선택지.
  - `labels.ts`: 요일, 시험 DM 문구 17종, 변경 종류, 오류 코드 문구.
  - `components/settings-page.tsx`: 왼쪽 카드 다섯(수업 일정·ZEP·휴식 기준·휴강일·알림·연결 채널), 오른쪽 준비 상태·하루 흐름·변경 이력, 저장 막대·떠날 때 확인.
    - 기수 설정을 고치면 입력이 멈추고 0.4초 뒤 미리 계산을 불러 하루 흐름과 1일 휴식 제한을 바꾼다. 422는 수업 시간 줄에 보여 준다.
    - 저장은 과정 알림 채널이 바뀌었으면 확인 창 뒤 과정 채널을 먼저 저장하고, 기수 칸이 바뀌었으면 기수 설정을 revision과 함께 저장한다.
    - 권한: 고치기는 그 기수의 `attendance.settings.manage`, 과정 알림 채널은 전체·과정 범위의 같은 권한, 시험 DM은 `attendance.roster.manage`.
    - 알림 담당은 이름 알약으로 보이고, Slack 멤버 ID가 없으면 빨간 테두리 + ⚠.
  - `components/channel-picker.tsx`: 봇이 들어간 채널만 검색해 고르고, 정해진 이름과 같은 채널을 맨 위 '추천'에. Slack이 설정되지 않았으면(503) 안내.
  - `components/closed-days.tsx`: [추가] 아래 달력 팝오버(여러 날, 그 달 공휴일 빨강), 칩 × 빼기.
  - `components/summary.tsx`: 준비 상태(점검 시각·[다시 점검]), 하루 흐름 타임라인, 변경 이력 카드.
  - `components/changes-sheet.tsx`: 변경 이력 패널(최신순, 칸별 이전 → 이후, 더 불러오기).
  - `components/bootcamp-channel-row.tsx`: 학사 › 과정 패널 '외부 연동 정보'의 **출결 Slack 알림 채널** 줄(보기만, 이름은 봇 채널 목록에서 찾음). 출결 설정 조회 권한이 있을 때만.

## 주요 결정
- 사용자 결정(F169): 2차 초안 배치, '1일 휴식 제한' 문구, 서버 미리 계산, 봇 참여 채널만 + 검색 + 추천(과정 알림 채널도), 휴강일 달력 팝오버, '오늘 감시일' 배지 없음.
- 계획·기존 규칙을 따른 세부: 멘토링 설정(F90·F91)과 같은 저장 막대·떠날 때 확인, 오른쪽 패널(F68), 멘토링과 같은 현재 기수 선택기(계획 §1).

## 검증
- `lint`, `format:check`, `typecheck`, `test`(95파일 · 671개), `build`, `e2e`(62개) 통과, CI 통과.
- 사용자 화면 확인 후 병합(2026-12-17).
- 새 테스트
  - `features/admin-attendance/settings.test.tsx`: 저장된 값·하루 흐름·준비 상태·알림 담당, 미리 계산 후 저장 본문, 422 안내, 409 안내, 채널 고르기(봇 미참여 제외·추천) + 과정 채널 확인 창, 조회만 권한, 기수 범위 권한, 시험 DM, 변경 이력 패널, 휴강일 칩, 기수 선택기 경로.
  - `features/admin-academy/academy.test.tsx`: 과정 패널 출결 Slack 알림 채널 줄(권한 있을 때 이름, 없을 때 숨김).
  - `e2e/admin-attendance-settings.spec.ts`: 레일 '출결' → 현재 기수 설정 → 요일 바꿔 미리 계산 → 처음 저장.
- 목데이터: 개발 DB의 진행 중 기수 '1인창업 8기' 출결 설정을 두 번 저장했다(1회 휴식 15분 → 20분, 휴강일 12월 24일·31일, Slack 운영진 알림 켬). 출결 › 출결 설정에서 값과 변경 이력 2건을 볼 수 있다. 다른 진행 중 기수는 저장하지 않은 상태로 두었다(안내·기본값 확인용). 채널은 실제 Slack이라 만들거나 지정하지 않았다.

## 남은 작업
- 다음 화면 FA-2 설정 › 외부 연결(같은 순서: Figma 초안 → 피드백 → 백엔드 → 프론트).
- Figma 최종본은 출결 화면을 모두 만든 뒤 한 번에.
