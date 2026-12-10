# 178. 수강생 ZEP 닉네임 자동 채우기 (AT-4c)

- 상태: PR 진행 중
- 관련 PR: (작성 중)
- 관련 결정: `docs/decisions.md` **T32·T33**(새로 추가, T18·T31 일부 변경)
- 계획: `docs/implement_plans/attendance_backend.md` AT-4c
- 이전 기록: [176](176_attendance_roster.md) · [177](177_attendance_discord_tools.md)

## 배경
AT-5a 판정 도메인을 만들다가, 닉네임을 `과정코드_기수_이름`으로 해석하고 기본값은 저장하지 않으며 동명이인은 '확인 필요'로 두는 방식(T18·T31)을 바꾸기로 했다(T33). 모든 수강생의 ZEP 닉네임을 미리 저장해 두고, 동명이인은 이름 뒤에 A·B·C를 붙여 처음부터 구분한다. 판정은 저장된 닉네임만 찾으면 된다.

## 구현 내용
### 스키마 (마이그레이션 56)
- `students.zep_nickname_source` varchar(10)(AUTO·MANUAL), `students.zep_nickname_changed_at` timestamptz.
- CHECK `check_students_zep_nickname_source`: 값은 AUTO·MANUAL, 닉네임과 출처는 함께 있거나 함께 없다. DBML 함께 수정.

### 학사
- `domain/zep_nickname.py`
  - `nickname_base`는 `과정코드_기수(2자리 이상)_이름`, `suffix`는 A…Z, AA….
  - `plan_auto_nicknames`는 한 기수를 다시 계산해 바뀌는 수강생만 돌려준다.
  - 동명이인 판단과 순서에는 원천에서 삭제되지 않은 수강생이 모두 들어가고, 순서는 ID(uuid7, 명단에 들어온 순서)다. MANUAL은 자기 차례 자리를 차지하되 값을 그대로 둔다.
  - 원천에서 삭제된 수강생의 AUTO 닉네임은 비운다. 다른 수강생의 MANUAL 값과 겹치는 AUTO 값도 비운다(대소문자 무시).
- 리포지토리
  - `nickname_states(cohort_ids)`
  - `apply_auto_nicknames(values, changed, now)`: A↔B처럼 값을 맞바꾸는 경우에도 유니크가 깨지지 않도록, 바뀌는 행을 먼저 모두 비운 뒤 한 명씩 채운다(바뀌는 행만 대상). 출결 칸 매핑에 출처·자동 변경 시각을 더했다.
- `application/zep_nicknames.py` `ZepNicknameRefresher.refresh(cohort_ids)`
  - 트랜잭션은 부르는 쪽이 연다.
  - 이미 있던 자동 값이 바뀌면 `zep_nickname_changed_at`을 남기고 감사 로그 `academy.student.zep_nickname_auto`를 쓴다. 처음 채우는 값은 기록하지 않는다.
- 다시 계산하는 때
  - 명단 동기화 `_apply` 끝: 같은 트랜잭션에서, 범위의 기수와 새 수강생이 들어간 기수를 다시 계산한다.
  - `StudentAttendanceService.save_link`로 닉네임을 비워 저장할 때: 자동으로 되돌린다.
  - CLI `fill-zep-nicknames`: 모든 기수, 멱등.
- `StudentAttendanceLink`: 출처·자동 변경 시각 칸이 늘었고, 닉네임과 출처를 함께 검증한다.

### 출결
- `application/roster.py`
  - 기본값 계산과 `needs_nickname`을 없앴다. `duplicate_name`은 같은 기수에 같은 이름이 둘 이상이라 A·B·C를 붙였다는 뜻이다.
  - 저장 규칙
    - 닉네임을 비우면 자동으로 되돌린다.
    - 지금 값 그대로면 출처를 유지한다.
    - 다른 값이면 MANUAL로 저장한다.
    - 다른 수강생 닉네임과 겹치면 409를 돌려준다(대소문자 무시).
  - 저장한 뒤 다시 읽어 응답한다.
- API 응답
  - 바뀐 필드: `zep_nickname`(null 가능), `zep_nickname_source`(auto·manual), `zep_nickname_changed_at`, `duplicate_name`.
  - 건수 `counts{total, monitored, duplicate_name, no_nickname}`.
  - 없앤 필드: `default_zep_nickname`·`needs_nickname`.
- composer에 시계를 넣었다(`main.py`).
- OpenAPI·프론트엔드 타입을 다시 생성했다(화면은 아직 없음).

## 주요 결정 (사용자 결정)
- T32
  - 이벤트 시각은 Slack `ts`만 쓴다.
  - AT-5를 5a·5b로 나눈다.
- T33
  - 형식은 `AH_07_홍길동A`(기수 2자리, 동명이인은 모두 붙임), 순서는 명단에 들어온 순서.
  - 나중에 같은 이름이 들어오면 기존을 A로 바꾼다.
  - 이름이 바뀌면 자동 값만 바꾼다.
  - 동명이인 표시를 응답에 준다.
  - 과정코드 대소문자는 가리지 않는다.
- AT-4c를 AT-5a보다 먼저 한다.

## 발견한 문제와 해결
- 기존 통합 테스트가 출처 없이 닉네임만 넣고 있어 새 CHECK에 걸렸다. 테스트 값에 출처를 넣어 고쳤다.

## 검증
- 단위
  - `tests/unit/academy/test_zep_nickname.py`: 2자리·구분자, 첫 채우기 순서, 나중 동명이인, 이름 변경, MANUAL 자리, 원천 삭제·충돌.
  - `tests/unit/attendance/test_roster.py`: 동명이인 표시·제외·출처 규칙·충돌.
- 통합
  - `tests/integration/academy/test_student_attendance.py`: 채우기·A/B 바꾸기·멱등·감사·되돌리기, CHECK.
  - `test_roster_sync`: 동기화 뒤 닉네임.
- API: `tests/api/test_attendance_roster.py`.
- 개발 DB
  - 마이그레이션 56을 `upgrade` → `migrate`("No changes detected") → `downgrade -v 56` → `upgrade`로 확인했다.
  - `fill-zep-nicknames`로 기수 107개, 수강생 4,450명을 채웠다. 동명이인 구분자가 붙은 수강생은 60명이다.
- 그 밖
  - DBML 파서(dbmlv2) 통과.
  - ruff·mypy·lint-imports·pytest 전체 통과, 프론트엔드 `typecheck` 통과.

## 남은 작업
- AT-5a: 파서·저장 닉네임 조회·감시 구간.
- 운영 배포 때 `fill-zep-nicknames` 또는 첫 명단 동기화(`production_notes.md` §4).
