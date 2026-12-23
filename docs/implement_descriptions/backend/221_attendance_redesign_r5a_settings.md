# 221. 출결 재설계 R-5a: 설정 하루 흐름 보완·이전 기수 설정 복사

- 상태: 완료
- 관련 PR: #371
- 계획: [출결 재설계 구현계획](../../implement_plans/attendance_redesign.md) §2 설정·§3·§6 R-5, `attendance_backend.md` AT-15
- 이전 기록: [220 출결 재설계 R-4: 종료 요약·09:00 미퇴실 공유·미퇴실 자동 결석 DM](220_attendance_redesign_r4_summary.md)

## 배경

출결 설정 화면의 '하루 흐름'은 재설계 전 기준(감시 시작·ZEP 지각)으로 계산하고 있었다. 재설계로 입실 점검 두 번(R-3a)·종료 요약·미퇴실 공유(R-4)가 생겨, 설정한 일정으로 이 시각들을 보여 줘야 한다. 또 새 기수를 시작할 때 같은 과정의 이전 기수 설정을 가져오고 싶다(계획 §0-17). R-5는 PR 둘로 나눴고(T90 ①), R-5a가 설정 쪽이다.

## 구현 내용

### 하루 흐름 (`domain/schedule.py`·`presentation/settings_router.py`)

- `DayGuide`와 응답 `day_guide`·`POST …/attendance/settings/preview`의 칸:
  - `entry_deadline_time` 정상 입실 마감(시작 + 10분, 휴식 계산 시작)
  - `qr_check_time` QR 점검(마감 5분 전) · `zep_check_time` ZEP 점검(마감 1분 뒤, 예전 `zep_late_from_time`)
  - `late_entry_from_time`·`late_cutoff_time`·`normal_checkout_from_time`(그대로)
  - `break_until_time` 휴식 계산 끝(정규 일정 종료, 점심은 빠짐)
  - `end_summary_time` 종료 요약(종료 1분 뒤) · `no_checkout_share_time` 미퇴실 공유·DM(09:00)
  - `training_minutes`·`daily_break_limit_minutes`(그대로)
- '감시 시작'(`watch_start_time`)은 뺐다(T90 ④). 내부 HRD 5분 조회 시작으로만 쓴다.
- 종료가 24:00이면 종료 요약은 다음 날 `00:01`로 보여 준다.
- 종료 요약 1분·미퇴실 09:00 상수는 `schedule.py`로 옮겨 하루 흐름과 발송이 같은 값을 쓴다.

### 이전 기수 설정 복사 (`application/settings_service.py`)

- `GET /admin/cohorts/{cohort_id}/attendance/settings/copy-sources`
  - 같은 과정에서 설정을 한 번이라도 저장한 다른 기수(종료 포함, 지금 기수 제외).
  - 기수 번호가 큰 것부터. 항목은 기수 id·번호·시작일·종료일·마지막 저장 시각.
- `GET /admin/cohorts/{cohort_id}/attendance/settings/copy?from={기수 id}`
  - 고른 기수 설정에서 ZEP 로그 채널·휴강일을 뺀 입력칸 값: 알림 전체·종류별 스위치, 수업 요일, 시작·종료·점심 시각, 1회 휴식 제한.
  - 저장하지 않는다. 화면이 칸을 채우고 [저장]으로 저장한다.
  - 같은 과정의 다른 기수이고 저장된 설정이 있어야 한다. 아니면 404 `attendance_copy_source_not_found`.
- 두 API 모두 지금 기수 `attendance.settings.manage`만 본다(T90 ③). 원본 기수 권한은 보지 않는다.
- 설정 저장소에 `list_by_cohorts`(한 번에 조회), 학사 조회에 `bootcamp_cohorts`를 더했다.

### 화면

- 생성 타입을 갱신하고, 설정 화면 하루 흐름에서 '감시 시작' 줄만 뺐다. 새 시각 표지와 [이전 기수에서 복사] 창은 FR-1이다.

## 주요 결정 (사용자)

- T90 (2026-12-23):
  - R-5는 PR 둘(R-5a 설정, R-5b 조회 + 날짜 메모).
  - 복사 후보는 같은 과정에서 설정을 저장한 기수 전부, 알림 스위치도 함께 복사한다.
  - 복사 API는 목록과 값을 따로 받는다.
  - 복사 권한은 지금 기수 설정 관리 권한만 본다.
  - 하루 흐름에서 '감시 시작'을 뺀다.
  - (R-5b) 날짜 메모는 작성자 본인만 수정·삭제, 1,000자.

## 검증

- 백엔드: ruff·mypy(src 442·tests 249)·lint-imports(13 계약)·pytest **1,924건** 통과.
  - 단위: 하루 흐름 기본값·점심·24:00 종료.
  - API: 하루 흐름 응답·preview, 복사 후보(저장 안 한 기수·다른 과정·지금 기수 제외, 순서), 복사 값(채널·휴강일 제외, 스위치 포함, 저장 안 함), 404 세 경우, 401·403·200.
- 프론트엔드: typecheck·lint·format·출결 화면 단위 테스트 통과.
- 마이그레이션 없음.
- CI: 백엔드·프론트엔드 검사·E2E 모두 통과(#371).

## 남은 작업

- R-5b: 실시간 현황·수강생 상세 보완, 날짜 메모 CRUD.
- FR-1: 하루 흐름 새 표지, [이전 기수에서 복사] 창.
