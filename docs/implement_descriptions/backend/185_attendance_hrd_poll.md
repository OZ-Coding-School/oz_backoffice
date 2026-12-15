# 185. HRD 출결 조회 작업 (AT-8b)

- 상태: PR 진행 중
- 관련 PR: (PR 번호)
- 관련 결정: `docs/decisions.md` T38·T40·T47·**T49**
- 계획: `docs/implement_plans/attendance_backend.md` AT-8b
- 이전 기록: [184](184_attendance_record_tables.md)

## 배경
공식 출결은 HRD-Net이다(T38). 당일 입실·퇴실 시각은 HRD에 바로 반영되지만 출결 코드는 퇴실 전까지 `02`라서 확정 코드는 다음 날 다시 받아야 한다(기록 183). 이 PR은 AT-8a에서 만든 `attendance_days`의 HRD 칸을 채우는 조회 작업과 다음 날 재조회, 날짜별 다시 동기화 버튼 API를 만든다.

## 구현 내용
- **도메인** (`attendance/domain/hrd_sync.py`):
  - `poll_dates`: 지금 조회할 날짜. 어제·오늘 중 감시일(수업 요일·공휴일·휴강일 제외)이면서 감시 시작 ≤ 지금 < 다음 날 00:10인 날.
  - `recheck_result`: 확인 항목 결과(외출·지각·조퇴·결석)와 HRD 코드(04·03·05·02)가 같으면 일치, 아니면 불일치. 그날 HRD 행이 없어도 불일치.
  - 저장소 Protocol `AttendanceRecordStore` (`domain/repositories.py`).
- **저장소** (`TortoiseAttendanceRecordStore`):
  - 새 수강생 행은 `bulk_create`(동시에 만든 행이 있으면 건너뛰고 다음 조회에서 맞춘다).
  - 값이 바뀐 행만 HRD 칸을 고친다. 받은 행은 모두 마지막 조회 시각(재조회면 재조회 시각도)을 남기고, ZEP 값으로 먼저 만든 행은 처음 받은 시각도 채운다.
  - 'HRD 반영'을 체크한 확인 항목 조회, 재조회를 기다리는 날짜, 일치·불일치 저장.
- **서비스** (`application/hrd_sync.py` `HrdAttendanceSyncService`):
  - `poll()`: 진행 중 기수 × `poll_dates`. 기수마다 실패해도 계속하고 오류 코드만 남긴다.
  - `recheck_daily()`: 어제가 감시일이면 어제 + 오늘 이전에 반영 체크했는데 재조회하지 않은 날.
  - `resync(cohort_id, day)`: 버튼. 오늘 이후면 422 `attendance_hrd_sync_future`, 감사 로그 `attendance.hrd.resync`(날짜·건수).
  - HRD 월별 출결은 날짜가 걸친 달마다 한 번씩 받는다. 연결되지 않은 HRD 행은 저장하지 않고 건수만 센다.
  - HRD 설정이 없으면 작업은 건너뛰고 버튼은 503 `hrd_not_configured`, HRD 과정 ID가 없으면 404 `hrd_course_missing`.
- **조립**: `app/composition/attendance_cohorts.py`에 공휴일 조회 `public_holidays(start, end)`를 더했다.
- **작업** (`app/workers/tasks/attendance.py`): `attendance.hrd.poll`(5분마다), `attendance.hrd.recheck`(매일 06:00 KST). 로그에는 건수만 남긴다.
- **API** `POST /admin/cohorts/{cohort_id}/attendance/hrd/sync` `{date}` → `{date, hrd_rows, created, updated, unlinked, recheck_match, recheck_mismatch}`. 권한 `attendance.monitor.manage`(권한 설명에 '날짜별 HRD 다시 동기화'를 더함).
- **문서**: `production_notes.md` §5 작업 두 줄.

## 주요 결정 (사용자 결정, T49)
- 다음 날 재조회는 06:00 자동 한 번 + 날짜별 [다시 동기화] 버튼.
- 5분 조회는 감시 켜짐과 무관하게 진행 중 기수 전부의 감시일.
- 연결되지 않은 HRD 행은 건너뛰고 건수만 남김.
- 일자 행은 HRD·ZEP 값이 처음 올 때 만든다.
- 버튼 권한은 출결 현황 관리(`attendance.monitor.manage`).

## 발견한 문제와 해결
- 응답 모델의 칸 이름 `date`가 `datetime.date` 타입 이름과 겹쳐 pydantic이 모델을 만들지 못했다. 타입을 `dt.date`로 적어 해결했다.

## 검증
- `ruff check .`·`ruff format --check .`·`mypy`·`mypy tests`·`lint-imports`·`pytest`(통합 포함 1,599개) 통과.
- 단위 (`tests/unit/attendance/test_hrd_sync.py`): 조회 구간 경계(감시 시작·자정 + 10분·금요일 꼬리·주말·공휴일·휴강일), 일치·불일치, 서비스 — 만들기 → 바뀐 것만 고침, 연결 안 된 행 건수, 설정 없음·HRD 실패·과정 없음, 재조회 날짜·달마다 한 번 호출, 버튼 미래 날짜·감사 로그.
- 통합 (`tests/integration/attendance/test_attendance_record_store.py`): 만들기·고치기·조회 시각·ZEP 행의 처음 받은 시각, 반영 체크한 확인 항목·재조회 기다리는 날짜·일치 저장.
- API (`tests/api/test_attendance_roster.py`): 200(console 드라이버라 0건), 422 미래, 404 과정 없음, 401·403(조회 권한·다른 기수).
- OpenAPI 스키마·프론트 타입 재생성.
- 실제 HRD 호출은 기록 183에서 확인한 클라이언트를 그대로 쓴다. 개발 DB에는 아직 HRD 연결을 저장한 기수가 없어 실제 동기화는 하지 않았다.

## 남은 작업
- AT-9 판정 도메인에서 HRD 값(입실·퇴실 시각, 확정 코드)을 최종 출결 계산에 쓴다.
- AT-12에서 'HRD 반영' 체크 API를 만들면 재조회가 그 항목을 매긴다.
