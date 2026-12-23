# 224. 출결 재설계 R-5d: 실시간 현황 HRD-Net 출결·ZEP 수강 상태

- 상태: PR 진행 중
- 관련 PR: (작성 중)
- 계획: [출결 재설계 구현계획](../../implement_plans/attendance_redesign.md) §6 R-5, `attendance_backend.md` AT-15
- 이전 기록: [223 출결 재설계 R-5c: 알림 종류별 미리보기·시험 발송](223_attendance_redesign_r5c_notice_previews.md)

## 배경

FR-2a 실시간 현황 Figma를 다듬다가 '현재 상태' 하나에 HRD 값과 ZEP 값이 섞여 있어 어떤 기준으로 정해지는지 알기 어렵다는 피드백을 받았다.

- 예전 상태는 13가지였고, 구간 → 입실 완료 → ZEP 접속·카메라 → HRD 입실·퇴실 순서로 정했다.
- 퇴실 완료가 '퇴실' 하나라 조퇴와 정상 퇴실을 구분하지 못했다.
- ZEP 퇴장과 카메라 OFF가 휴식 하나(T84)인데 상태는 '휴식 중'·'ZEP 중도 퇴실'로 나뉘었다.

사용자가 상태를 **HRD-Net 출결 상태**와 **ZEP 수강 상태** 둘로 나누기로 정했다(T92). FR-2a 화면 앞에 실시간 현황 API를 바꾸는 백엔드 PR이다.

## 구현 내용

### 도메인 (`domain/live_status.py`)

- `LiveStatus`·`student_status`를 없애고 `HrdStatus`·`ZepStatus`, `hrd_status()`·`zep_status()`를 둔다.
- `StudentDay`는 현재 상태, HRD 일자 값(코드·이름 포함), HRD 값을 아는지, 오늘 처음 ZEP 입실, 수강 준비 완료 시각을 받는다.
- `hrd_status` 판정 순서
  1. 수업 없는 날 `NO_CLASS`, 일시 감시 제외 `PAUSED`, HRD 값을 모르면 `UNKNOWN`.
  2. 출결 코드 없이 이름만 있으면 `VACATION`(T87과 같은 기준), 이름이 '외출'이면 `OUTING`.
  3. 입실이 없으면 정상 퇴실 시작 전 `NOT_ENTERED`, 그 뒤 `ABSENT`.
  4. 지각 처리 마감 뒤 입실 `ABSENT`.
  5. 정상 퇴실 시작 전 퇴실 `EARLY_LEAVE`(지각보다 먼저).
  6. 퇴실이 없고 정상 퇴실 시작이 지났으면 `NOT_CHECKED_OUT`.
  7. 지각 입실 `LATE`(정상 퇴실해도), 정상 입실은 퇴실 전 `ENTERED` · 퇴실 뒤 `ATTENDED`.
- `zep_status`는 상태와 그 상태가 시작된 시각을 준다.
  - 감시 시작(정규 시작 1시간 전) 전은 `NOT_ENTERED`.
  - 감시 시작 ~ 정상 입실 마감: 접속 + 카메라 ON `READY`, 접속만 `ENTERED`, 아니면 `NOT_ENTERED`.
  - 그 뒤 '오늘 들어옴'(감시 시작 뒤 접속한 적이 있음)이 아니면 `NOT_ENTERED`.
  - 종료 뒤, 조퇴, 점심의 HRD 미입실·결석은 접속 여부로 `ONLINE`/`LEFT`.
  - 점심은 `LUNCH`, 수업 중은 접속 + 카메라 ON `ATTENDING`, 아니면 `ON_BREAK`.

### 서비스·API

- `application/live_status.py`: 수강생마다 두 상태를 계산한다. 요약의 휴식 중(카메라 OFF·ZEP 퇴장)은 `ON_BREAK`을 접속 여부로 나누고, 미입실은 정상 입실 마감 뒤 `NOT_ENTERED` 수.
- `presentation/live_router.py`: 응답 `status`·`status_since` 대신 `hrd_status`·`zep_status`·`zep_status_since`.

### 프론트엔드 (타입 맞추기만)

- `openapi.json`·`schema.gen.ts`를 다시 만들었다.
- 실시간 현황 표의 '현재 상태' 칸은 FR-2a 전까지 ZEP 수강 상태를 보여 준다(`live.ts` 배지 표·아래 줄, 단위·E2E 테스트 고침). 두 칸 화면은 FR-2a에서 만든다.

## 주요 결정

- T92 (2026-12-23 사용자 결정): 위 규칙 전체. 사용자가 고른 것
  - 지각 처리 마감 뒤 입실은 결석.
  - 미퇴실은 정상 퇴실 시작(18:40)부터.
  - ZEP 입실 완료·수강 준비 완료는 정규 시작 1시간 전 ~ 정상 입실 마감 사이만, 그 전 기록은 무시, 그 사이에 나가면 미입실.
  - 점심은 감시 제외·HRD 미입실·조퇴가 아니면 모두 점심, 그 셋은 들어온 적이 없으면 미입실·있으면 접속중/퇴실. 종료 뒤는 접속중/퇴실.
  - 표의 기존 칸은 그대로 두고 상태 칸만 둘로.
- 조퇴는 수업 중에도 ZEP 상태를 접속중/퇴실로 둔다(휴식중으로 보이지 않게). Figma 확정 때 함께 보여 드렸다.

## 검증

- 백엔드 `ruff`·`mypy`·`mypy tests`·`lint-imports`·`pytest` 전체 통과 (1,960개).
  - 단위: 두 상태의 경계(10:10/10:11 지각, 지각 처리 마감 14:55 결석, 18:40 미퇴실·결석, 휴가·외출 우선, 감시 시작 전 기록 무시, 점심 예외, 조퇴, 종료 뒤).
  - API: 실시간 현황 응답의 두 상태.
- 프론트 `typecheck`·`lint`·`format:check`·`vitest`(출결)·`build`·실시간 현황 E2E 통과.

## 남은 작업

- FR-2a 실시간 현황 화면(두 상태 칸, 휴식·불참 칸, 확인 필요 칩, 일정 막대 흐림 제거).
