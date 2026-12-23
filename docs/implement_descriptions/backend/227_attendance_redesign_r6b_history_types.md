# 227. 출결 재설계 R-6b: 히스토리 유형 10가지·알림·확인 필요

- 상태: 완료
- 관련 PR: #380
- 계획: [출결 재설계 구현계획](../../implement_plans/attendance_redesign.md) §7 R-6
- 이전 기록: [226 출결 재설계 R-6a: 입실 점검·외출 처리 예정 DM을 히스토리 없이](226_attendance_redesign_r6a_notice_anchors.md)

## 배경

T94로 히스토리를 10가지로 다시 정리하기로 했다. R-6a에서 입실 점검·외출 처리 대상 유형을 없앴고, 이 PR은 남은 유형을 정리하고 히스토리 응답에 화면(FR-3)이 쓸 '알림'·'확인 필요' 값을 더한다. 세부 규칙은 T95로 정했다.

## 구현 내용

### 유형 (`domain/enums.py`)

- `HistoryType`: HRD 입실 완료(`HRD_ENTERED`)·HRD 퇴실 완료(`HRD_EXITED`)·ZEP 입실 완료(`ZEP_ENTERED`)·수강 준비 완료·휴식 시작·휴식 종료·1회 휴식 제한 초과·1일 휴식 제한 초과·훈련 불참 시간 결석 기준 초과·미퇴실.
- ZEP 입장·퇴장(`ZEP_ENTER`·`ZEP_EXIT`)과 묶음(`HistoryGroup`)을 없앴다. 하루 한 번 유형에 HRD 입실·퇴실·ZEP 입실 완료를 더했다.
- 휴식 종료 근거 `BreakReturn`(`CAMERA_ON`·`ZEP_REENTRY`).

### 판정 (`domain/state.py`)

- ZEP 입장은 감시 시작(정규 시작 1시간 전, 0시보다 이르지 않음) 뒤 그날 처음일 때만 'ZEP 입실 완료'를 만든다. 퇴장은 히스토리를 만들지 않는다(휴식 시작이 근거를 가진다).
- 복귀로 닫힌 휴식은 휴식 행 `returned_by`에 근거를 저장한다. 휴식 중 재입실했으면 ZEP 재입실, 아니면 카메라 ON.
- 감시 제외(하차·일시 제외)로 닫힌 휴식은 '휴식 종료'를 만들지 않는다.

### HRD 히스토리 (`infrastructure/repositories.py`)

- `save_hrd`가 새로 받거나 바뀐 일자 값으로 HRD 입실·퇴실 히스토리를 맞춘다. 없으면 만들고, 시각이 바뀌면 그 히스토리의 `occurred_at`을 고치고, 값이 비면 지운다(수강생·날짜마다 한 건, T95 ①).

### 히스토리 응답 (`history_record.py`, `history_router.py`)

- `check`: 운영진이 할 일 — 1회 휴식 제한 초과는 `WARNING_DECISION`(경고 결정), 결석 기준 초과·미퇴실은 `HRD_CHECK`(HRD 확인). 나머지는 `null`.
- `deliveries`: 그 히스토리로 보낸 알림(Slack·DM) 종류·문구·상태·보낸 시각.
- `warning_order`: 경고 처리한 휴식의 그달 경고 순번(2 이상이면 외출 처리 대상).
- 휴식 요약에 `returned_by`. 목록의 `group` 필터와 `counts`는 없앴다. 수강생 출결 상세의 휴식에도 `returned_by`.

### 수강생 출결 상세

- 하루 흐름의 ZEP 접속 구간은 'ZEP 입실 완료'부터 일정 종료(지나지 않았으면 열린 채)까지에서 ZEP 퇴장 휴식을 뺀 것으로 계산한다(예전에는 입장·퇴장 히스토리).

### 마이그레이션 79

- `attendance_breaks.returned_by` 칸과 CHECK(값이 있으면 `RETURNED`일 때만). 기존 복귀 행은 휴식 원인으로 채운다.
- 날마다 감시 시작 뒤 첫 ZEP 입장을 'ZEP 입실 완료'로 바꾸고 나머지 입장·퇴장은 지운다. 메시지 유니크 인덱스를 없앤다.
- 감시 제외로 닫힌 휴식의 '휴식 종료' 중 발송 행이 없는 것을 지운다.
- 일자 행의 HRD 입실·퇴실 시각으로 HRD 히스토리를 만든다.
- 유형 CHECK와 하루 한 번 부분 유니크 인덱스를 새 유형으로 바꾼다. downgrade는 HRD 히스토리를 지우고 ZEP 입실 완료를 입장으로 되돌린 뒤 CHECK·인덱스·칸을 되돌린다(지운 퇴장은 돌아오지 않는다).

### 프론트엔드 (타입 맞추기만)

- `openapi.json`·`schema.gen.ts`를 다시 만들고, 유형 이름 표 10개·유형별 배지 색, 히스토리 탭 '기록 제외' 필터를 '확인 필요'로. 화면 개편은 FR-3.

## 주요 결정

- T95 (2026-12-23 사용자 결정): HRD 히스토리는 수강생·날짜마다 한 건(시각이 바뀌면 고침), ZEP 입실 완료는 감시 시작 뒤 첫 입장, 기존 입장 히스토리는 날마다 첫 것만 바꾸고 나머지 삭제, 휴식 종료 근거는 휴식 행에 저장.

## 검증

- 백엔드 `ruff`·`mypy`·`mypy tests`·`lint-imports`·`pytest` 전체 통과(1968).
  - 단위: ZEP 입실 완료는 감시 시작 뒤 한 번, 복귀 근거(카메라 ON·재입실), 감시 제외 종료 미기록, ZEP 접속 구간.
  - 통합: 하루 한 번 유일, `returned_by` 왕복, HRD 히스토리 생성·시각 수정·삭제.
  - API: 히스토리 `check`·`warning_order`·`deliveries`·`returned_by`, 수강생 상세 하루 흐름.
- 마이그레이션: 개발 DB에서 upgrade → `aerich migrate` "No changes detected" → downgrade → upgrade. 개발 DB 결과 HRD 입실 932·퇴실 901·ZEP 입실 완료 32, 복귀 근거 카메라 ON 22·재입실 6.
- DBML 파서 검증 통과.
- 프론트 `typecheck`·`lint`·`format:check`·`vitest`·`build`·출결 E2E 통과. 전체 vitest에서 부하로 다른 기능 테스트가 가끔 시간 초과로 실패하지만 따로 돌리면 통과한다.
- CI(#380) 백엔드·프론트·E2E 통과.

## 남은 작업

- FR-3: 수강생 출결 상세 히스토리 표(유형별 색·알림·확인 필요 칸)·하루 흐름.
