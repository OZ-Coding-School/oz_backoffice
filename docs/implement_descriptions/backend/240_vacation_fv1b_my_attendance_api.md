# 240. 휴가 신청 FV-1b 보완 백엔드: 수강생 내 출결현황 API

- 상태: PR 진행 중
- 관련 PR: (PR 번호)
- 결정: [V23](../../decisions.md)
- 이전 기록: [239 FV-1 보완 백엔드](239_vacation_fv1_api.md)

## 배경

FV-1b 수강생 '내 출결현황' 화면을 Figma로 확정했다(V23). 화면은 단위기간 달력, 고른 날의 출결과 그날 휴가 신청, 데스크톱의 출결 요약(이번 단위기간 | 전체)과 휴가 현황을 보여 준다. 화면 PR보다 먼저 수강생 본인용 조회 API를 만든다.

## 구현 내용

- 단위기간 조회 `GET /me/attendance?cohort_id=&period=` (`presentation/my_attendance_router.py`, `application/my_attendance.MyAttendanceService.period`)
  - `period`가 없으면 오늘이 든 단위기간(개강 전이면 첫, 종료 뒤면 마지막). 없는 번호는 404 `unit_period_not_found`.
  - `days`: 단위기간 시작일 ~ 종료일. 날마다 수업 없는 이유·공휴일 이름·HRD 값(코드·이름·입실·퇴실 HH:MM)·`vacation`(사용 중인 휴가 날, 승인 대기·승인 — 달력 '휴가' 배지)·`has_request`(그날이 든 신청이 있음, 반려·취소 포함).
  - `period_stats`·`total_stats`: 수업일수(훈련일)·출석일수·지각·조퇴·외출·결석·누적 결석·출석률(1000분율 버림, 수업일이 없으면 null). 전체는 단위기간마다 센 값의 합이고 수업일수는 과정 전체 훈련일.
  - `vacation`: 승인 대기·이번 단위기간 사용(승인된 사용 중인 날 + 반납 대기)·잔여·다음 지급일(`vacation_balance`).
- 하루 조회 `GET /me/attendance/days/{date}?cohort_id=` (`MyAttendanceService.day`)
  - 수업 없는 이유·공휴일·정상 입실 마감·HRD 값·쉰 시간·1회/1일 휴식 제한·승인된 휴가 날 여부.
  - `histories`: 그날 히스토리를 시각순으로. 휴식 시작·종료에는 원인·복귀 근거·분을 붙인다. '1회 휴식 초과'는 그 휴식이 경고 처리됐을 때만 보이고 그달 몇 번째 경고인지 붙인다(결정 대기·제재 없음은 숨김). 운영진 메모는 넣지 않는다.
  - `vacation_requests`: 그날이 든 휴가 신청(상태 무관), 응답 형식은 `/me/vacations`와 같다(`vacation_router.vacation_response`로 공개 이름을 바꿈).
- 단위기간 계산 `domain/my_attendance.py`: `is_recognized`(01·03·04·05 + 코드 없는 '휴가'), `period_stats`(기간 안, 오늘 전 날만), `total_stats`, `current_period`.
- 저장소 `TortoiseStudentAttendanceStore.hrd_days`: 기수 전체 기간의 HRD 값을 한 번에 읽는다. 하루 조회는 운영진 상세와 같은 `day()`를 쓴다.
- 그 기수를 수강 중인 본인만(아니면 403 `attendance_not_enrolled`, 기수가 없으면 404 `cohort_not_found`).
- 테스트 팩토리 `create_vacation`: 반려 신청이면 날도 '반려'·반려 사유를 채운다(실제 반려와 같게).
- `openapi.json`·`schema.gen.ts`를 다시 만들었다. 마이그레이션 없음.

## 주요 결정

- V23: 단위기간 달력·요약(이번 단위기간 | 전체), 출석일수·수업일수·누적 결석·출석률 계산, 고른 날 섹션은 필요한 것만, 히스토리 노출 규칙(1회 휴식 초과는 경고일 때만), 데스크톱만 요약·휴가 현황, API 둘.

## 발견한 문제와 해결

- 테스트 팩토리가 반려 신청의 날을 '사용 중'으로 저장해 같은 날 다른 신청과 부분 유니크에 걸리고 반려 CHECK에도 걸렸다. 팩토리를 실제 반려와 같게 고쳤다.

## 검증

- 도메인 단위 테스트(`tests/unit/attendance/test_my_attendance.py`): 인정 코드, 오늘·기간 밖 제외, 누적 결석, 출석률 버림·수업일 0, 단위기간별 누적의 합, 현재 단위기간.
- API 테스트(`tests/api/test_my_attendance.py`): 단위기간 달력·요약·휴가 현황, 다른 단위기간·없는 번호, 하루 히스토리 숨김 규칙·그날 신청, 수강 중이 아닌 기수 403·없는 기수 404·비로그인 401.
- ruff·mypy·lint-imports·pytest 전체 통과.

## 남은 작업

- FV-1b 화면 PR(`/attendance`, 완료 화면 [내 출결현황에서 보기], 목데이터).
