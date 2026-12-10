# 177. 출결 디스코드 서버 멤버·시험 DM (AT-4b)

- 상태: PR 진행 중
- 관련 PR: (작성 중)
- 관련 결정: `docs/decisions.md` T10·T31
- 계획: `docs/implement_plans/attendance_backend.md` AT-4b
- 이전 기록: [176](176_attendance_roster.md)

## 배경
수강생 패널에서 Discord ID를 직접 입력하지 않고 기수 디스코드 서버 멤버 중에서 고르고, 저장된 DM 문구가 실제로 어떻게 보이는지 운영진이 본인 DM으로 확인할 수 있게 한다(T31).

## 구현 내용
### Discord 포트·게이트웨이 (`domain/messaging.py`, `infrastructure/messaging.py`)
- `DiscordDirectory`에 `guild_members(guild_id)`(봇 제외, 이름은 서버 별명 > 표시 이름 > 사용자 이름)·`send_direct_message(user_id, content)`를 더했다.
- Discord 오류 코드를 이유로 나눈다: 50007 → `dm_blocked`, 10013·50035 → `unknown_user`, 그 밖은 `http_{status}`.
- 연결 서비스 `discord_for_use()`: console이면 None, 설정이 없으면 503 `discord_not_configured`.

### 서비스 (`application/discord_tools.py`)
- `members(cohort_id)`: 기수 서버가 없으면 422 `discord_guild_not_linked`, 봇이 서버에 없으면 422 `discord_bot_not_in_guild`, 호출 실패는 503 `discord_unavailable`. 멤버마다 그 Discord ID로 연결된 이 기수 수강생을 함께 주고 이름순으로 정렬. console이면 빈 목록.
- `send_test(cohort_id, category, student_id, actor_id)`: DM 구분(지각·미입실·조기 퇴실·회당/총량 휴식 초과)이 아니면 422 `invalid_dm_category`, 요청한 운영진의 직원 디스코드 ID가 없으면 422 `staff_discord_id_missing`, 다른 기수 수강생이면 404. 저장된 설정(없으면 기본 문구)의 그 구분 문구에서 `{이름}`을 수강생 이름(없으면 운영진 이름)으로 바꾸고 앞에 `[시험] `을 붙여 **운영진 본인에게** 보낸다. DM이 막혔으면 422 `discord_dm_blocked`, 없는 사용자는 422 `discord_unknown_user`. console이면 보내지 않고 `sent=false`로 문구만 준다.
- composer의 직원 정보(`AlertStaffMember`)에 `discord_user_id`를 더했다.

### API (`presentation/roster_router.py`)
- `GET /admin/cohorts/{cohort_id}/attendance/discord/members` (`attendance.roster.read`): `items[{id, name, username, student_id, student_name}]`.
- `POST /admin/cohorts/{cohort_id}/attendance/discord/test` (`attendance.roster.manage`): 요청 `{category, student_id?}`, 응답 `{sent, content}`.
- OpenAPI·프론트엔드 타입 다시 생성.

## 주요 결정
- T31 그대로(시험 DM은 운영진 본인에게만, 고른 구분의 문구). 감사 로그는 남기지 않는다(본인에게 보내는 확인용이라 데이터가 바뀌지 않음).

## 검증
- 단위 `tests/unit/attendance/test_discord_tools.py`(멤버 정렬·연결 수강생, 서버 없음·봇 없음·실패·console, 문구 치환·기본 문구·console, 오류 코드 6가지, 다른 기수 404).
- API `tests/api/test_attendance_discord_tools.py`(멤버·서버 미연결 422·범위 403·401, 시험 DM 발송·구분 422·404·디스코드 ID 없음 422·조회 권한 403).
- ruff·mypy·lint-imports·pytest 전체 1473개 통과, 프론트엔드 `typecheck` 통과.

## 남은 작업
- AT-5 판정 도메인. 화면은 FA-3(수강생 패널에서 멤버 고르기·[시험 발송]).
