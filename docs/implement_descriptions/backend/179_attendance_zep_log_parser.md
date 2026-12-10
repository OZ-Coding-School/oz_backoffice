# 179. 출결 판정 도메인 ① ZEP 로그 파서·닉네임 조회·감시 구간 (AT-5a)

- 상태: PR 진행 중
- 관련 PR: (작성 중)
- 관련 결정: `docs/decisions.md` T17·T18·T19·T20·**T32·T33**
- 계획: `docs/implement_plans/attendance_backend.md` §4, AT-5a
- 이전 기록: [178](178_attendance_zep_nickname_auto.md)

## 배경
판정 도메인(§4)을 프레임워크·DB 없는 순수 모듈로 만든다. 두 PR 중 첫 번째로, 받은 Slack 메시지를 이벤트로 바꾸고, 닉네임으로 수강생을 찾고, 그날 감시 여부와 감시 구간을 계산하는 부분이다. 상태 전이·판정은 AT-5b.

## 구현 내용 (`contexts/attendance/domain/`)
### `zep_log.py`
- `parse_zep_message(text)`는 `ZepMessage(action, nickname)`을 돌려준다. action은 ENTER·EXIT·CAMERA_ON·CAMERA_OFF이고, 형식이 아니면 None이다.
- 원본 Auto_monitor의 한국어·영어 형식을 받는다.
  - 입장: "님이 교실에 접속했습니다" / "has entered the classroom"
  - 퇴장: "교실에서 나갔습니다·퇴장했습니다·접속을 종료했습니다" / "has exited"
  - 카메라: "님의 카메라가 on/off 되었습니다" / "'s camera has been turned on/off"
- 종류는 이모지가 아니라 문구로 가른다. 그래서 아래 경우도 받는다.
  - 영어 카메라 OFF의 `:camera:`
  - 한글 shortcode `:출입금지_기호:`
  - 굵게 표시 `*닉네임*`
  - 줄바꿈 없는 공백(NBSP)
- `[HH:MM]`과 끝의 `[오후 6:04]`는 읽지 않는다. 시각은 `slack_ts_to_datetime(ts)`로 Slack `ts`에서 얻는다(T32, UTC·마이크로초).

### `nickname.py`
- `NicknameIndex`는 저장된 ZEP 닉네임으로만 수강생을 찾는다(앞뒤 공백·대소문자 무시, T33).
- 결과는 세 가지다.
  - 한 명이면 `Matched`.
  - 여러 기수에 같은 닉네임이 있으면 `Ambiguous`(확인 필요).
  - 없으면 `Unknown`(버린다).
- 형식 해석(`과정코드_기수_이름`)은 하지 않는다. 학사가 미리 채워 둔다(AT-4c).

### `schedule.py`
- `is_monitoring_day`: 수업 요일(ISO)이고 공휴일·휴강일이 아닌 날.
- `is_paused`: 일시 제외 기간. 출결 수강생 연결도 이 함수를 쓴다.
- `DaySchedule.of(settings, day)`는 설정의 한국 시각 분을 그날의 시각으로 바꾼다(24:00은 다음 날 0시). 시각은 입실, `입실 + 유예`, 퇴실, 점심이다.
  - `segments()`: 감시 구간에서 점심을 뺀 조각. 점심이 구간 밖이거나 걸쳐도 맞게 자른다.
  - `in_window(at)`: 그 시각이 감시 구간 안인지.
  - `counted(start, end)`: 구간 안 시간.
  - `reach(start, already, limit)`: 누계가 제한에 닿는 시각(`due`). 점심은 건너뛰고, 이미 닿았으면 다음 구간 시작, 오늘 안에 닿지 않으면 None.

## 주요 결정
- T32: 이벤트 시각은 Slack `ts`만 쓰고, AT-5는 두 PR로 나눈다.
- T33: 닉네임은 저장값만 찾는다(대소문자 무시).
- 초과는 제한보다 클 때다. `reach`는 제한에 닿는 순간을 돌려주고, 초과 여부는 AT-5b가 정한다.

## 검증
- `tests/unit/attendance/test_zep_log.py`: 원본 테스트의 실제 문구 15가지와 버리는 글 5가지, `ts` 변환·잘못된 값.
- `tests/unit/attendance/test_nickname.py`: 대소문자·공백, 여러 기수 같은 닉네임, 형식만 맞는 닉네임은 모름.
- `tests/unit/attendance/test_schedule.py`: 감시일(공휴일·휴강일·주말·토요일 수업), 일시 제외 경계, 구간·점심 걸침, 구간 안 시간, `reach` 경계(점심 건너기·조각 끝에서 딱 닿음·누계·이미 닿음·오늘 안에 못 닿음).
- ruff·mypy·lint-imports·pytest 통과.

## 남은 작업
- AT-5b 상태 전이·판정·`due`·DM 문구.
