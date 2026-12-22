# 216. 출결 재설계 R-1: 정정·확인 처리·아침 요약·퇴실 마감 걷어내기

- 상태: PR 진행 중
- 관련 PR: (PR 번호는 생성 뒤 기록)
- 계획: [출결 재설계 구현계획](../../implement_plans/attendance_redesign.md) §1·§5·§6 R-1, `attendance_backend.md` AT-15
- 이전 기록: [215 출결 아침 요약 대상 인원 이름 5명까지](215_attendance_summary_name_cap.md)

## 배경

출결 재설계(decisions T80~T83)에서는 공식 출결을 HRD 값 그대로 두고, ZEP는 휴식·불참 계산과 알림 근거로만 쓴다. 정정 기록, 히스토리 확인 처리, 08:00 아침 요약, 지각 유예·퇴실 마감은 새 흐름에 없다. 새 판정(R-2)과 알림(R-3·R-4)을 만들기 전에 먼저 걷어낸다.

R-1 범위는 사용자가 정했다. API와 기능은 R-1에서 걷어내고, 히스토리 칸·유형 정리는 R-2에서 한다. API 타입이 바뀌면 프론트 CI가 깨지므로, 지운 API를 쓰던 화면 부분도 이 PR에서 함께 걷어낸다.

## 구현 내용

### 백엔드

- **출결 정정 기록 삭제**(T82):
  - 지운 코드: `domain/correction.py`, `application/correction.py`, `presentation/correction_router.py`, `TortoiseCorrectionStore`, 모델 `AttendanceCorrectionModel`·`AttendanceCorrectionHistoryModel`.
  - HRD 동기화의 반영 비교·30일 미반영 처리와 결과의 `reflected`도 지웠다. 06:00 재조회는 전날만 다시 받는다.
  - 수강생 상세에서 달력 정정 표시, 요약의 정정 건수, 보는 사람의 `can_correct`를 지웠다. `can_check`는 R-3의 [경고 처리]를 위해 남겼다.
- **히스토리 확인 처리 삭제**(T82):
  - 지운 것: `POST …/attendance/histories/{id}/check`, `application/history_check.py`, 저장소의 경고·순번 갱신 메서드.
  - 히스토리 조회는 보기 전용 `application/history_query.py`로 옮겼다. 단건 응답은 처리 이력 없이 `HistoryResponse`다.
  - 처리 결과 DM 4종과 정정 DM 2종을 지웠다: 휴식 처리, 휴식 + 경고, 경고 취소, 조치 없음, 정정, 정정 변경. 예정 출결 기록(`predicted`)도 함께 지웠다. `record_dm`은 문구 이름만 기록한다.
- **08:00 아침 요약 삭제**(T81):
  - 지운 것: `domain/summary.py`, `SummaryPlanner`, `attendance.summary.enqueue` 작업, 발송 큐의 `DAILY_SUMMARY` 종류.
- **지각 유예·퇴실 마감 설정 삭제**(T80):
  - 설정에서 `late_grace_minutes`·`checkout_deadline_minutes` 칸과 요청·응답 칸을 지웠다. 하루 흐름의 `checkout_deadline_time`과 실시간 현황의 `checkout_deadline`도 지웠다.
  - 규칙은 '일정 종료 > 정상 입실 마감(시작 + 10분)'이다.
  - ZEP 입실 지연 기준은 HRD 입실 마감과 같다.
  - 그날 QR 퇴실은 23:59:59까지 정상이다:
    - 미퇴실은 그날 끝(`DaySchedule.day_end`, 다음 날 0시)에 판정한다.
    - '늦은 퇴실' 히스토리는 더 만들지 않는다. 유형 자체는 R-2에서 정리한다.
    - ZEP 상태 기록 범위와 실시간 현황의 '퇴실' 구간도 그날 끝까지 늘렸다.
- **마이그레이션 72** `attendance_redesign_remove`:
  - 발송 큐에서 아침 요약 행과 처리·정정 DM 행(`message->>'kind'`)을 지우고, 종류 CHECK를 `HISTORY_ALERT`·`STUDENT_DM`으로 바꿨다.
  - 설정 칸 두 개와 `check_attendance_checkout_deadline`을 지웠다. `check_attendance_class_time`은 `entry_minute + 10 < exit_minute`로 다시 만들었다.
  - 정정 테이블 두 개를 지웠다.
  - downgrade는 칸·CHECK·테이블을 되살린다. 지운 데이터는 돌아오지 않는다.
- 쓰지 않게 된 열거형 `CheckAction`·`BreakTreatment`·`WarningDecision`을 지웠다. `CheckStatus`·`CheckResult`는 히스토리 칸과 함께 R-2에서 정리한다.
- `docs/database_schema_v2.dbml`: 정정 테이블·상태 열거형, 설정 칸·CHECK, 발송 종류 `DAILY_SUMMARY`를 지웠다.
- `apps/frontend/openapi.json`·`src/api/schema.gen.ts`를 다시 만들었다.

### 프론트엔드 (지운 API를 쓰던 부분만)

- 수강생 출결 상세:
  - '출결 정정' 탭, 정정 패널(`correction-sheet.tsx`), 요청 출결 고르기(`code-picker.tsx`)를 지웠다.
  - 달력 정정 배지와 이달 요약의 '출결 정정' 줄도 지웠다. 주소의 `tab=corrections`·`correction`은 받지 않는다.
- 히스토리 패널(`history-sheet.tsx`)은 보기 전용이다. 처리 선택지·사유·처리 이력이 없고, 처리 결과가 있으면 결과·사유만 보여 준다.
- 출결 설정:
  - '퇴실 마감'·'ZEP 미입실 유예' 칸을 지웠다.
  - 하루 흐름의 '퇴실 마감' 표지와 'ZEP 유예' 칸도 지웠다. 수업 종료에는 '그날 안 퇴실 QR은 정상'을 덧붙였다.
- 오늘 일정 막대와 하루 흐름 막대: '퇴실' 구간을 그날 끝까지 그리고, '퇴실 마감' 표지를 지웠다.
- 처리·정정 오류 문구와, 처리·정정 문구를 고르던 시험 DM 선택지를 지웠다.

## 주요 결정 (사용자)

- T80~T83(2026-12-22): 출결 정정 기록·히스토리 확인 처리·아침 요약·지각 유예·퇴실 마감을 없앤다. 1회 초과 처리는 Slack [제재 없음]/[경고 처리]로 R-3에서 다시 만든다.
- R-1 범위: API·기능은 R-1, 히스토리 칸·유형은 R-2. 지운 API를 쓰던 화면 부분은 칸 삭제만이라 Figma 초안 없이 바로 고친다(T83).

## 발견한 문제와 해결

- 마이그레이션 왕복 시험에서 `aerich downgrade -v 71 -d`를 썼다가 71·72 파일이 지워졌다. `-d`는 마이그레이션 파일을 지우는 옵션이다. 71은 git에서 되살렸고, 72는 다시 만들어 SQL을 다시 넣었다. 그 뒤 `downgrade -v 72`(파일 삭제 없이) → `upgrade`로 왕복을 확인했다.
- DBML `checks`에 `note`를 달면 파서가 거부한다. 설명은 칸 note로 옮겼다.

## 검증

- 백엔드: ruff·mypy(src·tests)·lint-imports·pytest **1,871건** 통과.
  - 이전 2,040건에서 정정·확인 처리·아침 요약 테스트가 빠졌다.
  - 마이그레이션 72는 upgrade → downgrade → upgrade로 확인했다.
- 프론트엔드: typecheck·lint·format·Vitest **687건**·build·Playwright E2E **63건** 통과.
- DBML: `@dbml/core` 11 파서 통과(테이블 60개).

## 남은 작업

- R-2: 히스토리 확인 칸·유형 재편(`ZEP_LATE_ENTRY`·`LATE_CHECKOUT` 등), 휴식 통합·불참·결석 대상 판정.
- R-3: 새 DM·Slack 문구, Slack 버튼(`/integrations/slack/interactions` 다시 추가), 종류별 스위치. 시험 DM 선택지도 이때 새 문구로 바꾼다.
- FR-1·FR-2: 설정·실시간 현황·수강생 상세 화면 개편(Figma 초안 먼저).
