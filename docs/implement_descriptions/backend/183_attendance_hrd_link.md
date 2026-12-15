# 183. HRD 클라이언트·수강생 연결 (AT-7b)

- 상태: PR 진행 중
- 관련 PR: (PR 생성 후 기록)
- 관련 결정: `docs/decisions.md` T38·T46·**T47**
- 계획: `docs/implement_plans/attendance_backend.md` AT-7b
- 이전 기록: [182](182_student_birth_date_hrd_trainee.md)

## 배경
공식 출결은 HRD-Net 월별 출결 API로 확인한다(T38). 그런데 이 API는 훈련생 ID와 이름만 주고 생년월일은 주지 않는다. 같은 기수에 동명이인도 있다. 그래서 수강생 출결 상태 API(이름·생년월일·훈련생 ID)로 한 번 맞춘 결과를 `students.hrd_trainee_id`(AT-7a)에 저장해 두고, 이후 출결은 ID로 붙인다.

## 구현 내용
- **HRD 클라이언트** (`integrations/hrd/client.py`):
  - `HrdClient.trainees(과정 ID, 회차)`: 훈련생 ID·이름·생년월일·상태.
  - `HrdClient.monthly_attendance(과정 ID, 회차, 연, 월)`: 날짜별 코드·이름·입실·퇴실(분).
  - 파서: `returnJSON`은 JSON 문자열(객체여도 받음), 휴가는 코드 없음, `"0000"`은 시각 없음, ID·이름·날짜가 없는 행은 뺀다. 형식이 다르면 503 `hrd_unavailable`.
  - 요청 주소가 실제 API로 302를 보내므로 따라간다. 타임아웃 15초, 실패 로그에는 예외 종류만 남긴다(메시지에 키가 든 URL이 있을 수 있음).
  - `ConsoleHrdClient`: 고정 훈련생 3명(실제 사람 아님), 월별 출결은 비어 있음.
- **설정** (`core/config.py`, `core/hrd.py`, `.env.example`): `HRD_DRIVER`(console·http)·`HRD_API_KEY`. 운영에서 console이거나 http인데 키가 없으면 None(연결 안 됨).
- **키 가리기** (`core/logging.py`): httpx 요청 로그의 `authKey`·`serviceKey` 값을 `***`로 바꾸는 필터. API(`configure_logging`)와 워커 시작(`broker._startup`)에서 한 번 단다.
- **연결 규칙** (`attendance/domain/hrd_link.py`, `plan_links`):
  - 열쇠는 (이름, 생년월일). 이름은 공백을 빼고 대소문자를 무시한다.
  - 이미 연결된 수강생과 이미 누군가에게 연결된 훈련생은 건드리지 않는다.
  - 양쪽에서 정확히 하나씩 맞을 때만 연결한다. 아니면 `no_birth_date`·`not_found`·`ambiguous`로 남기고, 연결되지 않은 훈련생은 'HRD에만 있음'.
- **서비스** (`attendance/application/hrd_link.py`, `HrdLinkService`):
  - `auto_link`(버튼·작업), `trainees`(수동 연결용 목록, 저장하지 않음), `set_link`(연결·해제), `auto_link_ongoing`(진행 중 기수 전부, 기수마다 실패 코드만 남기고 계속).
  - 해제는 HRD를 부르지 않는다. 다른 수강생에게 연결된 훈련생이면 409 `attendance_hrd_trainee_taken`.
- **학사 쪽 저장** (`academy/application/student_attendance.py`):
  - `set_hrd_trainee_ids`: 한 트랜잭션, 바뀐 행만 저장하고 감사 로그 `academy.student.hrd_trainee`(전·후 훈련생 ID).
  - 리포지토리는 유일 제약 위반을 409로 바꾼다.
  - 기존 출결 칸 저장(`save_link`)은 HRD 훈련생 ID를 바꾸지 않고 그 감사 로그에도 넣지 않는다.
- **조립** (`composition/attendance_cohorts.py`): 명단에 생년월일·HRD 훈련생 ID, 기수의 HRD 과정 ID·회차(`hrd_course`), 진행 중 기수.
- **API** (`attendance/presentation/roster_router.py`):
  - `POST /admin/cohorts/{id}/attendance/hrd/link` (`attendance.roster.manage`): 새로 연결·이미 연결 수, 못 맞춘 수강생(이유), HRD에만 있는 훈련생.
  - `GET /admin/cohorts/{id}/attendance/hrd/trainees` (`attendance.roster.read`): HRD 훈련생과 연결된 수강생.
  - `PUT /admin/cohorts/{id}/attendance/roster/{student_id}/hrd` (`attendance.roster.manage`): `{trainee_id}` 연결, null이면 해제.
  - 연결 목록 응답에 `hrd_trainee_id`, 건수에 `hrd_unlinked`.
  - 오류: 404 `hrd_course_missing`(기수에 HRD 과정 ID 없음)·`hrd_trainee_not_found`, 503 `hrd_not_configured`·`hrd_unavailable`.
- **작업** (`workers/tasks/attendance.py`): `attendance.hrd_link.daily` 매일 03:30 KST. HRD 설정이 없으면 건너뛰고 기수별 결과를 건수로만 로그에 남긴다. 새 작업 모듈이라 `docker-compose.yml` worker·scheduler 명령에 더했다.
- **CLI** `hrd-check <기수 ID> [--link]`: 개인정보 없이 건수만(훈련생 수, 자동 연결 미리 보기·실제 저장, 못 찾은 수강생의 수강 상태, 이번 달 출결 행·날짜, 오늘 입실·퇴실 수와 코드 분포).
- **문서**: `external_setup.md` §10, `production_notes.md` 환경 변수·작업 모듈·정기 작업.
- **OpenAPI**: `openapi.json`·`schema.gen.ts` 갱신. 화면은 FA 단계에서 만든다.

## 주요 결정 (사용자 결정, T47)
- 연결은 `hrd_trainee_id`에 저장한다(월별 출결에 생년월일이 없고 동명이인이 있기 때문).
- 자동 연결은 [HRD 연결] 버튼 + 매일 03:30 진행 중 기수.
- 못 맞춘 수강생은 응답과 연결 목록 상태로 보여 주고, 그때 불러온 HRD 목록에서 손으로 고른다.

## 발견한 문제와 해결
- **302 이동:** 계획의 요청 주소가 실제 API 주소(`/hrdp/api/apipo/…`)로 302를 보낸다. 처음에는 따라가지 않아 실패했다 → `follow_redirects=True`.
- **`returnJSON`이 문자열:** 응답 안의 `returnJSON`이 객체가 아니라 JSON 문자열이다 → 문자열이면 한 번 더 해석한다(객체도 받음).
- **키 노출 위험:** 인증키가 쿼리로 가서 httpx INFO 로그(요청 URL)와 예외 메시지에 들어갈 수 있다 → 로그 필터로 가리고, 실패 로그는 예외 종류만, 예외 체인(`from None`)도 끊었다. 302 이동 URL의 로그도 같은 필터로 가려진다.
- **출결 칸 저장과 섞임:** 연결 칸에 HRD 훈련생 ID를 더하자 기존 출결 칸 저장의 감사 로그에 그 값이 같이 들어갔다 → `save_link`는 이전 값을 그대로 두고 감사 로그에서 뺐다.

## 실제 호출 확인 (2026-12-15 16:5x KST, 로컬 `HRD_DRIVER=http`, 저장하지 않은 미리 보기)
| 기수 | 수강생 | HRD 훈련생(생년월일 있음) | 자동 연결 | 못 찾음(수강 상태) | 여럿·HRD에만 | 이번 달 출결 | 오늘 행: 입실·퇴실, 코드 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| BX 4기 | 67 | 50 (50) | 50 | 17 (중도 하차 14·수강 중 3) | 0·0 | 564행, 11일 | 49: 46·3, `02` 46·`05` 3 |
| UD 1기 | 62 | 57 (57) | 57 | 5 (중도 하차 5) | 0·0 | 653행, 11일 | 53: 49·48, `01` 42·`03` 3·`02` 5·`05` 2·`04` 1 |
| BX 3기 | 65 | 56 (56) | 56 | 9 (중도 하차 9) | 0·0 | 633행, 11일 | 52: 47·2, `02` 50·`05` 2 |

- HRD 훈련생은 모두 하나씩 맞았다. 못 찾은 수강생은 대부분 중도 하차라 HRD 목록에 없다. BX 4기의 수강 중 3명은 수동 연결 대상이다.
- **당일 반영:** 입실·퇴실 시각은 당일 조회에 바로 나온다. 출결 코드는 퇴실 전까지 `02`(결석)이고, 퇴실하면 `01`(출석)·`03`(지각) 등으로, 일찍 나가면 `05`(조퇴)로 바뀐다. 당일 판단은 입실·퇴실 시각으로 하고 확정 코드는 다음 날 재조회로 받는다(AT-8·AT-9).
- 개발 DB에는 연결을 저장하지 않았다(`--link` 미실행). 로컬 `.env`의 드라이버는 console 그대로다.

## 검증
- `ruff check .`·`ruff format --check .`·`mypy`·`mypy tests`·`lint-imports`·`pytest`(통합 포함) 통과.
- 프론트: OpenAPI 재생성 후 `typecheck` 통과.
- 테스트 범위:
  - 단위: 시각 파서 경계, 훈련생·월별 출결 파서(문자열·객체 `returnJSON`, 빠진 행, 잘못된 형식), 요청 파라미터, 302 따라가기, 실패 시 키가 로그·예외에 없음, 드라이버 고르기, 로그 키 가리기, 연결 규칙(공백·대소문자, 생년월일 없음, 못 찾음, 여럿 양쪽, 이미 연결·이미 쓰인 훈련생), 서비스(저장·재실행, 목록, 수동 연결 404·409·해제, 설정 없음·과정 없음, 진행 중 기수 실패 계속).
  - 통합: 바뀐 행만 감사 로그, 다른 기수는 같은 ID 허용, 같은 기수 409와 함께 되돌림, DB 유일 제약.
  - API: 자동 연결 → 목록 상태 → 재실행 → 훈련생 목록 → 수동 연결 409·404·성공 → 해제, 과정 없음 404, 권한 401·403.

## 남은 작업
- AT-8 기록 테이블과 HRD 조회 작업(5분·다음 날 재조회).
- 수강생 연결 화면의 [HRD 연결]·수동 연결(FA 단계), 수강생 상세의 생년월일 표시.
