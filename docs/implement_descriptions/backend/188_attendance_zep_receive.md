# 188. ZEP 로그 수신 연결 (AT-10)

- 상태: PR 진행 중
- 관련 PR: #PR
- 관련 결정: `docs/decisions.md` T17·T18·T31·T43·T51·**T52**
- 계획: `docs/implement_plans/attendance_backend.md` §2.4·§2.6, AT-10
- 이전 기록: [187](187_attendance_judgement.md)

## 배경
AT-9에서 만든 판정 도메인(`state.py`)을 실제 ZEP 로그에 연결한다. ZEP가 Slack 채널에 남기는 입장·퇴장·카메라 ON·OFF 메시지를 Slack Events API로 받아(T17) 수강생을 찾고(T18), 수강생 하루 상태를 바꿔 일자·휴식·확인 항목 행에 저장한다.

## 구현 내용
- **API** `POST /api/v1/integrations/slack/events` (`attendance/presentation/slack_events_router.py`, 인증 없음)
  - 받은 본문 그대로 Slack 서명(±300초)을 확인한다. 틀리면 401 `slack_signature_invalid`.
  - `url_verification`이면 `challenge`를 돌려준다.
  - `team_id`가 `SLACK_WORKSPACE_ID`와 다르거나(비어 있어도) 403 `slack_workspace_mismatch`.
  - `event_callback`의 `message` 중 subtype이 없거나 `bot_message`(ZEP 연동 글)인 것만 처리한다. 수정·삭제·입장 알림 등은 200으로 받고 버린다.
  - 응답은 `{ok: true}`. 처리 중 오류면 5xx라 Slack이 다시 보낸다.
- **서비스** `application/zep_ingest.py` `ZepIngestService.receive`
  - 처리 순서: 파서 → 이 채널을 쓰는 감시 중(RUNNING) 기수 중 그날이 감시일인 기수 → 그 기수들의 감시 대상(수강 중·일시 제외 아님·닉네임 있음) 닉네임 → 수강생 잠금 → 상태 읽기·다시 만들기 → `apply_event` → 저장(한 트랜잭션) → 커밋 뒤 Redis 상태·다음 확인 시각.
  - 결과(`IngestOutcome`): 적용, ZEP 형식 아님, 감시 대상 아님, 모르는 닉네임, 여러 기수에 같은 닉네임, 순서 지난 이벤트.
- **도메인** `domain/zep_ingest.py`
  - `StoredState`: 상태 + 만들 때의 감시 시작 시각.
  - `ZepDaySnapshot`: 기록에서 읽은 그날 값.
  - `starts_fresh`·`initial_state`: 처음부터 지켜본 상태인지 상태를 모름인지(T52 ②).
- **판정 보완** `domain/state.py`
  - 진행 중 휴식·퇴실 구간 행을 분이 바뀔 때마다 다시 쓴다(`OpenInterval.written_minutes`, T52 ③).
  - AT-9에서는 만들 때·표시가 바뀔 때만 썼다.
- **저장소**
  - `TortoiseZepRecordStore`
    - `save_zep`: 일자 행을 `INSERT … ON CONFLICT (student_id, attend_date) DO UPDATE`로 저장하고, ZEP·휴식 칸만 바꾼다(HRD 칸은 그대로). 구간 행은 id로 upsert하고 시작 근거는 그대로 둔다. 확인 항목은 `ON CONFLICT DO NOTHING`이라 재시도해도 하나이고, 처리된 항목도 다시 열지 않는다.
    - `zep_snapshot`: 첫 입장·카메라 ON 시각, 닫힌 카메라 OFF 휴식 분 합, 휴식 처리 분, 그달 1회 제한 초과 수(그날 포함), 하루 총량 초과 여부.
    - `close_open_intervals`: 끝 = 시작 + 저장한 분, 끝 근거 없음.
  - `TortoiseAttendanceSettingsRepository.list_running_by_channel`.
- **Redis** `infrastructure/zep_state.py` `RedisZepStateStore`
  - `oz:attendance:student:{cohort}:{student}`: 상태 JSON, 2일 TTL. 읽을 수 없는 값은 없는 것으로 본다.
  - `oz:attendance:due`: 정렬 집합. 다음 확인 시각이 없으면 지운다. AT-11의 1분 작업이 쓴다.
  - `oz:attendance:lock:{cohort}:{student}`: 잠금 10초. 5초 동안 잡지 못하면 503 `attendance_student_busy`(Slack이 다시 보냄).
- **문서**: `external_setup.md` §9 Request URL 안내·수신 확인 항목.

## 주요 결정 (사용자 결정, T52)
1. 감시 중이고 감시일인 기수의 ZEP 로그 채널 이벤트는 그날 0시부터 모두 받는다. 감시 시작 전의 이른 입실도 놓치지 않는다.
2. Redis 상태가 없을 때 처음부터 지켜본 상태로 보는 경우: 감시 시작 시각이 그날 0시 이전이고 그날 일자 행에 ZEP 값이 없을 때만. 그 밖에는 상태를 모름으로 시작하고, 누계는 기록에서 읽는다. 상태에 감시 시작 시각을 함께 저장해 두어, 감시를 다시 켜면 상태를 모름으로 다시 시작한다.
3. 진행 중으로 남은 구간은 마지막으로 알던 때에 닫는다. 이를 위해 진행 중 구간 행은 분이 바뀔 때마다 저장한다.

## 구현하며 정한 세부 (결정 범위 안)
- 받는 subtype은 없음·`bot_message`뿐이다. 원본은 `bot_id`를 따로 거르지 않는다. 우리 봇은 ZEP 로그 채널에 ZEP 형식 글을 쓰지 않으므로 파서에서 버려진다.
- 모르는 닉네임과 여러 기수에 같은 닉네임은 버리고 건수를 따로 남기지 않는다(T31로 확인 필요 닉네임 API를 없앰). 운영 경고는 AT-14에서 다시 본다.
- 확인 항목이 생기면 로그에 기수·수강생 ID와 유형만 남긴다(닉네임·이름은 남기지 않음).

## 발견한 문제와 해결
- Tortoise `execute_query`는 `INSERT … RETURNING`의 행을 돌려주지 않아 `execute_query_dict`로 바꿨다.
- 처음에는 Redis를 `request.app.state`에서 바로 꺼냈는데, 테스트의 의존성 교체가 적용되지 않았다. `Depends(get_redis)`로 받도록 고쳤다.

## 검증
- `ruff check .`·`ruff format --check .`·`mypy`·`mypy tests`·`lint-imports`·`pytest`(통합 포함 1,691개) 통과.
- 단위 `tests/unit/attendance/test_zep_ingest.py`
  - 시작 규칙(0시 경계·ZEP 값).
  - 수신: 적용과 다음 확인 시각, 0시 직후 이벤트, 대소문자, ZEP 형식 아님·다른 채널·모르는 닉네임·잘못된 ts, 감시 기수 없음·공휴일·휴강일·주말, 수강 중 아님·일시 제외·닉네임 없음, 두 기수 같은 닉네임, 함께 쓰는 채널, 순서 지난 이벤트.
  - 다시 만들기: 오늘 켬 → 입실 지연 판정 안 함, 다시 켬 → 남은 구간 닫고 누계 다시 읽음, 전날 상태.
  - Redis: JSON 왕복, TTL·정렬 집합, 깨진 값, 잠금 배타.
- 단위 `test_state.py`: 진행 중 휴식 행을 분이 바뀔 때마다 쓰는지.
- 통합 `tests/integration/attendance/test_zep_record_store.py`: HRD 행 위 ZEP 칸 upsert, 구간 upsert·확인 항목 한 번(재시도), 처리된 항목 다시 열지 않음, 스냅숏(닫힌 휴식만·그달만·하루 총량 초과·휴식 처리 분), 남은 구간 닫기, 진행 중 구간 유일 제약, 감시 중·채널별 설정 조회.
- API `tests/api/test_attendance_slack_events.py`: `url_verification`, 서명 틀림·오래된 서명 401, 다른 워크스페이스 403, 실제 판정·저장(입실 지연)·Redis 다음 확인 시각·재시도 중복, 버리는 메시지 5종 200, `bot_message` 처리.
- OpenAPI 스키마·프론트 타입 재생성.
- 실제 Slack 수신은 아직 확인하지 않았다. 개발용 Slack 앱의 Request URL에 넣을 공개 주소(터널)가 필요하다.

## 남은 작업
- AT-11 1분 작업: `oz:attendance:due`가 지난 수강생에 `advance`를 부르고, 하루 마감·최종 출결을 계산한다.
- 실제 ZEP 로그 채널로 수신을 확인한다(개발용 Slack 앱 + 터널).
