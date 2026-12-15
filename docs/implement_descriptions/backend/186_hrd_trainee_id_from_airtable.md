# 186. HRD 훈련생 ID를 Airtable `고유 ID`로 (AT-7c)

- 상태: PR 진행 중
- 관련 PR: (PR 번호)
- 관련 결정: `docs/decisions.md` T46·T47·**T50**
- 계획: `docs/implement_plans/attendance_backend.md` AT-7c
- 이전 기록: [183](183_attendance_hrd_link.md) (이 기록이 연결 방식을 바꾼다)

## 배경
AT-7b(기록 183)는 HRD 훈련생 ID를 이름 + 생년월일로 맞춰 저장했다. 그런데 Airtable 수강생 정보 테이블의 `고유 ID` 필드가 HRD 훈련생 ID였다(사용자 알림). 실제로 확인해 보니 다음과 같았다.
- 값이 있는 레코드 4,276건은 모두 12자리 숫자였다.
- 진행 중 기수 11곳의 HRD 훈련생 469명이 모두 `고유 ID`와 일치했다. 1곳은 HRD 호출이 실패해 대조하지 못했다.

그래서 연결 과정을 없애고 명단 동기화가 이 값을 저장하게 했다(T50).

## 구현 내용
- **명단 해석** (`academy/domain/roster.py`):
  - `RosterFieldMap.hrd_trainee_id = "고유 ID"`. 읽는 필드에는 넣고 `source_fields`에서는 뺀다.
  - 12자리 숫자면 값을 쓰고, 비었으면 None이다. 형식이 틀리면 None으로 두고 `hrd_trainee_id_invalid` 표시를 한다.
  - `duplicate_hrd_trainee_ids`는 같은 기수에서 ID가 겹치는 수강생들을 돌려준다.
- **수강생** (`Student`):
  - `hrd_trainee_id`를 Airtable 원천 칸으로 옮겼다. `apply_source`가 채우고, `clear_hrd_trainee_id`가 비운다.
  - 출결 연결 `StudentAttendanceLink`에서는 뺐다.
- **동기화** (`RosterSyncService`):
  - 형식이 틀린 값은 매핑 실패 `invalid_hrd_trainee_id`로 남긴다. 수강생의 다른 칸은 그대로 동기화한다.
  - 이번에 받은 수강생과 같은 기수의 받지 않은 수강생(원천 삭제 등)을 함께 보고, 겹치는 ID는 모두 비운다. 받은 수강생은 `duplicate_hrd_trainee_id`로 남긴다.
  - 바뀐 행을 먼저 저장하고 새 수강생을 넣는다.
- **저장소** `save_many`: 바꿀 행의 HRD 훈련생 ID를 먼저 비우고 다시 쓴다. 두 수강생이 값을 맞바꿔도 기수 안 유일 제약에 걸리지 않는다.
- **지운 것** (AT-7b 연결):
  - `attendance/domain/hrd_link.py`, `application/hrd_link.py`.
  - `POST …/attendance/hrd/link`, `GET …/attendance/hrd/trainees`, `PUT …/attendance/roster/{id}/hrd`.
  - 작업 `attendance.hrd_link.daily`, `StudentAttendanceService.set_hrd_trainee_ids`, 감사 로그 `academy.student.hrd_trainee`.
- **출결 수강생 연결 목록**: HRD 훈련생 ID를 보여 주기만 한다(`RosterStudent.hrd_trainee_id`). `counts.hrd_unlinked`는 그대로다.
- **CLI `hrd-check`**: `--link`를 없앴다. HRD 훈련생 수, 저장된 ID와 HRD의 일치 수, HRD에만 있는 수, 맞지 않는 수강생의 수강 상태 분포를 보여 준다.
- **프론트**: 명단 동기화 패널의 매핑 실패 사유 이름 두 개(`invalid_hrd_trainee_id`·`duplicate_hrd_trainee_id`)와 OpenAPI 스키마.
- **문서**: DBML note, `external_setup.md` §10, `production_notes.md`(03:30 작업 삭제), 출결 계획(백엔드 AT-7c·리스크, 프론트 FA-3 패널).

## 주요 결정 (사용자 결정, T50)
- 명단 동기화로만 채우고 기존 연결 기능은 모두 지운다. 값은 Airtable에서 고친다.
- 생년월일 칸·동기화·수강생 상세 표시는 그대로 둔다.
- 비었으면 비우고, 형식 오류·같은 기수 중복은 비우고 매핑 실패에 남긴다.
- AT-9 앞에 별도 PR로 한다.

## 발견한 문제와 해결
- 원천에서 지워진 수강생의 예전 값과 겹칠 때, 비운 객체와 저장하는 객체가 달라 값이 남았다. 원천 삭제 목록의 같은 객체를 고치도록 바꿨다(통합 테스트로 재현).
- 같은 문장에서 두 행이 값을 맞바꾸면 즉시 검사되는 유일 인덱스에 걸릴 수 있어, 저장 전에 비우고 다시 쓴다.

## 검증
- `ruff check .`·`ruff format --check .`·`mypy`·`mypy tests`·`lint-imports`·`pytest`(통합 포함) 통과. 프론트 `typecheck`·`lint`·학생 화면 단위 테스트 통과.
- 단위: `고유 ID` 해석(공백·리스트·빈 값·형식 오류), 같은 기수 중복 찾기.
- 통합: 동기화 저장·다른 기수 같은 값 허용·형식 오류 매핑 실패·맞바꾸기·같은 기수 중복(새 수강생 포함)·원천 삭제 수강생과 겹침. 명단 저장(save·save_many)이 출결 칸은 건드리지 않고 HRD 훈련생 ID는 쓰는지.
- API: 연결 목록이 저장된 ID와 미연결 건수를 보여 주고, 지운 API는 없음.
- 실제 Airtable(개발 DB, 전체 동기화 한 번):
  - 조회 4,482건, 갱신 4,249건, Airtable 수강생 4,450명 중 HRD 훈련생 ID 있음 4,233명.
  - 매핑 실패: `duplicate_hrd_trainee_id` 16건, `cohort_not_found` 5건, `invalid_name` 3건.
  - 중복 16건은 모두 종료된 기수 8곳의 서로 다른 수강생(이름·전화번호 다름)이다. 진행 중 기수에는 없다.

## 남은 작업
- 중복 16건은 Airtable에서 바로잡으면 다음 동기화에서 채워진다.
- 출결 수강생 연결 화면(FA-3)에서 HRD 훈련생 ID는 보기만 한다.
