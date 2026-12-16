# 195. 출결 Slack 알림 버튼·사유 창 (AT-13b-1)

- 상태: PR 진행 중
- 관련 PR: #337
- 관련 결정: `docs/decisions.md` **T58** ③⑤, **T59** ⑤
- 계획: `docs/implement_plans/attendance_backend.md` AT-13b
- 이전 기록: [194](194_attendance_slack_alert.md)

## 배경
AT-13a에서 수업 중 확인 필요 히스토리를 Slack 과정 알림 채널로 바로 보냈다. 이 알림에는 [정정 처리 ↗] 링크만 있었다. T58 ③에 따라 Slack에서 바로 [정정 불필요]·[휴식으로 처리]를 누르고 사유를 적어 처리할 수 있게 한다. AT-13b는 PR 둘로 나눴다(T59 ⑤). 이 PR은 버튼·사유 창이고, 08:00 아침 요약은 AT-13b-2에서 한다.

## 구현 내용
- **알림 버튼** `domain/alerts.py`
  - 확인 대기 알림의 버튼:
    - [정정 불필요]: 강조 버튼. 처리 결과는 정정 불필요다.
    - [휴식으로 처리]: 수업 중 ZEP 퇴실 구간이 있는 재입실 히스토리에만 단다.
    - [정정 처리 ↗]: 링크 버튼. 예전 그대로다.
  - 버튼 값은 `기수 id:히스토리 id`다.
  - 사유 창 `check_modal`:
    - 제목 줄(유형·수강생)과 근거 줄을 보여 준다.
    - 사유 칸은 필수이고 1,000자까지 쓸 수 있다.
    - 창의 `private_metadata`(JSON)에 버튼 종류·기수·히스토리·채널을 담는다.
- **Slack 클라이언트**
  - `open_view`(views.open)와 `post_ephemeral`(chat.postEphemeral)을 더했다.
  - 이것들을 감싼 `SlackInteractor` Protocol을 게이트웨이와 console에 구현했다.
- **서비스** `application/slack_interactions.py` `SlackCheckService`
  - `open`(버튼을 눌렀을 때):
    - 누른 사람이 그 기수의 출결 관리 권한이 있는지 본다. 없으면 그 사람에게만 보이는 안내를 남긴다.
    - 히스토리를 확인한다. 없거나, 정정 기록에 묶였거나, 이미 처리됐거나, 휴식 처리 대상이 아니면 안내만 한다.
    - 그 밖이면 사유 창을 연다.
  - `submit`(사유 창을 냈을 때):
    - 권한을 다시 본다.
    - 화면의 히스토리 확인과 같은 `HistoryCheckService.check`로 처리한다. [휴식으로 처리]는 휴식 처리를 켠다.
    - 처리하면 AT-13a 고치기 예약에 따라 보낸 알림이 처리 줄로 바뀐다.
    - 처리하지 못하면 오류 문구를 돌려준다. 사유가 비었을 때, 정정 기록에 묶였을 때 등이다.
- **권한 확인**
  - Composer `staff_user_by_slack`: Slack 멤버 ID(대문자)로 직원을 찾는다. 로그인할 수 있고 승인된 회원이면 그 회원 id를 준다.
  - 라우터: 그 회원이 그 기수 범위에 `attendance.monitor.manage`가 있는지 `PermissionChecker`로 본다. 최고 관리자는 언제나 된다.
- **수신** `POST /integrations/slack/interactions` (`presentation/slack_interactions_router.py`)
  - 로그인 없이 받는다. Slack 서명(±300초)과 워크스페이스 ID로 확인한다. 이벤트 수신과 같다.
  - 본문은 `payload=<JSON>` 폼이다.
  - `block_actions`: 사유 창을 연다. 링크 버튼은 받기만 한다.
  - `view_submission`: 콜백이 `attendance_history_check`일 때만 처리한다.
    - 성공하면 `{}`를 돌려준다. 창이 닫힌다.
    - 실패하면 `{"response_action":"errors","errors":{"memo": 문구}}`를 돌려준다. 창의 사유 칸에 문구가 보인다.
  - Slack 설정이 없으면 받기만 한다. console 드라이버면 창을 여는 대신 로그만 남긴다.
- 문서: `docs/operations/external_setup.md`의 Slack 앱 Interactivity Request URL 안내를 고쳤다.
- 프론트엔드 `openapi.json`·`schema.gen.ts`를 다시 만들었다.

## 주요 결정 (사용자 결정)
- T58 ③: [정정 불필요]·[휴식으로 처리]는 Slack 사유 창에서 처리하고, [정정 처리]는 화면 링크다. 사유는 필수다.
- T59 ⑤: AT-13b를 버튼(b-1)과 아침 요약(b-2) PR 둘로 나눈다.

## 발견한 문제와 해결
- `app.composition`은 presentation에서 import하지 않는다. 그래서 라우터에 `SlackStaffDirectory` Protocol을 두고 `app.state.attendance_cohorts`를 그 타입으로 꺼냈다.
- 테스트 앱에는 `app.state.http_client`가 없다. 연결 상태 API 테스트처럼 픽스처가 만들고 닫게 했다.

## 검증
- 전체 검사:
  - `ruff check`·`ruff format --check`
  - `mypy`·`mypy tests`
  - `lint-imports`(12 계약)
  - `pytest` 1,792개 통과(통합·API 포함)
- 새 테스트:
  - 알림 버튼·버튼 값·사유 창 왕복
  - Slack `views.open`·`chat.postEphemeral` 요청 모양
  - API 4개:
    - 서명·워크스페이스 거부
    - 권한 없는 사람은 안내만
    - [휴식으로 처리] → 창 → 빈 사유 오류 → 처리(휴식 처리 켜짐) → 다시 누르면 '이미 처리' 안내
    - 창을 낼 때 권한 재확인·깨진 metadata
- 프론트엔드: `typecheck`·`format:check`.
- 실제 Slack 앱으로 눌러 보지는 않았다. 개발 환경은 `SLACK_DRIVER=console`이다. 실제 동작은 사용자가 Interactivity 주소·터널을 준비한 뒤 확인한다.

## 남은 작업
- AT-13b-2: 매일 08:00 기수별 아침 요약(T59).
- AT-13c: 수강생 Discord DM.
- AT-14: 발송 이력·운영 경고.
