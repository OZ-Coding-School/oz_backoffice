# 193. 출결 정정 기록 (AT-12b)

- 상태: PR 진행 중
- 관련 PR: #335
- 관련 결정: `docs/decisions.md` **T56**(③~⑦·⑨), **T57**
- 계획: `docs/implement_plans/attendance_backend.md` AT-12b
- 이전 기록: [192](192_attendance_history_check.md)

## 배경
AT-12a에서 히스토리를 '정정 불필요'로 확인할 수 있게 했다. 출결을 HRD-Net에서 직권 정정해야 하는 경우에 남길 기록은 아직 없었다. T56에 따라 출결 정정 기록은 히스토리 확인과 따로 만든다. 정정 기록에는 근거 히스토리와 요청 내용을 남긴다. 다시 받은 HRD 값이 요청과 맞으면 '반영됨'이 된다. 세부(T57)는 이번 PR을 시작하며 사용자에게 확인했다.

## 구현 내용
- **도메인** `domain/correction.py`
  - `CorrectionStatus`: 반영 대기(PENDING) → 반영됨(REFLECTED) / 미반영(NOT_REFLECTED) / 취소(CANCELED).
  - `CorrectionRequest`: 요청 HRD 코드(01·02·03·04·05), 입실·퇴실 시각(분, 선택), 사유.
    - 사유는 필수이고 1,000자까지다.
    - 입실은 퇴실보다 빨라야 한다.
  - `create`: 근거 히스토리를 검사하고, 그 히스토리에서 수강생·날짜를 정한다.
    - 근거는 하나 이상, 같은 수강생·같은 날, 모두 확인 필요여야 한다.
    - 이미 '정정 요청함'인 히스토리는 409다.
    - 내일 이후 날짜는 막는다.
  - `update`: 반영 대기면 요청 내용·근거·메모를 고친다. 반영됨·미반영은 메모만 고칠 수 있다. 취소된 정정은 409다.
  - `cancel`: 반영 대기만 취소할 수 있다.
  - `bind` / `unbind`: 근거 히스토리를 '정정 요청함' 확인 완료로 묶거나 확인 대기로 되돌린다.
  - `matches`: 코드가 같고, 요청에 시각을 적었으면 시각도 같아야 한다.
  - `expire_before`: 요청 뒤 30일이 지났는지 볼 기준 시각을 돌려준다.
- **테이블** (마이그레이션 63, DBML)
  - `attendance_corrections`
    - 요청 칸, 요청한 사람·시각, 반영 시각과 그때 HRD 값, 미반영·취소 시각, 취소한 사람.
    - CHECK가 허용 값과 상태별 칸을 검사한다.
    - 부분 유일 인덱스 `uid_attendance_corrections_pending`: (수강생, 날짜)에 반영 대기는 하나다.
  - `attendance_correction_histories`
    - 근거 연결. 정정을 취소해도 연결은 남긴다.
    - 한 히스토리가 취소되지 않은 정정 하나에만 묶이도록 서비스가 막는다. 히스토리를 잠그고 '정정 요청함' 상태를 확인한다.
- **저장소** `TortoiseCorrectionStore`
  - 목록: 만든 순서 최신순(uuid7 id), 커서는 id다.
  - 상태별 건수는 GROUP BY 한 번으로 센다.
  - 단건(잠금 선택), 추가(반영 대기 중복이면 409 `attendance_correction_pending_exists`).
  - 저장: 칸을 고치고 근거 연결을 맞춘다.
  - 그날 반영 대기(잠금), 반영 대기가 있는 기수별 날짜, 30일 미반영 처리(UPDATE 한 번).
  - 히스토리 조회(`TortoiseHistoryStore`)는 묶인 정정 id(`correction_id`, 취소 제외)를 IN 쿼리로 붙인다.
- **서비스** `application/correction.py` `CorrectionService`
  - 만들기·수정·취소는 각각 한 트랜잭션이다.
  - 잠금 순서는 정정 → 히스토리(id 순)다.
  - 근거에서 빠진 히스토리는 확인 대기로, 새로 들어온 히스토리는 '정정 요청함'으로 바꾼다.
  - 수정은 바꿀 칸만 받아 잠금 안에서 합친다.
  - 감사 로그: `attendance.correction.create|update|cancel`(전후).
  - 응답에 다음을 붙인다.
    - 수강생 이름, `hrd_linked`(HRD 훈련생 ID 유무, T57 ②), 요청·취소한 사람 이름.
    - 단건에는 근거 히스토리와 그날 지금 HRD 값도 붙인다.
- **반영 비교** `application/hrd_sync.py`
  - HRD를 받을 때 그날이 오늘보다 이전이면 그날 반영 대기 정정과 비교한다. 지금 일자 행 값에 이번에 받은 값을 덮어 비교한다.
  - 맞으면 '반영됨'으로 바꾸고 그때 HRD 값을 남긴다(T57 ③).
  - `recheck_daily`(06:00)는 어제와 함께, 반영 대기 정정이 있는 지난 날짜를 기수별로 다시 받는다.
  - `expire_corrections`: 처음 요청 뒤 30일이 지난 반영 대기를 '미반영'으로 바꾼다. 워커가 재조회 뒤에 부른다.
    - HRD 설정이 없어도 실행한다. 그래서 워커는 서비스를 항상 만들고, 조회만 `configured`일 때 한다.
  - `HrdSyncResult.reflected`를 추가했다. 워커 로그, [다시 동기화] 응답(`reflected`), 감사 로그에 남긴다.
- **API** `presentation/correction_router.py`
  - `GET /admin/cohorts/{cohort_id}/attendance/corrections?from=&to=&student_id=&status=(여러 개)&cursor=&limit=`(최대 100): 상태별 건수 `counts`를 함께 준다.
  - `GET …/corrections/{correction_id}`: 근거 히스토리(일이 생긴 순)와 그날 HRD 값을 준다.
  - `POST …/corrections`(201): `history_ids`, `requested_code`, `requested_entry_minute`·`requested_exit_minute`(선택), `reason`, `memo`.
  - `PATCH …/corrections/{correction_id}`: 보낸 칸만 바꾼다. 입실·퇴실 시각은 null로 지운다.
  - `POST …/corrections/{correction_id}/cancel`
  - 권한: 조회는 `attendance.monitor.read`, 그 밖은 `attendance.monitor.manage`(기수 범위).
  - 히스토리 응답에 `correction_id`를 추가했다.
- 프론트엔드 `openapi.json`·`schema.gen.ts`를 다시 만들었다.

## 주요 결정 (사용자 결정, T57)
- 반영 비교는 그날이 지난 뒤 받은 값과만 한다. 당일 코드는 퇴실 전까지 02라서, 오늘 날짜에 '결석' 정정을 요청하면 바로 '반영됨'이 될 수 있기 때문이다.
- HRD 미연결 수강생도 정정을 만들 수 있다. 응답의 `hrd_linked=false`로 화면이 Airtable에 HRD-Net 고유 ID를 입력하라고 안내한다.
- '반영됨'은 HRD가 다시 바뀌어도 그대로 둔다.
- 30일은 처음 요청한 시각부터 센다.

## 발견한 문제와 해결
- `attendance_histories`의 확인 CHECK는 확인 대기일 때 결과·확인 시각이 없어야 한다. 그래서 `unbind`가 확인한 사람·시각도 비운다. 메모는 남긴다.
- 반영 대기가 아닌 정정에 근거를 바꾸려 하면 서비스가 빈 목록을 넘긴다. 그러면 도메인이 '고칠 수 없음'(409)으로 막는다. `None`을 넘기면 조용히 무시될 수 있어서다.
- 테스트 도우미가 하루 한 번 유형(`EARLY_EXIT`)을 여러 번 만들다 유일 인덱스에 걸렸다. 재입실로 바꿨다.

## 검증
- 전체 검사:
  - `ruff check`·`ruff format --check`
  - `mypy`·`mypy tests`
  - `lint-imports`(12 계약)
  - `pytest` 1,739개 통과(통합·API 포함)
- 새 테스트:
  - 도메인 27개
  - HRD 동기화 반영 5개(당일은 비교 안 함·코드와 시각·저장된 값 비교·반영 대기 날짜 재조회·30일)
  - 저장소·DB 제약 15개(허용 값·상태별 칸·반영 대기 하나·왕복·근거 연결·`correction_id`·목록·건수·미반영 처리 수)
  - API 6개(만들기·검증·수정·취소·목록·권한)
- 마이그레이션 63: `aerich upgrade` → `aerich migrate`("No changes detected") → `aerich downgrade -v 63` → `upgrade`.
- DBML: `@dbml/core`(dbmlv2) 파싱 61개 테이블.
- 프론트엔드: `typecheck`·`format:check`.

## 남은 작업
- AT-13 알림(Slack 운영진 알림, 수강생 DM). AT-14 현황·일자별 조회·운영 경고.
- 화면(FA)에서 정정 목록·만들기·HRD 미연결 안내를 만든다.
