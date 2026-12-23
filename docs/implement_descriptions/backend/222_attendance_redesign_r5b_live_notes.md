# 222. 출결 재설계 R-5b: 실시간 현황·수강생 상세 보완과 날짜 메모

- 상태: 완료
- 관련 PR: #372
- 계획: [출결 재설계 구현계획](../../implement_plans/attendance_redesign.md) §2 조회 API·§6 R-5, `attendance_backend.md` AT-15
- 이전 기록: [221 출결 재설계 R-5a: 설정 하루 흐름 보완·이전 기수 설정 복사](221_attendance_redesign_r5a_settings.md)

## 배경

재설계(R-1~R-4)로 판정·알림이 바뀌었지만, 실시간 현황과 수강생 출결 상세 응답은 예전 기준이었다.

- 실시간 현황은 감시 시작·퇴실 마감 기준 구간(OFF_HOURS·CHECKOUT)이 남아 있었다.
- 실시간 현황에는 불참·외출/결석 처리 대상·미퇴실이 보이지 않았다.
- 수강생 상세의 휴식 기록에는 경고 결정 사유·결정한 사람이 없었다.
- 운영진이 수강생의 그날 사정을 남길 메모가 없었다(계획 §0-14).

R-5의 두 번째 PR이다(T90 ①).

## 구현 내용

### 날짜 메모 (`domain/day_note.py`·`application/day_notes.py`·`infrastructure/day_notes.py`)

- 새 테이블 `attendance_day_notes`(마이그레이션 77)
  - 칸: 기수·수강생·날짜·본문·작성자(계정이 지워지면 NULL)·만든/고친 시각.
  - CHECK: 본문 1~1,000자, 공백만은 안 됨. 인덱스 (수강생, 날짜).
- API (`presentation/student_detail_router.py`)
  - `POST /admin/cohorts/{cohort_id}/attendance/students/{student_id}/days/{date}/notes` (201)
  - `PATCH …/notes/{note_id}`, `DELETE …/notes/{note_id}` (204)
  - 권한은 그 기수 `attendance.monitor.manage`.
- 규칙
  - 본문은 앞뒤 공백을 빼고 저장한다. 비면 422 `note_body_required`, 1,000자를 넘으면 422 `note_body_too_long`.
  - 그 기수의 수강생이 아니면 404 `student_not_found`.
  - 경로의 수강생·날짜와 메모가 맞지 않으면 404 `note_not_found`.
  - 작성자 본인만 고치고 지운다(최고 관리자도 본인 것만). 아니면 403 `note_not_author`.
  - 지우면 행을 지운다. 만들기·고치기·지우기는 `audit_logs`(target_type `attendance_day_note`, action `attendance.note.create|update|delete`)에 전·후 값으로 남긴다.
- 조회
  - 하루 응답 `notes`: 쓴 순서, 작성자 이름, 시각, 보는 사람이 쓴 메모인지(`mine`).
  - 월 응답 날짜마다 `note_count`.

### 수강생 상세 휴식 기록

- `breaks[]`에 `warning_reason`·`decided_by_name`·`decided_at`을 더했다.
- 자정 자동 제재 없음은 결정한 사람이 없어 `decided_by_name`이 null이다.

### 실시간 현황 (`domain/live_status.py`·`application/live_status.py`)

- 구간은 다섯(T90 ⑦): `NO_CLASS` · `BEFORE_CLASS`(0시~시작) · `CLASS` · `LUNCH` · `AFTER`(종료 뒤). `OFF_HOURS`·`CHECKOUT`을 없앴다.
- 상태
  - `OFF_HOURS`를 없앴다.
  - 종료 뒤 ZEP 수강 준비 완료·HRD 입실이 모두 없으면 `ABSENT`(미입실, 기준 시각은 종료). `NO_PARTICIPATION`을 없앴다.
- 수강생마다 더한 값
  - `non_participation_minutes`: 오늘 불참 분. 저장된 불참 분과, 진행 중 휴식까지 센 '휴식 − 1일 제한' 중 큰 값.
  - `notes.outing_target`·`notes.absence_target`: 오늘 외출·결석 처리 대상 히스토리가 있음.
  - `notes.no_checkout`: **직전 감시일**의 미퇴실 히스토리가 있음(T90 ⑧, 09:00 공유와 같은 대상).
  - `needs_check`: 경고 결정 대기·외출 처리 대상·결석 처리 대상·직전 감시일 미퇴실 중 하나라도 있음.
- 요약에 `outing_target`·`absence_target`·`no_checkout`·`needs_check`(수강생 수)를 더했다.
- 오늘 정보에 `previous_class_day`(직전 감시일, 31일 안에 없으면 null)를 더했다.
- 오늘 기준 시각(`schedule`)을 설정 하루 흐름에 맞췄다.
  - `watch_start`를 빼고 `zep_late_from` → `zep_check`로 바꿨다.
  - `entry_deadline`·`qr_check`·`end_summary`를 더했다.
  - 수강생 상세 하루 응답도 같은 형식이다.
- `domain/schedule.py`에 `previous_monitoring_day`를 더했다.

### 화면 (최소 수정)

- 생성 타입을 갱신하고 실시간 현황·수강생 상세 화면이 없어진 칸(`watch_start`·`zep_late_from`·`OFF_HOURS`·`CHECKOUT`·`NO_PARTICIPATION`)을 쓰지 않게 고쳤다.
- 오늘 일정 막대
  - 0시부터 '수업 전'이다.
  - 수업은 종료 시각까지 이어지고, 그 뒤는 '수업 종료'다.
  - 정상 퇴실 시작은 표지로만 보여 준다.
  - 예전에는 수업이 정상 퇴실 시작에서 끝나 종료 시각과 퇴실 시작이 같은 자리처럼 보였다(사용자 지적).
- 새 값(불참·확인 필요 칩·메모·경고 결정 패널)의 화면 표시는 FR 화면 PR에서 한다.

## 주요 결정 (사용자)

- T90 (2026-12-23):
  - 메모는 그 기수 감시 관리 권한이 쓰고 작성자 본인만 고치고 지운다(최고 관리자도 본인 것만). 1,000자까지다. (⑤)
  - 메모 API는 하루 응답에 목록, 월 달력에 개수를 붙인다. 지우면 행을 지우고 감사 로그에 남긴다. (⑥)
  - 실시간 현황 구간은 다섯이고 OFF_HOURS·NO_PARTICIPATION을 없앤다. (⑦)
  - 확인 필요의 미퇴실은 직전 감시일 기준이다. (⑧)

## 검증

- 백엔드: ruff·mypy(src 445·tests 252)·lint-imports(13 계약)·pytest **1,931건** 통과.
  - 단위: 메모 본문 정리·경계(1,000자)·작성자 확인, 구간 경계(0시·종료), 종료 뒤 미입실, 불참 분.
  - 통합: 메모 저장·날짜별 개수·수정·삭제, CHECK가 공백·1,001자를 막음.
  - API
    - 메모: 만들기·하루 목록(`mine`)·월 개수·남의 메모 수정/삭제 403(최고 관리자 포함)·수정·다른 날짜 경로 404·삭제 204·감사 로그 3건.
    - 권한·검증: 401·403(조회 권한만)·422 두 코드·다른 기수 수강생 404.
    - 휴식 기록의 경고 결정 사유·결정한 사람·시각.
    - 실시간 현황: 새 기준 시각, 직전 감시일(그 전 감시일의 미퇴실은 세지 않음), 외출·결석 처리 대상, 확인 필요 수.
- 마이그레이션 77: `aerich upgrade` → `aerich migrate`("No changes detected") → `downgrade -v 77` → `upgrade` 확인. DBML 파서 검증(테이블 61개).
- 프론트엔드: typecheck·lint·format·단위 테스트(98파일 688건)·build·출결 E2E 2건 통과.
- CI(#372): 변경 감지·백엔드·프론트엔드 검사·E2E 모두 통과.
- 사용자 확인: 오늘 일정 막대에서 수업 종료와 퇴실 시작 표지가 겹쳐 보이던 것을 고쳤다(수업은 종료 시각까지, 퇴실 시작은 표지만). ZEP incoming-webhook 메시지 형식(이모지·굵게·`[HH:MM]`)도 파서가 처리함을 확인했다.

## 남은 작업

- FR-1: 설정 화면 하루 흐름 새 표지, [이전 기수에서 복사] 창.
- FR-2: 실시간 현황 불참·확인 필요 칩, 수강생 상세 메모 탭·경고 결정 패널.
