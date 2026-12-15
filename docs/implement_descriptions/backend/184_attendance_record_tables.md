# 184. 출결 기록 테이블 3개 (AT-8a)

- 상태: PR 진행 중
- 관련 PR: (PR 생성 후 기록)
- 관련 결정: `docs/decisions.md` T39~T43·**T48**
- 계획: `docs/implement_plans/attendance_backend.md` AT-8a
- 이전 기록: [183](183_attendance_hrd_link.md)

## 배경
출결 관리를 다시 설계하면서(T35) 판정 한 건 = 한 행이던 `zep_daily_logs`(T23)를 버리기로 했다. 대신 수강생 × 날짜, 휴식 한 번, 확인 항목 하나를 따로 기록한다(T43). AT-8은 테이블(8a)과 HRD 조회 작업(8b)으로 나눴다(T48). 이 PR은 테이블만 만든다. 읽고 쓰는 코드는 AT-8b(HRD 칸)와 AT-9·AT-12(판정·처리)에서 붙는다.

## 구현 내용
- **값 종류** (`attendance/domain/enums.py`):
  - 더함: `FinalAttendance`, `BreakKind`, `IssueType`, `IssueStatus`, `IssueResult`, `IssueReason`, `HrdRecheckResult`.
  - 지움: `zep_daily_logs` 전용 `ZepEventType`·`LogStatus`·`ResolutionReason`.
  - `LogCategory`는 DM 문구 구분으로만 남겼다. 알림 PR(AT-13)에서 다시 정한다.
- **모델** (`attendance/infrastructure/models/records.py`):
  - `AttendanceDayModel`·`AttendanceBreakModel`·`AttendanceIssueModel`을 더했다.
  - `ZepDailyLogModel`을 지웠다. 발송 큐 모델의 `zep_daily_log` FK도 지웠다.
- **마이그레이션 59** (`59_20261215080536_attendance_records.py`):
  - `attendance_days`:
    - 수강생 × 날짜 유일, (기수, 날짜) 인덱스.
    - HRD 입실·퇴실(분, 0~1439)·코드·이름·처음/마지막/재조회 시각.
    - ZEP 최초 입실·카메라 ON.
    - 휴식 총량·누계·처리된 분(0 이상).
    - 최종 출결 배열은 일곱 값 안에서만, 판별 사유 배열은 20개까지, 마감 시각.
  - `attendance_breaks`:
    - 종류 CAMERA_OFF·ZEP_EXIT, 시작·끝(끝 ≥ 시작)·분, 근거 Slack 메시지 ts·원문.
    - 그달 몇 번째 초과(1부터)와 하루 총량 초과는 CAMERA_OFF만.
    - 진행 중인 구간은 날마다 종류별 하나(부분 유니크).
  - `attendance_issues`:
    - 유형 9개, 상태 OPEN·RESOLVED, 결과 6개·사유 7개.
    - 처리 완료 ⇔ 결과·사유·처리 시각이 모두 있음. 기타는 메모 필수. 휴식 처리 분은 결과가 '휴식 처리'일 때만.
    - HRD 반영 체크는 처리 완료 뒤에만, 재조회 결과는 반영 체크 뒤에만.
    - 같은 날·같은 근거의 같은 유형은 하나(`NULLS NOT DISTINCT` 유니크). 판정 작업을 다시 돌려도 중복이 생기지 않는다.
    - 근거 휴식은 같은 날의 것만 가리킨다(복합 FK (day_id, attendance_break_id) → breaks (day_id, id)).
  - `zep_daily_logs`와 발송 큐의 `zep_daily_log_id`(FK·인덱스)를 지운다.
  - downgrade는 새 테이블을 FK 순서대로 지우고 `zep_daily_logs`를 제약·부분 유니크까지 다시 만든다.
- **DBML**: `zep_daily_logs`와 그 enum 4개를 지우고 새 테이블 3개와 enum 6개를 더했다. 발송 큐 연결 칸도 지웠다.

## 주요 결정 (사용자 결정, T48)
- AT-8은 AT-8a(테이블)와 AT-8b(HRD 조회 작업)로 나눈다.
- 발송 큐는 `zep_daily_log_id`만 지우고, 새 연결 칸은 AT-13에서 더한다.

## 발견한 문제와 해결
- **aerich 생성물 손질:**
  - 지우는 인덱스 이름이 틀렸다(`…85f783` → 실제 `…d5b3e2`).
  - downgrade의 테이블 삭제 순서가 FK를 무시했고, `zep_daily_logs`를 다시 만들지 않았다.
  - 위 세 가지를 직접 고치고 CHECK·부분 유니크·복합 FK를 raw SQL로 더했다.
- **FK 이름:** 확인 항목의 근거 휴식 FK를 `break`로 하면 파이썬 예약어라 `attendance_break`로 했다.

## 검증
- `ruff check .`·`ruff format --check .`·`mypy`·`mypy tests`·`lint-imports`·`pytest`(통합 포함 1,577개) 통과.
- 마이그레이션: `aerich upgrade` → `aerich migrate`("No changes detected") → `aerich downgrade -v 59` → `aerich upgrade`.
- DBML: `@dbml/core` 11 (`dbmlv2`) 파싱 통과.
- 통합 테스트 (`tests/integration/attendance/test_attendance_models.py`):
  - 일자: 기본값, 수강생 × 날짜 유일, 시각 범위·조회 시각 짝·음수·최종 출결 값·사유 개수.
  - 휴식: 왕복, 진행 중 종류별 하나, 끝 < 시작·음수·초과 순번 0·ZEP 퇴실 구간의 초과 표시.
  - 확인 항목: 처리 → HRD 반영 → 재조회 흐름, 처리 완료를 되돌릴 때 반영 체크와 충돌, 근거별 유일, 다른 날 휴식 금지, 걸린 휴식 삭제 금지, 처리·HRD 규칙 위반, 값 CHECK.
  - `zep_daily_logs`가 없어졌는지.

## 남은 작업
- AT-8b HRD 조회 작업(5분 조회·다음 날 재조회)과 일자 행 리포지토리.
- 발송 큐 연결 칸(AT-13).
