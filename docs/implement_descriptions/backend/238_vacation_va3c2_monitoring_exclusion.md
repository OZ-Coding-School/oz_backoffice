# 238. 휴가 신청 VA-3c-2 백엔드: 승인된 휴가 날 자동 감시 제외·휴가 표시 API

- 상태: PR 진행 중
- 관련 PR: (작성 중)
- 결정: [V18](../../decisions.md)
- 이전 기록: [237 VA-3c-1 승인된 휴가 날 출결 알림 끄기](237_vacation_va3c1_alert_suppression.md)

## 배경

VA-3c-1은 휴가 날 알림만 껐고 판정·히스토리는 그대로 돌았다. Figma 'Admin - 출결'의 VA-3c-2 초안을 확정하며 승인된 휴가 날은 그 수강생을 자동으로 감시 제외하고(V18 ②), 실시간 현황·수강생 출결 상세에 휴가를 보여 주기로 했다. 이 PR은 그 백엔드이고 화면은 다음 PR이다.

## 구현 내용

- 감시 제외 (`application/roster.py`)
  - `ExcludedReason`에 `"vacation"`, `RosterStudent.vacation_days`(그 수강생의 승인된 휴가 날).
  - `build_entries`: 수강 중이 아니면 `not_enrolled`, 일시 감시 제외 기간이면 `paused`, 그다음 오늘이 휴가 날이면 `vacation`(감시하지 않음).
  - 감시 여부를 `build_entries`로 정하는 모든 곳(ZEP 수신·1분 작업·입실 점검·하루 마감·실시간 현황·수강생 상세·알림 이름표·명단 API)이 그대로 따른다. 1분 작업은 새로 제외된 수강생의 진행 중 구간을 닫고 현재 상태를 지운다(일시 감시 제외와 같음).
  - 명단 조립 `app/composition/attendance_cohorts.roster()`가 `TortoiseApprovedVacationDays.by_student(기수)`로 날짜를 채운다.
- 조회 (`infrastructure/vacations.TortoiseApprovedVacationDays`)
  - `by_student(cohort_id)`: 수강생별 승인된 휴가 날(신청 `APPROVED` + 날 `ACTIVE`).
  - `of_student(cohort_id, student_id)`: 승인 신청마다 사용 중인 날·사유·승인 시각·승인한 사람(`domain/vacation.ApprovedVacation`), 첫 날짜순. `upcoming_vacation(목록, 오늘)`은 끝나지 않은 것 중 가장 이른 것.
- 실시간 현황 (`GET …/attendance/live`)
  - 수강생 `vacation`(오늘 휴가로 감시 제외). 상태는 일시 감시 제외와 같은 `PAUSED`, 휴가면 `paused_from`·`paused_until`·`pause_reason`은 비운다.
- 수강생 출결 상세 (`GET …/attendance/students/{id}`, `…/days/{date}`)
  - 달력 날마다 `vacation`, 요약 `vacation_days`(그달 휴가 사용 일수), 위 정보 `upcoming_vacation`(`request_id`·`start_date`·`end_date`·`days`).
  - 고른 날 `vacation`: 그 날을 포함하는 승인 휴가의 기간·일수·`reason`·`decided_at`·`decided_by_name`(없으면 null).
- `openapi.json`·`schema.gen.ts`를 다시 만들고 화면 테스트의 응답 예시에 새 칸을 넣었다(화면 동작은 바뀌지 않음).
- 마이그레이션 없음.

## 주요 결정

- V18: 승인된 휴가만, 휴가 날은 자동 감시 제외(V17 ②의 '히스토리는 그대로 기록'을 바꿈), 실시간 현황은 '감시 제외' + '휴가', 수강생 상세는 달력 칩 + 일자 요약 안내(기간 · 사유 · 승인)·월 요약 '휴가 사용', PR은 Figma → 백엔드 → 화면.

## 검증

- 단위: `test_roster.py`(오늘 휴가면 `vacation`, 다른 날 휴가는 감시, 일시 감시 제외가 먼저).
- 통합: `test_vacation_alert_suppression.py::test_approved_vacation_lookup`(수강생별 날짜, 승인 대기·다른 기수·취소한 날 제외, 신청 목록 순서·사유·승인).
- API: `test_attendance_live.py::test_live_vacation_is_paused`(휴가 `PAUSED`·`vacation`, 승인 대기는 감시, 일시 감시 제외는 그대로), `test_attendance_student_detail.py::test_student_vacation_days`(달력·요약·`upcoming_vacation`·감시 제외·고른 날 휴가, 승인 대기 제외).
- 테스트 데이터 빌더 `tests/factories/vacation.create_vacation`.
- ruff·mypy·lint-imports·pytest(통합 포함, 2,095 passed) 통과. 프론트 typecheck·lint·format·출결 화면 테스트 통과.

## 남은 작업

- VA-3c-2 화면: 실시간 현황 '감시 제외' + '휴가', 수강생 출결 상세 달력 칩·월 요약·일자 요약 안내, 발송 이력 취소 이유 '승인된 휴가 날'.
- 워커 코드 경로가 바뀌어 개발 환경은 `docker compose restart worker scheduler`가 필요하다.
