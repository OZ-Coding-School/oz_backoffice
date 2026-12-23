# 225. 출결 재설계 R-5e: 휴식 기록의 불참 시작·경고 순번·DM 보낸 시각

- 상태: 완료
- 관련 PR: #377
- 계획: [출결 재설계 구현계획](../../implement_plans/attendance_redesign.md) §6 R-5, `attendance_backend.md` AT-15
- 이전 기록: [224 출결 재설계 R-5d: 실시간 현황 HRD-Net 출결·ZEP 수강 상태](224_attendance_redesign_r5d_live_status.md)

## 배경

FR-2b 수강생 출결 상세 Figma를 확정했다(T93). 확정한 화면에는 지금 하루 응답만으로 그릴 수 없는 값이 세 가지 있었다.

- **하루 흐름 '휴식 · 불참' 줄:** 휴식 막대 안에서 훈련 불참(1일 휴식 제한을 넘은 부분)이 시작된 시각. 응답에는 불참 분(`overflow_minutes`)만 있었다.
- **휴식 기록 표:** '경고 1회 부여(월 누적 N회)'의 N, 곧 그 경고가 그달 몇 번째인지.
- **경고 결정 패널:** '수강생 DM — 보낸 시각'.

사용자가 셋 다 백엔드가 주기로 정했고, PR은 R-5e 백엔드 → FR-2b 화면으로 나눴다. 화면 앞에 하루 응답을 보완하는 백엔드 PR이다.

## 구현 내용

### 도메인 (`domain/student_detail.py`)

- `warning_sequence(warned)`: 그달 경고 처리한 휴식의 (id, 결정 시각)을 결정 시각순으로 세어, 휴식마다 몇 번째 경고인지 준다.
- `overflow_started_at(histories)`: 휴식마다 그 휴식을 근거로 한 '1일 휴식 제한 초과' 히스토리 시각(가장 이른 것)을 준다. 이 히스토리는 판정(R-2)이 하루 휴식이 제한에 닿은 시각으로 남기므로 훈련 불참이 시작된 시각과 같다.
- `DayRecords`에 `month_warned`(그날이 든 달의 경고 처리 휴식)·`over_limit_dm_sent_at`(휴식별 1회 초과 DM 보낸 시각)을 더했다.

### 저장소 (`infrastructure/student_detail.py`)

- 하루 조회에서 쿼리 두 개를 더 한다.
  - 그달 경고 처리한 휴식의 id·결정 시각.
  - 그날 '1회 휴식 제한 초과' 히스토리로 만든 수강생 DM(`STUDENT_DM`, 알림 종류 `BREAK_OVER_LIMIT`) 중 SENT인 것의 상태 이력에서 SENT 시각.
- 히스토리가 없으면 DM 쿼리는 하지 않는다.

### 서비스·API

- `BreakEntry`에 `overflow_started_at`(불참이 있을 때만)·`monthly_warning_count`·`dm_sent_at`.
- `GET /admin/cohorts/{cohort_id}/attendance/students/{student_id}/days/{day}` 응답의 `breaks[]`에 같은 세 칸.
  - `overflow_started_at`: 불참이 없으면 null.
  - `monthly_warning_count`: 경고 처리면 결정 시점 기준 그달 몇 번째 경고인지, 아니면 null.
  - `dm_sent_at`: 보내지 않았거나(스위치 끔·Discord 없음) 실패면 null.

### 프론트엔드 (타입 맞추기만)

- `openapi.json`·`schema.gen.ts`를 다시 만들고 수강생 상세 단위 테스트의 모킹 값에 세 칸을 더했다. 화면은 FR-2b에서 만든다.

## 주요 결정

- T93 (2026-12-23 사용자 결정): FR-2b 화면 구성 전체와 위 세 값을 백엔드가 준다는 것, PR 순서 R-5e → FR-2b.
- 경고 순번은 결정 시각순으로 센다. 같은 달 안에서 먼저 결정한 경고가 1번이다(그날 안에만 결정할 수 있어 날짜 순서와도 같다).

## 검증

- 백엔드 `ruff`·`mypy`·`mypy tests`·`lint-imports`·`pytest` 전체 통과 (1,963개).
  - 단위: 경고 순번(결정 시각순, 빈 목록), 불참 시작(1일 제한 초과 히스토리 중 가장 이른 것, 휴식 없는 히스토리 제외).
  - API: 지난 날 첫 경고 뒤 오늘 두 번째 경고, ZEP 퇴장 휴식의 불참 시작, 보낸 DM만 시각이 나오고 실패한 DM은 null.
- 프론트 `typecheck`·수강생 상세 단위 테스트 통과.
- CI 4개 검사 통과 후 병합 (백엔드 PR은 CI 통과 후 바로 병합).

## 남은 작업

- FR-2b 수강생 출결 상세 화면.
