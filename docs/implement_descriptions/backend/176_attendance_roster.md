# 176. 출결 수강생 연결 목록·수정 (AT-4a)

- 상태: PR 진행 중
- 관련 PR: (작성 중)
- 관련 결정: `docs/decisions.md` T3·T18·**T31**(새로 추가)
- 계획: `docs/implement_plans/attendance_backend.md` AT-4a
- 이전 기록: [175](175_attendance_slack_channel_create.md)

## 배경
ZEP 로그의 닉네임으로 수강생을 찾으려면(T18) 기수 수강생마다 ZEP 닉네임·Discord ID·일시 감시 제외를 정해 둘 수 있어야 한다. 칸은 AT-1에서 `students`에 만들었고(마이그레이션 43), 이번 PR에서 운영진이 보고 고치는 API를 만든다.

## 구현 내용
### 학사 (`contexts/academy`)
- 값 객체 `StudentAttendanceLink`(`domain/entities.py`): ZEP 닉네임(100자)·Discord ID(17~20자리 숫자)·일시 제외 시작·끝·사유(200자). 시작일이 없으면 끝·사유도 없어야 하고, 시작일이 있으면 사유 필수·끝은 시작 이후. 어기면 `invalid_student_attendance`.
- 리포지토리 `attendance_links(student_ids)`(IN 쿼리 한 번)·`save_attendance_link`(단일 UPDATE). 기수 안 유니크 위반은 인덱스 이름으로 나눠 409 `attendance_nickname_taken`·`attendance_discord_taken`.
- 출결 칸은 명단 동기화의 저장 칸(`fields`)에 없으므로 Airtable 동기화가 덮어쓰지 않는다(통합 테스트로 확인).
- 서비스 `StudentAttendanceService`(`application/student_attendance.py`): 기수 명단(원본 삭제 제외, 이름순) + 연결 값, 저장(바뀐 것이 없으면 그대로, 감사 로그 `academy.student.attendance`에 전후 값).

### 출결 (`contexts/attendance`)
- `application/roster.py`: 기본 닉네임 `과정코드_기수_이름`, 닉네임 출처(`saved`·`default`), 감시 제외 사유(`not_enrolled`·`paused`), 동명이인 표시 `needs_nickname`(수강 중·저장 닉네임 없음·같은 이름이 둘 이상), 저장 규칙(기본값과 같으면 비움, 다른 수강생의 저장값·기본값과 같으면 409, Discord ID 중복 409, 시작일이 없으면 끝·사유 버림).
- composer(`composition/attendance_cohorts.py`)가 학사 서비스로 명단을 읽고 저장한다.
- API (`presentation/roster_router.py`)
  - `GET /admin/cohorts/{cohort_id}/attendance/roster` (`attendance.roster.read`): `items` + `counts{total, monitored, needs_nickname}`. 한 기수 명단 전체라 페이지 없이 준다(기수 수강생은 수십~백여 명).
  - `PUT /admin/cohorts/{cohort_id}/attendance/roster/{student_id}` (`attendance.roster.manage`): 칸 전체를 받아 저장하고 다시 계산한 항목을 돌려준다. 다른 기수의 수강생은 404.
- OpenAPI·프론트엔드 타입 다시 생성.

## 주요 결정 (T31, 사용자 결정)
- '오늘 마지막 관측'은 없앤다.
- 확인 필요 닉네임은 별도 API 없이 명단 항목의 `needs_nickname`으로 표시하고 화면은 "동명이인 - ZEP 닉네임 구분 필요"로 안내한다. 실제로 들어온 닉네임은 AT-6부터.
- 시험 DM은 운영진 본인에게만, 고른 구분의 문구(AT-4b).
- AT-4를 AT-4a(목록·수정)·AT-4b(디스코드 멤버·시험 DM) 두 PR로 나눴다.

## 발견한 문제와 해결
- 학사 도메인에 리포지토리 Protocol을 먼저 만들었으나 쓰는 곳이 없어 되돌리고, 서비스 모듈의 `StudentAttendanceStore` Protocol로 옮겼다.

## 검증
- 단위 `tests/unit/attendance/test_roster.py`(8), 통합 `tests/integration/academy/test_student_attendance.py`(2: 왕복·감사·동기화 보존·기수 유일·검증), API `tests/api/test_attendance_roster.py`(2: 목록·건수·동명이인·저장·충돌·422·404, 권한 401·403).
- ruff·mypy·lint-imports·pytest 전체 1461개 통과, 프론트엔드 `typecheck` 통과.

## 남은 작업
- AT-4b 디스코드 서버 멤버·시험 DM.
- 화면은 FA-3.
