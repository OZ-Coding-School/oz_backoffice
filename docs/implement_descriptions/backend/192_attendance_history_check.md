# 192. 출결 히스토리 조회·확인 (AT-12a)

- 상태: PR 진행 중
- 관련 PR: #334
- 관련 결정: `docs/decisions.md` **T56** (T53 ⑤·T54 ④ 세부)
- 계획: `docs/implement_plans/attendance_backend.md` AT-12a
- 이전 기록: [191](191_attendance_tick.md)

## 배경
AT-10c·AT-11까지 ZEP 이벤트와 하루 마감이 참고·확인 필요 히스토리를 쌓았지만, 운영진이 보고 확인할 API는 아직 없었다. 사용자 결정(T56)으로 AT-12는 둘로 나눴다. 이 PR(AT-12a)은 히스토리 목록·단건·확인을 만든다. 출결 정정 기록은 AT-12b에서 한다.

## 구현 내용
- **도메인** `domain/history_check.py`
  - `HistoryRecord`(히스토리 + 근거 구간), `HistoryQuery`(기간·수강생·유형·확인 상태·커서·개수).
  - `check`: 확인 필요 히스토리만 '정정 불필요'로 확인한다.
    - 메모는 앞뒤 공백을 지우고 1,000자까지다.
    - 다시 고르면 확인한 사람·시각·메모를 마지막 것으로 바꾼다.
    - '정정 요청함'(AT-12b 정정 기록에 묶임)이면 409다.
    - 휴식 처리는 ZEP 퇴실 구간이 근거인 재입실만 고를 수 있다. 값이 바뀔 때만 돌려준다.
  - `daily_break_exceeded`: 닫힌 휴식(카메라 OFF + 휴식으로 본 ZEP 퇴실)을 시작 순으로 더한다.
    - 1분 작업과 같이 구간마다 올림한 분을 쓴다.
    - 하루 총량(수강 준비 완료 시각 기준)보다 많아지면 '하루 휴식 초과'(확인 필요)를 만든다.
    - 시각은 넘게 만든 구간 안에서 총량에 닿은 때다.
- **저장소** `TortoiseHistoryStore`
  - 목록: 일이 생긴 시각 최신순(같으면 id). 커서는 마지막 항목 id이고, (시각, id) 키셋으로 다음을 읽는다.
  - 건수: 확인 대기·확인 완료·참고를 확인 상태 조건만 빼고 같은 조건으로 센다.
  - 단건(행 잠금 선택), 확인 칸 저장, `counted_as_break` 표시, 그날 구간, 그날 '수강 준비 완료' 시각.
  - 근거 구간은 IN 쿼리 한 번으로 붙인다.
- **서비스** `application/history_check.py` `HistoryCheckService`
  - 목록·단건에 수강생 이름(기수 명단)과 확인한 사람 이름을 붙인다. 이름은 composer `user_names`로 가져온다.
  - 확인은 한 트랜잭션 안에서 처리한다. 순서는 다음과 같다.
    1. 히스토리를 잠근다.
    2. 확인 규칙을 적용하고 저장한다.
    3. 휴식 처리 값을 바꾼다.
    4. 켰고 그날 '하루 휴식 초과'가 없으면 하루 총량을 다시 본다.
    5. 감사 로그 `attendance.history.check`를 남긴다. 전후 상태와 '하루 휴식 초과' 추가 여부를 적는다.
  - 끈다고 '하루 휴식 초과'를 지우지 않는다(T56 ⑧).
- **API** `presentation/history_router.py`
  - `GET /admin/cohorts/{cohort_id}/attendance/histories?from=&to=&student_id=&type=(여러 개)&check=pending|done|reference&cursor=&limit=`(최대 100)
  - `GET …/histories/{history_id}`
  - `POST …/histories/{history_id}/check` `{memo, counted_as_break}`
  - 조회는 `attendance.monitor.read`, 확인은 `attendance.monitor.manage`. 기수 범위로 막는다.
- **권한 설명**(코드 그대로, T56 ①)
  - 출결 현황 조회: '현황·히스토리·출결 정정 기록·…'.
  - 출결 현황 관리: '히스토리 확인·출결 정정 기록, 날짜별 HRD 다시 동기화'.
  - 알림 발송 관리: '판정 기록 사유 처리'를 지웠다.
- 프론트엔드 `openapi.json`·`schema.gen.ts`를 다시 만들었다.

## 주요 결정 (T56, 사용자 결정)
- 출결 현황 권한을 쓴다. 확인 완료 뒤에도 결과·메모를 다시 고를 수 있다.
- 확인 API의 결과는 '정정 불필요'만이다. 정정 기록은 따로 만들고 근거 히스토리는 자동으로 '정정 요청함'이 된다(AT-12b).
- 휴식 처리는 재입실 확인의 스위치다. 켜면 하루 총량을 다시 본다.
- 조회는 목록 + 단건, PR은 AT-12a·AT-12b 둘이다.
- 정정 기록 칸·반영 비교(06:00 재조회·30일)·반영 전 수정·취소는 AT-12b에서 구현한다.

## 검증
- `ruff check .`, `ruff format --check .`, `mypy`, `mypy tests`, `lint-imports`, `pytest` 전체 통과(통합 포함).
- 프론트엔드 `api:schema`·`api:gen`·`typecheck`.
- 테스트
  - `tests/unit/attendance/test_history_check.py`: 확인·다시 고르기·참고 히스토리·정정 묶임·메모 길이·휴식 처리 대상, 하루 총량(준비 없음·같으면 아님·넘음과 시각·지각 입실 총량).
  - `tests/api/test_attendance_histories.py`: 목록 순서·건수·확인 상태·유형 여러 개·기간·커서, 단건·다른 기수 404, 확인 + 휴식 처리 → '하루 휴식 초과' 추가·다시 고르기·감사 로그, 오류 코드, 401·403·다른 기수 403.

## 남은 작업
- AT-12b 출결 정정 기록 → AT-13 알림 → AT-14 조회·운영 경고.
