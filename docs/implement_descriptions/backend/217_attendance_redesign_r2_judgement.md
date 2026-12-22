# 217. 출결 재설계 R-2: 휴식 통합·1일 제한·불참·결석 대상 판정

- 상태: PR 진행 중
- 관련 PR: (작성 중)
- 계획: [출결 재설계 구현계획](../../implement_plans/attendance_redesign.md) §2 판정·§4·§5·§6 R-2, `attendance_backend.md` AT-15
- 이전 기록: [216 출결 재설계 R-1: 정정·확인 처리·아침 요약·퇴실 마감 걷어내기](216_attendance_redesign_r1_remove.md)

## 배경

R-1에서 정정·확인 처리·아침 요약을 걷어냈다. R-2는 재설계(decisions T80~T83)의 판정을 새로 만든다. ZEP 퇴장과 카메라 OFF를 하나의 휴식으로 보고, 1일 제한·훈련 불참·결석 처리 대상을 계산한다. 히스토리 유형도 §4대로 다시 정리한다. 판정 세부는 이번에 사용자에게 물어 decisions T84로 정했다.

## 구현 내용

### 판정 (`domain/state.py`·`schedule.py`·`judgement.py`)

- **휴식 하나로 통합**(T80 ③·T84 ①):
  - 휴식은 'ZEP 접속 + 카메라 ON'(활성)이 아닌 시간이다. 퇴장·카메라 OFF 어느 쪽으로 시작해도 같은 휴식이다.
  - `kind`는 시작 원인만 남긴다. 진행 중 휴식은 수강생마다 하나다.
  - 휴식은 다시 활성이 될 때만 끝난다. 재입장만 하고 카메라를 켜지 않으면 같은 휴식이 이어지고, 1회 제한도 한 번으로 센다.
  - 현재 상태에 꺼진 원인 `away_kind`를 더했다. `away_since`는 마지막으로 활성이 끝난 시각이다.
- **계산 구간**(T80 ②③·T84 ②):
  - 계산 시작은 `DaySchedule.break_start`다. HRD 미연결이면 정상 입실 마감(시작 + 10분)이다. 연결이면 HRD 입실 QR이 조회된 뒤, 정상 입실 마감과 QR 중 늦은 때다.
  - 계산 시작 때 꺼져 있으면 그때부터 휴식이다. 구간은 일정 종료까지이고 점심은 뺀다.
  - QR이 늦게 들어오면 HRD 동기화가 그 수강생의 `due`를 깨워(`HrdWake`) 바로 계산을 시작한다. 조회를 기다리는 동안 시작하고 끝난 짧은 휴식은 빠질 수 있다(T84 ②).
- **1일 제한·불참·결석 대상**(T80 ④⑤):
  - 1일 제한은 소정 훈련 시간 1시간당 10분이다(기본 일정 470분 → 80분, 반올림·버림은 T45). 지각이면 QR 뒤 남은 소정 시간으로 계산한다.
  - 제한을 넘은 휴식 분은 훈련 불참 분이다. 휴식 행 `overflow_minutes`와 일자 행 `non_participation_minutes`에 진행 중에도 쌓는다(T84 ⑤).
  - 불참이 소정 시간의 절반 이상이 되는 순간 '결석 처리 대상'을 하루 한 번 남긴다.
- **1회 제한 초과**:
  - 기수 설정(기본 20분)을 넘는 순간 '1회 휴식 제한 초과'를 휴식마다 한 번 남긴다.
  - 휴식 행에 `over_limit_at`과 경고 결정 `PENDING`을 넣는다. 결정([제재 없음]/[경고 처리])은 R-3에서 만든다.
- **수업 종료**(T84 ④): 종료 시각에 진행 중인 휴식은 종료 시각에 닫고 '휴식 종료'(끝난 이유 `CLASS_END`)를 남긴다. 하차·일시 제외로 닫으면 `EXCLUDED`다.
- **24시간 기록**(T80 ⑩): 현재 상태와 ZEP 입장·퇴장 히스토리는 감시일이 아니어도 남긴다. 휴식·알림은 감시일의 정규 일정 안에서만 계산한다.
- **`due` 시각**: 제한을 넘는 것은 '닿은 뒤'(>)라서, 1회·1일 제한 후보는 닿는 시각 + 1초로 잡는다. 휴식 행은 1분을 센 시각에 처음 만든다.
- **하루 마감**: 미퇴실만 판정한다(늦은 퇴실·종일 미참여 없앰).
- 1분 작업(`attendance_tick`)은 감시일 수업 시작 전에 기수 수강생을 한 번 깨워 둔다(Redis `SET NX`). ZEP에 한 번도 들어오지 않은 수강생도 계산 시작 시각에 휴식이 시작된다.

### 히스토리 유형 (§4, T84 ④⑤)

- 13개: 기록 `ZEP_ENTER`·`ZEP_EXIT`·`READY`·`BREAK_START`·`BREAK_END`, 입실 확인 `QR_MISSING`·`ZEP_ABSENT`·`CAMERA_OFF`, 알림 `BREAK_OVER_LIMIT`·`DAILY_BREAK_OVER`, 정정 필요 `OUTING_TARGET`·`ABSENCE_TARGET`·`NO_CHECKOUT`.
- R-2가 만드는 유형은 기록 5개, 1회·1일 초과, 결석 처리 대상, 미퇴실이다. 입실 확인 3개와 외출 처리 대상은 R-3에서 만든다.
- '훈련 불참 발생' 유형은 두지 않았다. 불참 분은 휴식 행과 '휴식 종료' 기록에 적는다(T84 ⑤).
- 묶음 `HistoryGroup`(RECORD·ENTRY_CHECK·ALERT·CORRECTION)을 두고, 히스토리 목록 `group` 필터와 묶음별 `counts`로 바꿨다.

### 알림 (T84 ③)

- 예전 유형에 묶인 수강생 DM 문구·보내기(`domain/student_dm.py`, `application/student_dm_sender.py`)를 지웠다.
- Slack 즉시 알림 대상 유형은 비워 두었다(`IN_CLASS_ALERT_TYPES`). 발송 큐, Slack 알림 보내기·고치기 바탕은 남겼다. R-3 전까지 즉시 알림·DM은 나가지 않는다.
- 시험 DM은 문구 고르기 없이 '디스코드 DM 연결 확인' 고정 문구만 보낸다. 요청 본문은 `student_id`(선택)만 받는다.

### 조회 API

- 수강생 상세:
  - 월 응답의 날짜 칸 `pending_checks`를 `pending_warnings`(경고 결정 대기 휴식 수)로 바꿨다.
  - 그날 휴식 응답은 `counted`·`warning_seq`·`warning_canceled`를 빼고 `end_reason`·`overflow_minutes`·`warning_decision`을 더했다.
  - 1일 제한은 그날 HRD 입실 QR로 계산한다.
- 히스토리 응답·실시간 현황·설정 응답의 칸 설명을 새 판정에 맞췄다. `zep_late_from`·`zep_late_from_time`은 ZEP 점검 시각(정상 입실 마감 + 1분)이다.

### 마이그레이션 73 `attendance_redesign_judgement`

- 데이터:
  - 즉시 알림·수강생 DM 발송 행, 모든 히스토리·휴식 행을 지웠다. 개발 DB에서만 쓰던 기록이고 규칙이 바뀌었다.
  - 현재 상태의 `away_*`를 비웠다.
- 히스토리:
  - 확인 칸(`needs_check`·`check_status`·`check_result`·`checked_by_id`·`checked_at`·`memo`)과 그 CHECK·인덱스를 지웠다.
  - 유형 CHECK를 새 13개로 바꿨다.
  - 부분 유니크는 세 가지다. 하루 한 번 유형, `(attendance_break_id, type)` 휴식 시작·종료·1회 초과, `(student_id, type, message_ts)` 입장·퇴장.
- 휴식:
  - `over_limit_seq`·`counted_as_break`·`warning_canceled`를 지웠다.
  - 칸 추가: `end_reason`, `overflow_minutes`, `over_limit_at`, `warning_decision`, `warning_reason`, `decided_by_id`(users, SET NULL), `decided_at`.
  - 유니크는 `(student_id, started_at)`과 진행 중 하나 `(student_id) WHERE ended_at IS NULL`이다.
  - CHECK:
    - 끝난 시각과 끝난 이유는 함께 있다.
    - 불참 분은 휴식 분 이하다.
    - 경고 결정은 초과 시각과 함께 있다.
    - 결정 시각은 제재 없음·경고 처리일 때만 있고, 결정한 사람은 결정 시각이 있어야 한다.
- 일자: `daily_break_limit_minutes`(null 가능), `break_minutes`, `non_participation_minutes`(기본 0)와 0 이상 CHECK.
- 현재 상태: `away_kind`와 CHECK(값, `away_since`가 있어야 함).
- downgrade는 예전 칸·CHECK·인덱스를 되살린다. 지운 데이터는 돌아오지 않는다.

### 문서·프론트엔드

- `docs/database_schema_v2.dbml`: 위 테이블과 열거형 `AttendanceBreakEndReason`·`AttendanceWarningDecision`·`AttendanceHistoryType`을 고치고 `AttendanceCheckStatus`·`AttendanceCheckResult`를 지웠다.
- 계획 §4 표에 '휴식 시작 / 휴식 종료'를 넣고 '훈련 불참 발생'을 뺐다.
- 프론트엔드는 바뀐 API에 맞춰 칸만 고쳤다. 화면 개편은 FR-1·FR-2에서 한다.
  - `openapi.json`·`schema.gen.ts`를 다시 만들었다.
  - 수강생 상세:
    - 히스토리 유형 이름을 바꾸고, '확인 상태' 칸을 '구분'(기록·입실 확인·알림·정정 필요) 배지로 바꿨다.
    - 거르기는 '전체 / 기록 제외'다.
    - 휴식 기록은 1회 초과·경고 결정·훈련 불참·끝난 이유를 보여 준다.
    - 달력 표지는 '경고 결정 N'이다.
  - 히스토리 패널: 처리 결과 섹션을 지우고 휴식의 경고 결정·끝난 이유·훈련 불참을 보여 준다.
  - 출결 설정: 시험 DM 문구 고르기를 지우고 [보내기]만 둔다.

## 주요 결정 (사용자)

T84(2026-12-22)에서 다음을 정했다.

- ① 휴식은 ZEP 접속 + 카메라 ON에서만 끝난다.
- ② HRD 연결 수강생은 QR 조회 뒤 '정상 입실 마감과 QR 중 늦은 때'부터 계산한다.
- ③ R-2에서 예전 DM·즉시 알림 대상을 끊고 R-3에서 새로 만든다.
- ④ 휴식 히스토리는 시작·종료 두 줄이다. 수업 종료 때 진행 중이면 종료 시각에 닫는다.
- ⑤ '훈련 불참 발생' 유형 없이 휴식 행·'휴식 종료'에 불참 분을 따로 적고, 진행 중에도 누계한다.

## 발견한 문제와 해결

- 1회 휴식 제한 기본값은 20분이다(10분으로 잘못 알고 쓴 테스트 기대값을 고쳤다).
- `due`가 제한에 정확히 닿는 시각이면, 초과 판정이 '넘을 때'(>)라 그 분의 초과를 놓쳤다. 후보를 닿는 시각 + 1초로 바꿨다.
- 마이그레이션 왕복은 `-d` 없이 `aerich downgrade -v 73 --yes` → `aerich upgrade`로 확인했다(R-1에서 `-d`로 파일이 지워진 일 반영).

## 검증

- 백엔드: ruff·mypy(src·tests)·lint-imports·pytest **1,775건** 통과.
  - R-1 1,871건에서 예전 DM·확인 칸 테스트가 빠지고 새 판정·제약 테스트가 들어왔다.
  - DB 제약은 통합 테스트로 확인했다: 휴식 CHECK 10가지, 진행 중 하나, 히스토리 부분 유니크 3가지, 일자 CHECK.
  - 마이그레이션 73은 upgrade → `aerich migrate`("No changes detected") → downgrade → upgrade로 확인했다.
- 프론트엔드: typecheck·lint·format·Vitest **687건**·build·Playwright E2E **63건** 통과.
- DBML: `@dbml/core` 11 파서 통과(테이블 60개).

## 남은 작업

- R-3: 입실 점검 2회(QR 미스캔·ZEP 미입실·카메라 OFF), 새 DM·Slack 문구, 종류별 스위치, Slack [제재 없음]/[경고 처리]와 외출 처리 대상.
- R-4: 종료 요약, 09:00 미퇴실 공유.
- R-5: 설정 preview·복사, 실시간 현황·수강생 상세 보완, 날짜 메모.
- FR-1·FR-2: 설정·실시간 현황·수강생 상세 화면 개편(Figma 초안 먼저).
