# 182. 수강생 생년월일·HRD 훈련생 ID 칸 (AT-7a)

- 상태: PR 진행 중
- 관련 PR: (PR 생성 후 기록)
- 관련 결정: `docs/decisions.md` T38·T43·**T46**
- 계획: `docs/implement_plans/attendance_backend.md` AT-7a
- 이전 기록: [181](181_attendance_settings_schedule.md)

## 배경
HRD-Net 수강생 출결 상태 API는 훈련생 ID·이름·생년월일을 준다(T38). 우리 수강생과 맞추려면 생년월일이 필요한데 `students`에는 그 칸이 없었다. Airtable 수강생 테이블을 실제로 읽어 보니 `생년월일` 필드가 있었다. 값은 날짜(`YYYY-MM-DD`)이고 4,482건 중 4,200건에 있다. 그래서 명단 동기화로 생년월일을 받아 두고, HRD 훈련생 ID를 저장할 칸을 먼저 만든다. HRD 클라이언트와 실제 연결은 AT-7b에서 한다.

## 구현 내용
- **레코드 해석** (`academy/domain/roster.py`):
  - `RosterFieldMap.birth_date = "생년월일"`을 읽고 `RosterRecord.birth_date`로 바꾼다.
  - 날짜가 아니거나 비어 있으면 None이다.
  - 생년월일은 원천 사본 `source_fields`에 넣지 않는다. 개인정보를 한 곳에만 두기 위해서다.
- **엔티티·동기화** (`domain/entities.py`, `application/roster_sync.py`):
  - `Student.birth_date`는 Airtable 원천 칸이고 `apply_source`가 갱신한다.
  - 새 수강생에 넣고, 바뀌면 갱신 대상이 된다(`_changes`).
- **모델·마이그레이션 58** (`students`):
  - `birth_date date null`.
  - `hrd_trainee_id varchar(32) null`, 유일 (`cohort_id`, `hrd_trainee_id`).
  - 리포지토리는 `birth_date`만 동기화로 저장한다. `hrd_trainee_id`는 출결 관리가 쓰는 칸이라 명단 저장이 덮어쓰지 않는다.
- **API**: 운영진 수강생 상세(`GET /admin/cohorts/{id}/students/{student_id}`) 응답에 `birth_date`를 더했다. 명단 목록 응답에는 넣지 않았다.
- **OpenAPI**: `openapi.json`·`schema.gen.ts`를 갱신하고, 프론트 수강생 상세 테스트 데이터에 `birth_date: null`을 넣었다. 화면 표시는 하지 않았다.

## 주요 결정 (사용자 결정, T46)
- HRD 훈련생은 이름 + 생년월일로 연결한다. 생년월일 칸을 더하고 Airtable `생년월일`로 채운다.
- 생년월일은 수강생 상세 API에 보여 준다.
- AT-7은 AT-7a(칸·동기화)와 AT-7b(HRD 클라이언트·연결)로 나눈다.

## 발견한 문제와 해결
- **메타 API 권한 없음:** Airtable 토큰에 스키마 읽기 권한이 없어 메타 API(`schema.bases:read`)가 403이었다. 레코드를 읽어 값이 있는 필드 이름과 값의 형식(숫자를 가린 모양)만 모아 확인했다. 실제 값은 출력하지 않았다.

## 검증
- `ruff check .`·`ruff format --check .`·`mypy`·`mypy tests`·`lint-imports`·`pytest`(통합 포함 1,528개) 통과.
- 프론트: `typecheck`·`lint`·`format:check`·수강생 화면 테스트 통과.
- 마이그레이션: `aerich upgrade` → `aerich migrate`("No changes detected") → `aerich downgrade -v 58` → `aerich upgrade`.
- DBML: `@dbml/core` 11 (`dbmlv2`) 파싱 통과.
- 테스트 범위:
  - 단위: 생년월일 해석(형식·빈 값·리스트), `source_fields`에서 뺌.
  - 통합: 동기화로 생성·갱신, 생년월일만 바뀌어도 갱신, HRD 훈련생 ID는 기수 안에서 유일, 명단 저장이 HRD 훈련생 ID를 덮어쓰지 않음.
  - API: 수강생 상세의 `birth_date`.
- 개발 DB:
  - 워커를 다시 띄우고 전체 명단 동기화를 한 번 돌렸다(Airtable 4,482건, 갱신 4,173건).
  - 수강생 4,450명 중 4,173명에 생년월일이 채워졌다.
  - `source_fields`에 생년월일이 들어간 행은 0건이다.

## 남은 작업
- AT-7b HRD 클라이언트·수강생 연결(`HRD_API_KEY`).
- 프론트 수강생 상세 화면의 생년월일 표시(화면 PR).
